"""Browser side of the bridge: CDP client + environment resolution.

Kept separate from the HTTP server so the same code can be used by probes and tests.
Session tasks require an exact live page id from the native browser. Test
probes without a session also support the legacy URL-based resolution path.
"""

from __future__ import annotations

import json
import math
import re
import secrets
import struct
import time
import urllib.request
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from _nowindow import no_window
from page_dom import CONTEXT_JS, GEOMETRY_JS, NAME_JS, SENSITIVE_JS, element_expression
from page_readiness import readiness, wait_for as wait_for_page

import sys

sys.path.insert(0, str(Path(__file__).parent))
from _env_driver import Cdp                                          # noqa: E402
from bluebean_paths import DATA_ROOT, PROFILE_DIR                    # noqa: E402


class BrowserCdp(Cdp):
    """Surface transport/protocol failures; never report an empty success."""

    background = False

    def __init__(self, ws_url, open_timeout=8.0, *, before_input=None, stop=None):
        super().__init__(ws_url, open_timeout)
        self.url = ws_url
        self.background = before_input is not None
        self.before_input = before_input
        self.stop = stop
        self._unbuffered_requested = False

    def _request_unbuffered_moves(self):
        # Hidden tabs can wait hundreds of milliseconds for the next renderer
        # frame before delivering hover. Chrome's Overlay agent requests
        # unbuffered input on enable. No highlight or inspect mode is set.
        # Detaching the per-task CDP session disposes both agents.
        self._unbuffered_requested = True
        try:
            self.send("DOM.enable", timeout=2)
            self.send("Overlay.enable", timeout=2)
        except RuntimeError as exc:
            # Older engines can lack these optional domains. A broken
            # connection or a timeout is still a failure, never replay input.
            if not any(s in str(exc).lower() for s in ("wasn't found", "not supported", "method not found")):
                raise

    def send(self, method, params=None, timeout=10.0):
        stop = getattr(self, "stop", None)
        if stop is not None and stop.is_set():
            raise InterruptedError("已停止该标签页的任务")
        if self.background and (method.startswith("Input.") or method == "Page.navigate"):
            owned = self.before_input()
            if (method == "Input.dispatchMouseEvent" and (params or {}).get("type") == "mouseMoved"
                    and isinstance(owned, dict) and owned.get("selected") is False
                    and not getattr(self, "_unbuffered_requested", False)):
                self._request_unbuffered_moves()
                self.before_input()
            if stop is not None and stop.is_set():
                raise InterruptedError("已停止该标签页的任务")
        reply = super().send(method, params, timeout)
        if not reply or 'result' not in reply:
            error = (reply.get('error') or {}).get('message', 'connection closed or response timed out')
            raise RuntimeError(f'{method}: {error}')
        return reply

    def evaluate(self, expr, timeout=10.0, await_promise=False):
        reply = self.send('Runtime.evaluate', {'expression': expr, 'returnByValue': True,
                          'awaitPromise': await_promise, 'userGesture': not self.background}, timeout)
        result = reply['result']
        if result.get('exceptionDetails'):
            raise RuntimeError('page evaluation failed: ' + result['exceptionDetails'].get('text', 'JavaScript exception'))
        return result.get('result', {}).get('value')

PROFILE = PROFILE_DIR
STATE_FILE = PROFILE / "Default" / "envs.json"
DEVTOOLS_PORT_FILE = PROFILE / "DevToolsActivePort"
OBSERVE_DEFAULT_LIMIT = 160
OBSERVE_MAX_LIMIT = 240
# Do not transfer these common defaults once per control over the local
# DevTools socket. Restore them before exposing a full observation.
_ELEMENT_DEFAULTS = {
    "href": "", "visual_only": False, "value": "", "disabled": False,
    "clickable": True, "occluded": False, "editable": False, "contenteditable": None,
    "input_type": None, "aria_haspopup": None, "aria_expanded": None,
    "aria_selected": None, "aria_current": None, "aria_level": None,
    "menu_role": None, "custom_control": False, "control_kind": None,
}
# Local control traffic must never inherit an Internet/system proxy.
LOOPBACK_HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class BrowserControlUnavailable(RuntimeError):
    error_code = 'BROWSER_CONTROL_UNAVAILABLE'
    action_sent = False


class BackgroundTabInUse(RuntimeError):
    pass

# Observation ids are only meaningful inside the observation that produced them, and
# only for one environment: that is what stops "looked at A, clicked on B".
@dataclass
class Observation:
    env: str
    epoch: int
    items: list[dict] = field(default_factory=list)
    document_token: str = ""
    summary: dict | None = None
    sampled_at: float = 0.0
    page_url: str = ""

    def by_id(self, element_id: str) -> dict:
        for item in self.items:
            if item["id"] == element_id:
                return item
        raise KeyError(f"unknown element id {element_id!r} in env {self.env}")


class BrowserBackend:
    def __init__(self, port: int | None = None) -> None:
        # Gates launch their own browser with a temp profile; they pass the port explicitly.
        self._explicit_port = port
        self.observations: dict[str, Observation] = {}
        self._sessions: dict[str, tuple[str, Cdp]] = {}
        self._snapshots: dict[str, dict] = {}
        self._target_cache = {}
        self._live_cache = None
        self._runtime_cache = None
        self._live_lock = threading.RLock()
        self._runtime_lock = threading.RLock()
        self._status_lock = threading.Lock()
        self._status_retry_after = 0.0
        self._catalog_retry_after = 0.0
        self._step_local = threading.local()

    @contextmanager
    def step_context(self):
        # Reuse validation for action + post-action snapshot within ONE step.
        # The next step resolves environment ownership again.
        self._step_local.connections = {}
        try:
            yield
        except Exception:
            # A timed-out socket may still deliver an old reply later. Discard
            # it for the next task, without replaying a possibly completed action.
            for key in list(self._step_local.connections):
                self._drop_session(key)
            raise
        finally:
            self._step_local.connections = None

    # ------------------------------------------------------------------ discovery
    _cached_port: int | None = None

    @staticmethod
    def _port_from_process() -> int | None:
        """Read --remote-debugging-port off the browser process command line."""
        import subprocess
        from _nowindow import no_window
        script = (
            "Get-CimInstance Win32_Process -Filter \"name='chrome.exe'\" | "
            "Where-Object { $_.CommandLine -like '*" + str(PROFILE).replace("'", "''") + "*' "
            "-and $_.CommandLine -match '--remote-debugging-port=(\\d+)' } | "
            "Select-Object -First 1 -ExpandProperty CommandLine")
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                                 capture_output=True, text=True, timeout=25, creationflags=no_window()).stdout
        except Exception:                                        # noqa: BLE001
            return None
        match = re.search(r"--remote-debugging-port=(\d+)", out or "")
        return int(match.group(1)) if match else None

    @classmethod
    def debug_port(cls, refresh: bool = False) -> int:
        if cls._cached_port is not None and not refresh:
            return cls._cached_port
        def responds(candidate: int) -> bool:
            try:
                with LOOPBACK_HTTP.open(
                        f"http://127.0.0.1:{candidate}/json/version", timeout=2) as reply:
                    return reply.status == 200
            except Exception:                                    # noqa: BLE001
                return False

        candidates: list[int] = []
        # Fixed-port launches do not update Chromium's DevToolsActivePort.
        # Prefer the launcher's current record before slow process discovery.
        try:
            saved = json.loads((DATA_ROOT / '.env-ui-port.json').read_text(encoding='utf-8'))
            candidates.append(int(saved['port']))
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if DEVTOOLS_PORT_FILE.exists():
            lines = DEVTOOLS_PORT_FILE.read_text(encoding="utf-8").strip().splitlines()
            if lines and lines[0].strip().isdigit():
                candidates.append(int(lines[0].strip()))
        port: int | None = None
        for candidate in candidates:
            if responds(candidate):
                port = candidate
                break
        if port is None:
            from_process = cls._port_from_process()
            if from_process and responds(from_process):
                port = from_process
        if port is None:
            raise BrowserControlUnavailable(
                'Browser control endpoint could not be located for this profile. '
                'The browser may still be running; do not infer that it is closed. '
                'Pause browser actions and restore the product connection, rather than '
                'repeatedly reopening environments or falling back to shell commands.')
        cls._cached_port = port
        return port

    def port(self, refresh: bool = False) -> int:
        """Explicit port when given, otherwise resolve the profile's live browser."""
        if self._explicit_port:
            return self._explicit_port
        return type(self).debug_port(refresh)

    def targets(self, retry: bool = True) -> list[dict]:
        url = f"http://127.0.0.1:{self.port()}/json/list"
        try:
            with LOOPBACK_HTTP.open(url, timeout=8) as response:
                return [t for t in json.loads(response.read().decode())
                        if t.get("type") == "page"]
        except Exception:                                          # noqa: BLE001
            if not retry or self._explicit_port is not None:
                raise
            # The browser was restarted: the cached port points at nothing now.
            type(self)._cached_port = None
            self.port(refresh=True)
            return self.targets(retry=False)

    _live_cache: tuple[float, dict] | None = None

    def env_state(self) -> dict:
        """Persisted environment metadata (proxy, locale, ...) from envs.json."""
        if not STATE_FILE.exists():
            return {"active": "", "envs": []}
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))

    def live_state(self, max_age: float = 1.0, timeout: float = 10.0) -> dict:
        """Live per-environment tabs (url/title/target_id) from the command channel."""
        import env_cli
        with self._live_lock:
            if self._live_cache and time.monotonic() - self._live_cache[0] < max_age:
                return self._live_cache[1]
            state = env_cli.send(env_cli.resolve_profile_dir(PROFILE), {"command": "list"}, timeout)
            if state.get('ok') is False or not isinstance(state.get('envs'), list):
                self._live_cache = None
                raise RuntimeError('cannot query browser environments: ' + str(state.get('error', 'invalid response')))
            self._live_cache = (time.monotonic(), state)
            return state

    _runtime_cache: tuple[float, dict] | None = None

    def runtime_state(self, max_age: float = 1.0) -> dict:
        """Read running environment ids without serializing every page target."""
        import env_cli
        with self._runtime_lock:
            if self._runtime_cache and time.monotonic() - self._runtime_cache[0] < max_age:
                return self._runtime_cache[1]
            state = env_cli.send(env_cli.resolve_profile_dir(PROFILE), {"command": "runtime"}, 2.5)
            if (state.get('ok') is False or not isinstance(state.get('running_envs'), list)
                    or not isinstance(state.get('active', ''), str)):
                error = str(state.get('error', 'invalid response'))
                # Only fall back for an explicit compatibility response. Timeouts
                # and a busy command channel must not trigger a second native wait.
                if 'unknown command' not in error:
                    raise RuntimeError('cannot query browser runtime state: ' + error)
                full = self.live_state(max_age=1, timeout=2.5)
                state = {'ok': True, 'active': full.get('active', ''),
                         'running_envs': [row.get('env_id') for row in full.get('envs', [])
                                          if row.get('tabs')]}
            self._runtime_cache = (time.monotonic(), state)
            return state

    def envs(self) -> list[dict]:
        return self.env_state().get("envs", [])

    _target_cache: dict[str, tuple[float, str]] = {}

    def _visibility(self, target: dict) -> str:
        try:
            with Cdp(target["webSocketDebuggerUrl"], open_timeout=5) as cdp:
                return (cdp.evaluate("document.visibilityState", timeout=5) or "").strip('"')
        except Exception:                                        # noqa: BLE001
            return "unknown"

    def target_for_env(self, env: str | None, *, require_owned: bool = False) -> dict:
        state = self.live_state(max_age=0) if require_owned else self.live_state()
        env = env or state.get("active") or self.env_state().get("active", "")
        pages = self.targets()
        if not pages:
            raise RuntimeError("no page targets")

        # An environment can own several tabs. The native tab list is not
        # ordered by the tab the user is currently viewing, so do not blindly
        # select its first target for the active environment. Chromium exposes
        # the selected tab as document.visibilityState=visible. Prefer that
        # single visible page, then fall back to the authoritative target id
        # for parked or headless environments.
        if env and env == state.get("active"):
            native_tabs = [tab for entry in state.get("envs", [])
                           if entry.get("env_id") == env for tab in entry.get("tabs", [])]
            selected = {tab.get("target_id") for tab in native_tabs if tab.get("selected") is True}
            if len(selected) == 1:
                page = next((page for page in pages if page.get("id") in selected), None)
                if page is not None:
                    self._target_cache[env] = (time.time(), page["id"])
                    return page
                raise BrowserControlUnavailable("当前标签页暂不可用")
            if len(selected) > 1 and getattr(self, 'strict_resolution', False):
                raise BrowserControlUnavailable("该环境有多个选中页，请指定标签页")
            owned_ids = {tab.get("target_id") for tab in native_tabs} if not any(
                "selected" in tab for tab in native_tabs) else set()
            visible_pages = [page for page in pages
                             if page.get("id") in owned_ids and self._visibility(page) == "visible"]
            if len(visible_pages) == 1:
                page = visible_pages[0]
                self._target_cache[env] = (time.time(), page["id"])
                return page

        # Exact handle first: the browser publishes the DevTools target id per env.
        for entry in state.get("envs", []):
            if entry.get("env_id") != env:
                continue
            for tab in entry.get("tabs", []):
                target_id = tab.get("target_id") or ""
                if not target_id:
                    continue
                for page in pages:
                    if page["id"] == target_id:
                        self._target_cache[env] = (time.time(), page["id"])
                        return page

        if require_owned or getattr(self, "strict_resolution", False):
            raise RuntimeError(f"no authoritative live tab for environment {env!r}")

        cached = self._target_cache.get(env)
        if cached and time.time() - cached[0] < 5 and any(
                page["id"] == cached[1] for page in pages):
            return next(page for page in pages if page["id"] == cached[1])

        for page in pages:
            if f"e={env}" in (page.get("url") or ""):
                self._target_cache[env] = (time.time(), page["id"])
                return page

        if env and env == self.env_state().get("active"):
            for page in pages:
                if self._visibility(page) == "visible":
                    self._target_cache[env] = (time.time(), page["id"])
                    return page

        raise RuntimeError(
            f"cannot resolve a tab for env {env!r}: no live tab for it, no page carries "
            f"?e={env}, and it is not the active environment "
            f"(known pages: {[page.get('url', '')[:40] for page in pages]})")

    # ----------------------------------------------------------------------- cdp
    def observation_key(self, env: str | None):
        return self.background_key() or (env or self.env_state().get("active", ""))

    def background_key(self):
        return getattr(getattr(self, "_step_local", None), "background_key", None)

    @contextmanager
    def foreground_task(self, stop):
        # Sequential mode holds the exclusive window lock. Disconnect the stop
        # event from any reused sockets before the next conversation can run.
        self._step_local.task_stop = stop
        self._step_local.task_connections = set()
        self._step_local.verified_fields = {}
        try:
            yield
        finally:
            for cdp in self._step_local.task_connections:
                cdp.stop = None
            self._step_local.task_connections = None
            self._step_local.task_stop = None
            self._step_local.verified_fields = None

    def _attach_task(self, cdp):
        stop = getattr(self._step_local, "task_stop", None)
        if stop is not None:
            if stop.is_set():
                raise InterruptedError("DSH 已停止本次浏览器任务")
            cdp.stop = stop
            self._step_local.task_connections.add(cdp)

    @contextmanager
    def background_page(self, session_id: str, env: str, tab_id: str, authorize, on_wait=None, *,
                        stop=None, endpoint=None):
        key = (session_id, env, tab_id)
        self._step_local.background_key = key
        self._step_local.background_authorize = authorize
        self._step_local.background_on_wait = on_wait
        self._step_local.background_endpoint = endpoint
        self._step_local.background_stop = stop
        self._step_local.verified_fields = {}
        try:
            yield
        finally:
            self._drop_session(key)
            self._step_local.background_key = None
            self._step_local.background_authorize = None
            self._step_local.background_on_wait = None
            self._step_local.background_stop = None
            self._step_local.background_endpoint = None
            self._step_local.verified_fields = None

    @property
    def tab_status_port(self) -> int | None:
        # Cache protocol discovery only. A cached list never grants permission
        # to send an event, even for a tab checked earlier in the same step.
        cached = self._live_cache
        if not cached or time.monotonic() < self._status_retry_after:
            return None
        state = cached[1]
        port = state.get("tab_status_port")
        if (type(port) is int and 0 < port <= 65535 and
                type(state.get("tab_status_version")) is int and state["tab_status_version"] == 1):
            return port
        return None

    @staticmethod
    def _checked_catalog(result: dict, owners: list[str]) -> dict[str, list[dict]]:
        # Missing or duplicate rows must never turn two possible targets into
        # a single match, or a malformed response into permission to open a tab.
        error = "无法确认标签页列表，请重新查看标签页"
        rows = result.get("envs")
        if (result.get("ok") is not True or type(result.get("tab_catalog_version")) is not int
                or result["tab_catalog_version"] != 1 or not isinstance(rows, list)
                or len(rows) != len(owners)):
            raise BrowserControlUnavailable(error)
        tabs, seen = {}, set()
        for row in rows:
            if (not isinstance(row, dict) or row.get("env_id") not in owners
                    or row["env_id"] in tabs or not isinstance(row.get("tabs"), list)):
                raise BrowserControlUnavailable(error)
            tabs[row["env_id"]] = row["tabs"]
            for tab in row["tabs"]:
                if (not isinstance(tab, dict) or not isinstance(tab.get("target_id"), str)
                        or not 0 < len(tab["target_id"].encode()) <= 128 or tab["target_id"] in seen
                        or type(tab.get("selected")) is not bool
                        or not isinstance(tab.get("title"), str) or not isinstance(tab.get("url"), str)):
                    raise BrowserControlUnavailable(error)
                seen.add(tab["target_id"])
        return tabs

    def tab_catalog(self, owners) -> dict[str, list[dict]]:
        """Fresh selection snapshot. Never replaces the per-event ownership check."""
        owners = list(dict.fromkeys(owners))
        if not owners:
            return {}
        cached = self._live_cache
        version = cached[1].get("tab_catalog_version") if cached else None
        port = self.tab_status_port
        if (port and type(version) is int and version == 1 and len(owners) <= 32
                and all(0 < len(owner.encode()) <= 512 for owner in owners)):
            with self._status_lock:
                if self.tab_status_port == port and time.monotonic() >= self._catalog_retry_after:
                    try:
                        result = self._kernel_request({"tab_catalog": owners},
                                                      timeout=0.65, expected_port=port)
                    except OSError:
                        self._catalog_retry_after = time.monotonic() + 1.0
                    else:
                        if not (result.get("ok") is False and result.get("error") == "tab catalog too large"):
                            return self._checked_catalog(result, owners)
        # Discover new capabilities, or fall back to the complete legacy list.
        rows = self.live_state(max_age=0).get("envs", [])
        return {row["env_id"]: row.get("tabs", []) for row in rows if row.get("env_id") in owners}

    def _owned_background_tab(self, env: str, tab_id: str):
        port = self.tab_status_port
        if port and 0 < len(env.encode()) <= 512 and 0 < len(tab_id.encode()) <= 128:
            # The native listener serves one request at a time. Avoid flooding
            # its backlog when several background tabs dispatch together.
            with self._status_lock:
                if self.tab_status_port == port:
                    try:
                        result = self._kernel_request({"env": env, "tab_status": tab_id},
                                                      timeout=0.45, expected_port=port)
                    except OSError:
                        # The read-only transport may have restarted. A fresh
                        # file-channel snapshot is the only fallback.
                        self._status_retry_after = time.monotonic() + 1.0
                    else:
                        if (result.get("ok") is not True or result.get("env") != env or
                                result.get("target_id") != tab_id or
                                type(result.get("tab_status_version")) is not int or
                                result["tab_status_version"] != 1 or
                                type(result.get("owned")) is not bool or
                                type(result.get("selected")) is not bool or
                                type(result.get("shared_agent_input")) is not bool):
                            raise BrowserControlUnavailable("无法确认标签页归属，请重新查看标签页")
                        if not result["owned"]:
                            return None
                        cached = self._live_cache
                        shared = bool(cached and cached[1].get("shared_agent_input") is True and
                                      cached[1].get("tab_status_port") == port)
                        return {"target_id": tab_id, "selected": result["selected"],
                                "shared_agent_input": shared and result["shared_agent_input"]}
        state = self.live_state(max_age=0)
        tab = next((tab
                    for row in state.get("envs", [])
                    if row.get("env_id") == env for tab in row.get("tabs", [])
                    if tab.get("target_id") == tab_id), None)
        if tab is None:
            return None
        return {**tab, "shared_agent_input": state.get("shared_agent_input") is True}

    def require_background_input(self, env: str, tab_id: str):
        authorize = self._step_local.background_authorize
        authorize()
        tab = self._owned_background_tab(env, tab_id)
        if tab is None:
            raise BrowserControlUnavailable("指定标签页已关闭或不属于所选环境")
        if tab.get("selected") is not False and not tab["shared_agent_input"]:
            raise BackgroundTabInUse("标签页已选中，或当前内核无法确认其后台状态")
        return tab

    def _background_target(self, env: str, tab_id: str):
        owned = self._owned_background_tab(env, tab_id)
        if owned:
            # The job already fetched /json/list for its title. Reuse that
            # exact websocket address once, never a cached grant or selection.
            hint = getattr(self._step_local, "background_endpoint", None)
            self._step_local.background_endpoint = None
            if (hint and 0 <= time.monotonic() - hint[0] <= .5
                    and hint[1].get("id") == tab_id and hint[1].get("webSocketDebuggerUrl") ==
                    f"ws://127.0.0.1:{self.port()}/devtools/page/{tab_id}"):
                return hint[1]
            for target in self.targets():
                if target.get("id") == tab_id:
                    return target
        raise BrowserControlUnavailable("指定标签页已关闭或不属于所选环境")

    def _cdp(self, env: str | None) -> Cdp:
        """A CDP connection for this environment, cached across steps.

        Opening a WebSocket per step costs ~10-20 ms (measured); a task with 20 steps paid it
        20 times for no reason.
        """
        background = getattr(getattr(self, "_step_local", None), "background_key", None)
        if background and env != background[1]:
            raise BrowserControlUnavailable("后台标签页环境不匹配")
        key = self.observation_key(env)
        validated = getattr(getattr(self, '_step_local', None), 'connections', None)
        if validated is not None and key in validated:
            return validated[key]
        if background:
            _, owner, tab_id = background
            cached = self._sessions.get(key)
            if cached and cached[0] == tab_id:
                # This socket is bound to a single page for the lifetime of one
                # pinned task. Always check live ownership, but avoid another
                # /json/list and never switch sockets on a transport failure.
                if self._owned_background_tab(owner, tab_id) is None:
                    self._drop_session(key)
                    raise BrowserControlUnavailable("指定标签页已关闭或不属于所选环境")
                cdp = cached[1]
            else:
                target = self._background_target(owner, tab_id)
                self._drop_session(key)
                cdp = BrowserCdp(target["webSocketDebuggerUrl"], open_timeout=8,
                                 before_input=lambda: self.require_background_input(owner, tab_id),
                                 stop=self._step_local.background_stop)
                self._sessions[key] = (tab_id, cdp)
                cdp.send('Page.enable', timeout=5)
            if validated is not None:
                validated[key] = cdp
            return cdp
        cached = self._sessions.get(key)
        target = None
        if cached is not None:
            target_id, cdp = cached
            try:
                strict = getattr(self, "strict_resolution", False)
                if strict:
                    target = self.target_for_env(env)
                    exact = target['id'] == target_id
                else:
                    exact = any(page['id'] == target_id for page in self.targets())
                if exact:
                    self._attach_task(cdp)
                    if validated is not None:
                        validated[key] = cdp
                    return cdp
            except Exception:                                    # noqa: BLE001
                # An ownership/discovery failure must not be repeated inside
                # the same step or silently select another browser.
                self._drop_session(key)
                raise
            self._drop_session(key)
            if strict:
                self.observations.pop(key, None)
        target = target or self.target_for_env(env)
        cdp = BrowserCdp(target["webSocketDebuggerUrl"], open_timeout=8)
        try:
            self._attach_task(cdp)
            cdp.send('Page.enable', timeout=5)
        except Exception:
            cdp.close()
            raise
        self._sessions[key] = (target["id"], cdp)
        if validated is not None:
            validated[key] = cdp
        return cdp

    # This probe intentionally reads browser-exposed identity only.  It does not
    # inspect storage, cookies, page text, form fields, or credentials.
    FINGERPRINT_JS = r"""
(async () => {
  const uaData = navigator.userAgentData || null;
  let brands = [];
  try { brands = uaData ? await uaData.getHighEntropyValues(['architecture', 'bitness', 'platform', 'platformVersion', 'fullVersionList']) : []; } catch (_) {}
  const fontsToCheck = ['Arial', 'Calibri', 'Cambria', 'Consolas', 'Courier New', 'Georgia', 'Segoe UI', 'Tahoma', 'Times New Roman', 'Trebuchet MS', 'Verdana'];
  const fonts = fontsToCheck.filter(name => {
    try { return !!document.fonts && document.fonts.check(`12px "${name}"`); } catch (_) { return false; }
  });
  let webgl = {};
  try {
    const canvas = document.createElement('canvas');
    const gl = canvas.getContext('webgl') || canvas.getContext('experimental-webgl');
    if (gl) {
      const ext = gl.getExtension('WEBGL_debug_renderer_info');
      webgl = {
        vendor: ext ? gl.getParameter(ext.UNMASKED_VENDOR_WEBGL) : gl.getParameter(gl.VENDOR),
        renderer: ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
        version: gl.getParameter(gl.VERSION),
      };
    }
  } catch (_) {}
  const intl = (() => { try { return Intl.DateTimeFormat().resolvedOptions(); } catch (_) { return {}; } })();
  return JSON.stringify({
    user_agent: navigator.userAgent || '',
    platform: navigator.platform || '',
    webdriver: !!navigator.webdriver,
    max_touch_points: navigator.maxTouchPoints || 0,
    languages: Array.from(navigator.languages || []),
    language: navigator.language || '',
    intl_locale: intl.locale || '',
    timezone: intl.timeZone || '',
    timezone_offset: new Date().getTimezoneOffset(),
    hardware_concurrency: navigator.hardwareConcurrency || null,
    device_memory_gb: navigator.deviceMemory || null,
    screen: { width: screen.width, height: screen.height, avail_width: screen.availWidth, avail_height: screen.availHeight, color_depth: screen.colorDepth, pixel_depth: screen.pixelDepth },
    window: { inner_width: innerWidth, inner_height: innerHeight, outer_width: outerWidth, outer_height: outerHeight, dpr: devicePixelRatio },
    webgl,
    fonts: { tested: fontsToCheck, detected: fonts, count: fonts.length, status: document.fonts?.status || 'unknown' },
    user_agent_data: brands,
  });
})()
"""

    def fingerprint_snapshot(self, env: str | None) -> dict:
        """Read one environment's browser-visible identity through its own tab."""
        if not env:
            raise ValueError('environment id is required')
        target = self.target_for_env(env, require_owned=True)
        with Cdp(target['webSocketDebuggerUrl'], open_timeout=5) as cdp:
            version = cdp.send('Browser.getVersion', timeout=8).get('result', {})
            raw = cdp.evaluate(self.FINGERPRINT_JS, timeout=15, await_promise=True)
        values = json.loads(raw) if raw else {}
        if not isinstance(values, dict):
            raise RuntimeError('invalid browser fingerprint response')
        values['_browser'] = {
            'product': version.get('product', ''),
            'user_agent': version.get('userAgent', ''),
            'js_version': version.get('jsVersion', ''),
            'protocol_version': version.get('protocolVersion', ''),
            'revision': version.get('revision', ''),
        }
        return values

    def _drop_session(self, env: str) -> None:
        cached = self._sessions.pop(env, None)
        if cached is not None:
            try:
                cached[1].close()
            except Exception:                                    # noqa: BLE001
                pass

    def close_sessions(self) -> None:
        for env in list(self._sessions):
            self._drop_session(env)

    # ------------------------------------------------------------------ snapshots
    # Keep summary work bounded even on long tables. Use the same baseline in
    # observe and after a change; never include typed text in appeared/disappeared.
    _SUMMARY_JS = r"""
function pageSummary() {
  const nodes = document.querySelectorAll('a[href],button,input,select,textarea,[role=button],[role=link],[aria-checked],[aria-expanded],[aria-selected]');
  const names = [], states = [];
  for (let i = 0; i < Math.min(nodes.length,120); i++) {
    const el = nodes[i];
    if (i < 40) {
      const name = (el.getAttribute('aria-label') || el.getAttribute('placeholder') ||
        (el.matches('input,select,textarea') ? el.name : el.innerText) || '').trim().replace(/\s+/g,' ');
      if (name) names.push(name.slice(0,40));
    }
    const value = sensitiveControl(el) ? !!el.value :
      'value' in el ? String(el.value ?? '').slice(0,256) : null;
    states.push([el.id, value, 'checked' in el ? el.checked : el.getAttribute('aria-checked'),
      el.multiple && el.selectedOptions ? Array.from(el.selectedOptions,o=>o.index) : el.getAttribute('aria-selected'),
      el.getAttribute('aria-expanded')]);
  }
  return {url:location.href, title:document.title, count:nodes.length, names, states, ready:document.readyState};
}
"""
    SNAPSHOT_JS = "(() => {" + SENSITIVE_JS + _SUMMARY_JS + "return JSON.stringify(pageSummary());})()"

    def snapshot(self, env: str | None = None) -> dict:
        """Cheap page fingerprint used to tell the agent what changed after an action."""
        cdp = self._cdp(env)
        # Optional post-action evidence must not hold a completed action for 15s.
        raw = cdp.evaluate(self.SNAPSHOT_JS, timeout=2)
        data = json.loads(raw) if raw else {}
        if data.get('ready'):
            data['readiness'] = readiness(data['ready'])
        return data

    @staticmethod
    def diff(before: dict, after: dict) -> dict:
        if not before:
            return {"first": True, "url": after.get("url"), "count": after.get("count"),
                    "readiness":after.get('readiness')}
        before_names = set(before.get("names") or [])
        after_names = set(after.get("names") or [])
        before_states = before.get("states") or []
        after_states = after.get("states") or []
        return {
            "url_changed": before.get("url") != after.get("url"),
            "title_changed": before.get("title") != after.get("title"),
            "count_delta": (after.get("count") or 0) - (before.get("count") or 0),
            "appeared": sorted(after_names - before_names)[:8],
            "disappeared": sorted(before_names - after_names)[:8],
            "state_changed": before_states != after_states,
            "url": after.get("url"),
            "readiness": after.get("readiness"),
        }

    # --------------------------------------------------------------- observations
    OBSERVE_JS = r"""
((opts = {}) => {
""" + NAME_JS + GEOMETRY_JS + _SUMMARY_JS + r"""
  const out = [], idCounts = new WeakMap(), positions = new WeakMap();
  const priority = '[contenteditable="true"],[contenteditable=""],[contenteditable="plaintext-only"],input[type=file]';
  const controls = 'a[href],button,input,select,textarea,summary,label,[aria-haspopup],[aria-pressed],[aria-controls],'+
    '[tabindex]:not([tabindex="-1"]),[draggable=true],[ondrop],[ondragover],[onclick],'+
    ['button','link','combobox','listbox','option','menu','menuitem','menuitemcheckbox','menuitemradio',
     'radio','checkbox','switch','slider','tree','treeitem','gridcell','spinbutton','tab','textbox','searchbox']
      .map(role => '[role='+role+']').join(',');
  const custom = '[class*="select"],[class*="dropdown"],[class*="cascader"],[class*="combobox"],[class*="picker"],[class*="date"],[class*="time"],[class*="calendar"],[class*="circle-icon"],[class*="symbol-item"],[class*="ws-radio"],[class*="score"],[class*="evaluation"],[class*="nps"],[class*="geographical"],[class*="blank-mode-container"],[data-menu-item],[data-option]';
  const limit = opts.limit || 160, offset = opts.offset || 0;
  const query = clean(opts.query).normalize('NFKC').toLowerCase();
  const within = opts.within || '';
  if (within) {
    try { document.querySelector(within); }
    catch { return JSON.stringify({elements:[],invalid_selector:true}); }
  }
  const exact = opts.target && clean(opts.target.name).normalize('NFC');
  const exactRow = opts.target && clean(opts.target.row).normalize('NFC');
  let matched = 0, more = false;
  function customKind(el) {
    const cls = typeof el?.className === 'string' ? el.className : '';
    if (/(^|[-_\s])(question-cascader|ws-cascader|cascader)([-_\s]|$)/i.test(cls)) return 'custom-cascader';
    if (/(^|[-_\s])(q-date|q-time|date-picker|time-picker|calendar-picker)([-_\s]|$)/i.test(cls)) return 'custom-date-time';
    if (/(^|[-_\s])(circle-icon|symbol-item|ws-radio|score-topic|q-score|evaluation|nps|blank-mode-container|geographical)([-_\s]|$)/i.test(cls)) return 'custom-choice';
    if (/(^|[-_\s])(select|dropdown|cascader|combobox|picker)([-_\s]|$)/i.test(cls)) return 'custom-dropdown';
    return '';
  }
  function isCustomControl(el) {
    if (!el || el.nodeType !== 1 || el.matches('option,li,[role=option],[role=menuitem]')) return false;
    const cls = typeof el.className === 'string' ? el.className : '';
    const kind = customKind(el);
    if (!kind) return false;
    if (kind === 'custom-cascader' || kind === 'custom-date-time') {
      const dateRoot = kind === 'custom-date-time' &&
        (el.matches('.q-date,.q-time,.date-picker,.time-picker') ||
         el.querySelector('.select-result-wrap'));
      if (!dateRoot && !el.querySelector('input,textarea') && !el.matches('input,textarea')) return false;
      let parent = el.parentElement;
      while (parent) {
        if (customKind(parent) === kind && parent.querySelector('input,textarea')) return false;
        parent = parent.parentElement;
      }
      return true;
    }
    if (kind === 'custom-choice') {
      if (el.querySelector('.circle-icon,.symbol-item,.ws-radio,[role=radio],[role=checkbox]')) return false;
      const style = getComputedStyle(el);
      return style.cursor === 'pointer' || el.tabIndex >= 0 || el.getAttribute('role') === 'radio' ||
        el.getAttribute('role') === 'checkbox' || !!el.querySelector('[role=radio],[role=checkbox],input');
    }
    let dateParent = el.parentElement;
    while (dateParent) {
      if (customKind(dateParent) === 'custom-date-time') return false;
      dateParent = dateParent.parentElement;
    }
    const explicitRoot = /(^|[-_\s])(wj-select|ws-select|dropdown-trigger|dropdown-toggle|cascader-trigger|combobox-input|picker-trigger)([-_\s]|$)/i.test(cls);
    if (!explicitRoot) {
      const preferred = el.querySelector('.wj-select,.ws-select');
      if (preferred) {
        const preferredStyle = getComputedStyle(preferred);
        const preferredBox = preferred.getBoundingClientRect();
        if (preferredStyle.display !== 'none' && preferredStyle.visibility !== 'hidden' &&
            Number(preferredStyle.opacity) > 0 && preferredBox.width >= 4 && preferredBox.height >= 4) return false;
      }
      let parent = el.parentElement;
      while (parent) {
        const parentClass = typeof parent.className === 'string' ? parent.className : '';
        if (/(^|[-_\s])(select|dropdown|cascader|combobox|picker)([-_\s]|$)/i.test(parentClass) &&
            (getComputedStyle(parent).cursor === 'pointer' || parent.querySelector('.wj-select,.ws-select'))) return false;
        parent = parent.parentElement;
      }
    }
    const style = getComputedStyle(el);
    return style.cursor === 'pointer' || el.tabIndex >= 0 || el.hasAttribute('onclick') ||
      el.matches('[aria-haspopup],[role=combobox],[role=listbox]');
  }
  function locator(el, root) {
    const path = [];
    for (let node = el; node && node.nodeType === 1; node = node.parentElement) {
      if (node.id) {
        if (!idCounts.has(root)) {
          const counts = new Map();
          for (const item of root.querySelectorAll('[id]')) counts.set(item.id,(counts.get(item.id)||0)+1);
          idCounts.set(root,counts);
        }
        if (idCounts.get(root).get(node.id) === 1) {
          path.unshift('#' + CSS.escape(node.id));
          break;
        }
      }
      if (!positions.has(node)) {
        const counts = new Map();
        for (const child of node.parentNode.children) {
          const count = (counts.get(child.localName) || 0) + 1;
          counts.set(child.localName,count);
          positions.set(child,count);
        }
      }
      path.unshift(CSS.escape(node.localName) + ':nth-of-type(' + positions.get(node) + ')');
    }
    return path.join(' > ');
  }
  function roleOf(el, kind) {
    if (el.getAttribute('role')) return el.getAttribute('role');
    if (kind) return 'combobox';
    if (el.isContentEditable || el.localName === 'textarea') return 'textbox';
    if (el.localName === 'select') return el.multiple || el.size > 1 ? 'listbox' : 'combobox';
    if (el.localName === 'input') {
      const type = el.type;
      if (['button','submit','reset','image'].includes(type)) return 'button';
      if (['text','url','tel','email'].includes(type)) return el.list ? 'combobox' : 'textbox';
      return ({radio:'radio',checkbox:'checkbox',search:'searchbox',range:'slider',number:'spinbutton'})[type] || '';
    }
    return ({a:'link',button:'button',summary:'button'})[el.localName] || '';
  }
  // Some scripted controls only advertise a pointer through CSS. Limit
  // inference to a distinct pointer region and expose the weaker evidence.
  const hints = 'a:not([href]),div[class],li[class],span[class],[data-action],[data-testid],[style*="cursor" i]';
  function pointerRegion(el) {
    if (el.hasAttribute('role') || el.closest('a[href],button,select,label,[role=button],[role=link]') ||
        el.isContentEditable || !el.getClientRects().length) return false;
    const win = el.ownerDocument.defaultView;
    if (win.getComputedStyle(el).cursor !== 'pointer' ||
        (el.parentElement && win.getComputedStyle(el.parentElement).cursor === 'pointer')) return false;
    return !el.querySelector('a[href],button,input,select,textarea,[role=button],[role=link]') &&
      !!accessibleName(el);
  }
  function visit(root, parents, path) {
    if (!root || more || path.length > 64) return;
    const ctx = layoutContext(parents);
    if (!ctx.visible) return;
    const important = root.querySelectorAll(priority);
    const candidatesSelector = controls + ',' + custom + ',' + hints;
    const regular = root.querySelectorAll(candidatesSelector);
    const dialogs = root.querySelectorAll('dialog[open],[role=dialog][aria-modal=true],[role=alertdialog],[popover]:popover-open');
    const candidates = dialogs.length || important.length ? new Set([
      ...Array.from(dialogs).flatMap(d => Array.from(d.querySelectorAll(candidatesSelector + ',' + priority))),
      ...important,...regular]) : regular;
    for (const el of candidates) {
      if (within && !el.closest(within) && !parents.some(p=>p.host.closest(within))) continue;
      const proxy = labelControl(el);
      if (el.localName === 'label') {
        if (!proxy && !el.matches('[role],[onclick],[tabindex]')) continue;
        if (proxy) {
          const box = proxy.getBoundingClientRect();
          if (box.width >= 2 && box.height >= 2 &&
              proxy.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}) &&
              proxy.ownerDocument.defaultView.getComputedStyle(proxy).pointerEvents !== 'none') continue;
        }
      }
      const customControl = !!el.className && isCustomControl(el);
      const native = ['button','input','textarea','select','summary'].includes(el.localName);
      const inferred = !native && !customControl && !el.matches(controls + ',' + priority + ',[data-menu-item],[data-option]');
      if (inferred && !pointerRegion(el)) continue;
      const role = inferred ? 'button' : proxy ? proxy.type : roleOf(el,customControl);
      if (opts.role && role !== opts.role) continue;
      // Exact private lookups usually discard almost every candidate. Avoid
      // layout/hit testing for names that cannot match, but still scan for ties.
      const exactLabel = opts.target ? accessibleName(proxy || el) : null;
      if (opts.target && exactLabel.normalize('NFC') !== exact) continue;
      const r = targetBox(el,ctx);
      const fileControl = el.localName === 'input' && el.type === 'file' && el.isConnected;
      if ((!fileControl && (r.width < 2 || r.height < 2)) || (opts.viewport_only && !r.inView)) continue;
      const cs = el.ownerDocument.defaultView.getComputedStyle(el);
      if (cs.pointerEvents === 'none' && el.matches('input[type=checkbox],input[type=radio]') &&
          el.labels?.length && Array.from(el.labels).some(l=>l.getClientRects().length)) continue;
      if (!fileControl && (cs.visibility !== 'visible' || cs.display === 'none' || Number(cs.opacity) === 0 ||
          (el.checkVisibility && !el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})))) continue;
      const label = exactLabel ?? accessibleName(proxy || el);
      const row = rowInfo(el);
      if (exactRow && row.hint.normalize('NFC') !== exactRow) continue;
      if (query && ![label,row.hint,el.id,el.getAttribute('name'),el.getAttribute('placeholder'),el.title,el.innerText]
          .some(value => value && clean(value).normalize('NFKC').toLowerCase().includes(query))) continue;
      if (matched++ < offset) continue;
      if (out.length >= limit) { more = true; break; }
      const point = pickPoint(el,root,ctx,r,true);
      const destination = actionIdentity(el);
      const oversize = label.length > 4096 || destination.length > 8192 || row.key?.length > 4096;
      const item = {
        id:'e'+out.length, tag:el.localName, role, name:label.slice(0,60),
        href:el.getAttribute('href')?.slice(0,80),
        bbox:[r.x,r.y,r.width,r.height].map(Math.round), point:point || [r.x+r.width/2,r.y+r.height/2],
        _sample_box:point ? [r.x,r.y,r.width,r.height].map(v=>Math.round(v*2)/2) : undefined,
        in_viewport:r.inView, clickable:cs.pointerEvents === 'none' ? false : undefined,
        occluded:(r.inView && !point) || undefined,
        disabled:ctx.disabled || disabledControl(el) || undefined,
        selector:locator(el,root),
        value:'value' in el && el.value != null && el.value !== '' ? String(el.value) : undefined,
        editable:el.isContentEditable || undefined, contenteditable:el.getAttribute('contenteditable') ?? undefined,
        input_type:el.getAttribute('type') ?? undefined, aria_haspopup:el.getAttribute('aria-haspopup') ?? undefined,
        aria_expanded:el.getAttribute('aria-expanded') ?? undefined, aria_selected:el.getAttribute('aria-selected') ?? undefined,
        aria_current:el.getAttribute('aria-current') ?? undefined, aria_level:el.getAttribute('aria-level') ?? undefined,
        menu_role:el.closest('[role=menu],[role=listbox],[role=tree]')?.getAttribute('role'),
        custom_control:customControl || undefined, control_kind:customControl ? customKind(el) : undefined,
        _identity:{field_name:el.getAttribute('name') ?? undefined,aria_role:el.getAttribute('role') ?? undefined,
                   ...(oversize ? {oversize:true} : {destination, row_key:row.key ?? undefined,
                     full_name:label.length > 60 ? label : undefined})}
      };
      if (row.hint && row.hint !== label) item.row = row.hint;
      if (path.length) item.context_path = path;
      if (el.ownerDocument !== document) item._identity.frame_url = el.ownerDocument.URL;
      if (el.placeholder && el.placeholder !== label) item.placeholder = el.placeholder.slice(0,80);
      if (el.readOnly || el.getAttribute('aria-readonly') === 'true') item.readonly = true;
      if (el.required || el.getAttribute('aria-required') === 'true') item.required = true;
      if (el.hasAttribute('aria-pressed')) item.aria_pressed = el.getAttribute('aria-pressed');
      if (el.maxLength >= 0) item.max_length = el.maxLength;
      if (el.matches('input[type=radio],input[type=checkbox]')) item._identity.choice_value = el.value;
      if (proxy) item._identity.label_control = controlIdentity(el);
      const field = proxy || el;
      if (field.matches('input[type=radio]') && field.name) {
        item._radio_group = [field.name, field.form ? locator(field.form,root) : null];
      }
      if (inferred) {
        item.control_kind = 'pointer';
        item._identity.pointer = true;
      }
      if (sensitiveControl(el)) {
        item._sensitive = true;
        delete item.value;
      }
      const checked = checkState(el);
      if (checked !== null) item.checked = checked;
      if (fileControl) Object.assign(item,{file_accept:el.accept, multiple:el.multiple});
      if (el.localName === 'select') {
        item.multiple = el.multiple;
        item.selected_values = Array.from(el.selectedOptions, option=>option.value);
        item.options = Array.from(el.options).slice(0,120).map(option=>({
          value:option.value, label:clean(option.label).slice(0,120),
          selected:option.selected, disabled:option.matches(':disabled')}));
        if (el.options.length > item.options.length) item.option_count = el.options.length;
      }
      out.push(item);
      if (opts.target && out.length === 2) { more = true; break; }
    }
    if (more) return;
    for (const host of root.querySelectorAll('*')) {
      if (more) break;
      const frame = host.localName === 'iframe' || host.localName === 'frame';
      const child = frame ? host.contentDocument : host.shadowRoot;
      if (!child || (frame && !child.defaultView)) continue;
      const kind = frame ? 'frame' : 'shadow';
      const step = [kind,locator(host,root)];
      if (frame) step.push(String(child.defaultView.performance.timeOrigin));
      visit(child, parents.concat({root,host,kind}), [...path,step]);
    }
  }
  visit(document, [], []);
  return JSON.stringify({url:location.href,title:document.title,ready:document.readyState,
    document_token:String(performance.timeOrigin),viewport:[innerWidth,innerHeight],dpr:devicePixelRatio,
    elements:out,_sparse:true,...(more ? {next_offset:offset+out.length} : {}),
    _initial:!document.body || (!opts.target && !out.length && performance.now()<450 && !document.body.innerText.trim()),
    _snapshot:opts.target ? undefined : pageSummary()});
})(/*bb-options*/)
"""

    def observe(self, env: str | None, limit: int = OBSERVE_DEFAULT_LIMIT, *,
                visual: bool = False, accessibility: bool = False, query: str = "",
                role: str = "", offset: int = 0, viewport_only: bool = False, within: str = "",
                timeout_ms: int | None = None, _target: dict | None = None) -> dict:
        resolved_env = env or self.env_state().get("active", "")
        self.observations.pop(self.observation_key(env),None)
        cdp = self._cdp(env)
        # One renderer round-trip produces both the observation and its baseline.
        # The snapshot stays internal, rather than duplicating text in tool output.
        if (not isinstance(query, str) or len(query) > 256 or not isinstance(role, str) or
                len(role) > 64 or not isinstance(viewport_only, bool) or
                not isinstance(within, str) or len(within) > 2048 or
                (timeout_ms is not None and (type(timeout_ms) is not int or not 0 <= timeout_ms <= 10000)) or
                type(offset) is not int or not 0 <= offset <= 1_000_000):
            raise ValueError('invalid observe filter or offset')
        options = dict(limit=max(1, min(OBSERVE_MAX_LIMIT, limit)), query=query,
                       role=role.strip().lower(), offset=offset, viewport_only=viewport_only, within=within)
        if _target:
            options['target'] = _target
        script = self.OBSERVE_JS.replace('/*bb-options*/', json.dumps(options))
        deadline = time.monotonic() + (.55 if timeout_ms is None else timeout_ms / 1000)
        interval = .025
        while True:
            try:
                raw = cdp.evaluate(script, timeout=20)
                data = json.loads(raw) if raw else None
                if not isinstance(data, dict) or not isinstance(data.get('elements'), list):
                    raise RuntimeError('page observation was not returned; observe again before acting')
                if data.get('invalid_selector'):
                    return {'ok': False, 'action_sent': False, 'error_code': 'INVALID_SELECTOR',
                            'error': 'within 需要有效的 CSS 选择器。', 'elements': []}
                initial = data.pop('_initial', False) or data.get('ready') == 'loading' or data.get('url') == 'about:blank'
                if data['elements'] or (not initial and timeout_ms is None) or time.monotonic() >= deadline:
                    break
            except RuntimeError as exc:
                # Target discovery can precede the first committed document.
                # Retry only a destroyed execution context, never a transport failure.
                if 'context' not in str(exc).lower() or time.monotonic() >= deadline:
                    raise
            time.sleep(min(interval, max(0, deadline-time.monotonic())))
            interval = min(.2, interval * 1.7)
            if self.background_key():
                self._step_local.background_authorize()
        epoch = int(time.time() * 1000)
        observation_id = secrets.token_hex(4)
        items = data.get('elements', [])[:max(1,min(OBSERVE_MAX_LIMIT,limit))]
        if data.pop('_sparse', False):
            items = [{**_ELEMENT_DEFAULTS, **item} for item in items]
            for item in items:
                path = item.get("context_path", ())
                item["frame_path"] = [part[1] for part in path if part[0] == 'frame']
                item["shadow_path"] = [part[1] for part in path if part[0] == 'shadow']
                # SPA navigation reuses the document and often the same button.
                # Keep one shared URL string per observation, outside tool output.
                item["_identity"] = {"field_name": None, "aria_role": None, "row_key": None,
                                     "page_url": data.get("url"), **item.get("_identity", {})}
        for item in items:
            item['id'] = observation_id + ':' + item['id']
        summary = data.pop('_snapshot',None)
        if isinstance(summary,dict) and summary.get('ready'):
            summary['readiness'] = readiness(summary['ready'])
        observation = Observation(env=resolved_env, epoch=epoch,
                                  items=items, document_token=data.get('document_token',''),
                                  summary=summary, sampled_at=time.monotonic(), page_url=data.get('url', ''))
        self.observations[self.observation_key(env)] = observation
        # Private identity and field values stay in the bridge, outside the model context.
        data["elements"] = [
            {k: v for k, v in item.items() if not k.startswith('_') and
             not (k == 'value' and item.get('_sensitive'))} for item in items
        ]
        data["env"] = resolved_env
        data["epoch"] = epoch
        data['readiness'] = readiness(data.get('ready','loading'))
        if accessibility:
            tree = self.accessibility_tree(env, limit=min(limit, 120))
            data['accessibility'] = tree.get('nodes', []) if tree.get('ok') else {
                'error_code': tree.get('error_code', 'ACCESSIBILITY_UNAVAILABLE')}
        if visual:
            try:
                hidden = bool(cdp.evaluate('document.hidden', timeout=3))
                reply = cdp.send('Page.captureScreenshot', {
                    'format': 'jpeg', 'quality': 60, 'fromSurface': hidden,
                }, timeout=12)
                image = (reply.get('result') or {}).get('data') or ''
                current = json.loads(cdp.evaluate(
                    'JSON.stringify({url:location.href,document_token:String(performance.timeOrigin)})',
                    timeout=3) or '{}')
                if (image and current.get('url') == data.get('url') and
                        current.get('document_token') == data.get('document_token')):
                    data['visual'] = {
                        'data': image,
                        'mimeType': 'image/jpeg',
                        'viewport': data.get('viewport'),
                        'device_scale_factor': data.get('dpr'),
                    }
                    data['visual_status'] = 'captured'
                else:
                    data['visual_status'] = 'page_changed_during_capture'
            except Exception:  # noqa: BLE001 - visual evidence is optional
                data['visual_status'] = 'capture_unavailable'
        return data

    @contextmanager
    def named_target(self, env: str | None, target):
        """Resolve one exact accessible name for one action, keeping public ids usable."""
        if isinstance(target, str):
            target = {"name": target}
        valid = (isinstance(target, dict) and
                 not set(target) - {"name", "role", "row", "within", "timeout_ms"} and
                 "name" in target and
                 all(isinstance(target[k], str) and target[k].strip() and len(target[k]) <= n
                     for k, n in (("name", 512), ("row", 80), ("role", 64), ("within", 2048))
                     if k in target) and
                 ("timeout_ms" not in target or type(target["timeout_ms"]) is int and
                  0 <= target["timeout_ms"] <= 10000))
        if not valid:
            yield {"ok": False, "action_sent": False, "error_code": "INVALID_TARGET",
                   "error": "target 需要准确控件名，可加 role、row、within 或 timeout_ms。"}
            return
        key = self.observation_key(env)
        previous = self.observations.get(key)
        try:
            found = self.observe(env, limit=2, role=target.get('role', ''),
                                 within=target.get('within', ''), timeout_ms=target.get('timeout_ms', 800),
                                 _target={"name": target["name"], "row": target.get("row", "")})
            items = found['elements']
            if found.get('ok') is False:
                yield found
            elif len(items) == 1:
                yield {"ok": True, "id": items[0]["id"]}
            else:
                yield {"ok": False, "action_sent": False, "next_action": "observe",
                       "error_code": "TARGET_AMBIGUOUS" if items else "TARGET_NOT_FOUND",
                       "error": "同名控件不唯一，请按 role、row 或 within 限定。" if items else
                                "未找到完整名称匹配的控件，请先用 observe 查询。",
                       "matches": [{k: item[k] for k in ("role", "name", "row") if item.get(k)}
                                   for item in items]}
        finally:
            if previous is None:
                self.observations.pop(key, None)
            else:
                self.observations[key] = previous

    def wait_for(self, env: str | None, **condition) -> dict:
        auto_scroll = condition.pop('auto_scroll', False)
        previous = condition.pop('_previous', None)
        if 'id' in condition:
            if any(k in condition for k in ('selector', 'frame_path', 'context_path', 'shadow_path')):
                raise ValueError('wait_for accepts id or a selector, not both')
            observation = self.observations.get(self.observation_key(env))
            try:
                if not observation:
                    raise KeyError
                item = observation.by_id(condition.pop('id'))
            except KeyError:
                return {'ok': False, 'action_sent': False, 'error_code': 'STALE_OBSERVATION',
                        'next_action': 'observe'}
            condition.update(selector=item['selector'], document_token=observation.document_token,
                             identity=self._identity(item))
            condition.update({k: item[k] for k in ('context_path', 'frame_path', 'shadow_path') if item.get(k)})
        cdp = self._cdp(env)

        def scroll_target():
            # Invoked at most once and only after identity/document validation.
            key = self.background_key()
            if key:
                self.require_background_input(key[1], key[2])
            script = element_expression(condition['selector'], condition, NAME_JS + """
                const [token, identity] = EXPECTED;
                if ((token && String(performance.timeOrigin) !== token) ||
                    !matchesIdentity(el, identity)) return false;
                if (!el.getClientRects().length) return false;
                el.scrollIntoView({block:'center', inline:'nearest', behavior:'instant'});
                return true;
            """.replace('EXPECTED', json.dumps([condition.get('document_token'), condition.get('identity')])))
            if cdp.evaluate(script, timeout=2):
                self._wait_for_render(cdp)

        return wait_for_page(cdp, condition, scroll_target=scroll_target if auto_scroll and
                             condition.get('selector') else None, previous=previous)

    @staticmethod
    def _identity(item, *, editing=False):
        identity = {key: item.get(key, '') for key in ('tag', 'name', 'href')}
        identity.update(item.get('_identity', {}))
        if 'input_type' in item:
            identity['input_type'] = item['input_type']
        # Compare only before writing. A successful edit updates the observation.
        if (editing and item.get('tag') in ('input', 'textarea') and
                not item.get('_sensitive') and isinstance(item.get('value'), str)):
            identity['original_value'] = item['value']
        return identity

    def _target_ready(self, env, observation, item, *, editable=False, recheck=False):
        scope = {k: item[k] for k in ('frame_path', 'shadow_path', 'context_path') if item.get(k)}
        if (not recheck and observation.sampled_at and item.get('_sample_box')
                and item.get('clickable') and not item.get('disabled') and not item.get('occluded')
                and not (editable and item.get('readonly'))):
            scope['_previous'] = (observation.sampled_at, (observation.document_token, observation.page_url,
                                   item['_sample_box'], item['point'], item.get('checked')))
        return self.wait_for(env, selector=item['selector'], document_token=observation.document_token,
                             identity=self._identity(item, editing=editable), state='actionable', editable=editable,
                             timeout_ms=250 if recheck else 2000, auto_scroll=not recheck,
                             **({'stable_ms': 0} if recheck else {}), **scope)

    @staticmethod
    def _wait_for_render(cdp: Cdp, *, wheel_point=None, hidden=False) -> dict:
        """Wait for the scroll position and freshly rendered controls to settle."""
        if hidden and wheel_point is not None:
            return BrowserBackend._wait_for_hidden_scroll(cdp, wheel_point)
        window_ms = 110 if wheel_point is not None else 70
        deadline_ms = 800 if wheel_point is not None else 180
        script = r"""
new Promise(resolve => {
  const started = performance.now();
  const point = __POINT__;
  let frames = 0, stable = 0, last = '', changedAt = started;
  let frame, fallback, lastFrame = started;
  const markChanged = () => { changedAt = performance.now(); stable = 0; };
  const observer = new MutationObserver(markChanged);
  observer.observe(document, {subtree: true, childList: true});
  document.addEventListener('scroll', markChanged, true);
  const finish = settled => {
    clearTimeout(timer);
    clearInterval(fallback);
    cancelAnimationFrame(frame);
    document.removeEventListener('scroll', markChanged, true);
    observer.disconnect();
    resolve(JSON.stringify({frames, stable, settled, scroll_x: scrollX, scroll_y: scrollY,
      document_token: String(performance.timeOrigin),
      elapsed_ms: Math.round(performance.now() - started)}));
  };
  const timer = setTimeout(() => finish(false), __DEADLINE__);
  const tick = () => {
    const positions = [scrollX, scrollY, document.documentElement.scrollHeight];
    if (point) {
      // Wheel input can move a nested viewport while the top-level page stays still.
      for (let node = document.elementFromPoint(...point); node;
           node = node.parentElement || node.getRootNode().host) {
        if (node.scrollHeight > node.clientHeight || node.scrollWidth > node.clientWidth)
          positions.push(node.scrollLeft, node.scrollTop);
      }
    }
    const signature = positions.join(':');
    if (signature !== last) { markChanged(); last = signature; }
    else { stable += 1; }
    frames += 1;
    if (stable < 2 || performance.now() - changedAt < __QUIET__) return false;
    finish(true);
    return true;
  };
  const onFrame = () => {
    lastFrame = performance.now();
    if (!tick()) frame = requestAnimationFrame(onFrame);
  };
  frame = requestAnimationFrame(onFrame);
  // Hidden tabs may stop receiving animation frames between preview captures.
  fallback = setInterval(() => { if (performance.now() - lastFrame > 48) tick(); }, 32);
})"""
        script = (script.replace('__POINT__', json.dumps(wheel_point))
                  .replace('__DEADLINE__', str(deadline_ms)).replace('__QUIET__', str(window_ms)))
        raw = cdp.evaluate(script, timeout=3, await_promise=True)
        try:
            return json.loads(raw or '{}')
        except (TypeError, ValueError):
            return {}

    @staticmethod
    def _wait_for_hidden_scroll(cdp: Cdp, point: tuple[float, float]) -> dict:
        # Chromium can throttle both animation frames and timers in hidden tabs.
        # Schedule the samples in the bridge so tabs do not need to become active.
        script = r"""
(([x, y]) => {
  const positions = [scrollX, scrollY, document.documentElement.scrollHeight];
  const hit = document.elementFromPoint(x, y);
  for (let node = hit; node; node = node.parentElement || node.getRootNode().host) {
    if (node.scrollHeight > node.clientHeight || node.scrollWidth > node.clientWidth)
      positions.push(node.scrollLeft, node.scrollTop, node.scrollHeight, node.scrollWidth);
  }
  const controls = document.querySelectorAll('button,input,select,textarea,a[href],[role]');
  return {positions, controls: controls.length, anchor: hit?.id || hit?.localName,
          document_token: String(performance.timeOrigin)};
})(__POINT__)""".replace('__POINT__', json.dumps(point))
        started = time.monotonic()
        changed = started
        previous = None
        frames = stable = 0
        while True:
            sample = cdp.evaluate(script, timeout=2)
            now = time.monotonic()
            frames += 1
            if sample == previous:
                stable += 1
            else:
                previous, changed, stable = sample, now, 0
            settled = stable >= 2 and now - changed >= .15
            if settled or now - started >= .8:
                return {'frames': frames, 'stable': stable, 'settled': settled,
                        'scroll_x': sample['positions'][0], 'scroll_y': sample['positions'][1],
                        'positions': sample['positions'],
                        'document_token': sample['document_token'],
                        'elapsed_ms': round((now - started) * 1000)}
            time.sleep(.035)

    @staticmethod
    def _hidden_scroll_snapshot(cdp: Cdp, point: tuple[float, float]) -> dict:
        """Read top-level and nested scroll positions before hidden input."""
        script = r"""
(([x, y]) => {
  const positions = [scrollX, scrollY, document.documentElement.scrollHeight];
  const hit = document.elementFromPoint(x, y);
  for (let node = hit; node; node = node.parentElement || node.getRootNode().host) {
    if (node.scrollHeight > node.clientHeight || node.scrollWidth > node.clientWidth)
      positions.push(node.scrollLeft, node.scrollTop, node.scrollHeight, node.scrollWidth);
  }
  return {positions};
})(__POINT__)""".replace('__POINT__', json.dumps(point))
        return cdp.evaluate(script, timeout=2) or {}

    @staticmethod
    def _fallback_hidden_scroll(cdp: Cdp, point: tuple[float, float],
                                delta_x: float, delta_y: float) -> dict:
        """Scroll through the DOM when hidden compositor input is ignored."""
        script = r"""
(([x, y, dx, dy]) => {
  const scrollable = node => {
    if (!node || node.nodeType !== Node.ELEMENT_NODE) return false;
    const style = getComputedStyle(node);
    const overflow = style.overflow + style.overflowX + style.overflowY;
    return /(auto|scroll|overlay)/.test(overflow) &&
      ((dy && node.scrollHeight > node.clientHeight) ||
       (dx && node.scrollWidth > node.clientWidth));
  };
  let target = null;
  for (let node = document.elementFromPoint(x, y); node;
       node = node.parentElement || node.getRootNode().host) {
    if (scrollable(node)) { target = node; break; }
  }
  if (!target) target = document.scrollingElement;
  if (!target) return {ok:false};
  const before = [target.scrollLeft, target.scrollTop];
  target.scrollLeft += dx;
  target.scrollTop += dy;
  return {ok:true, target:target.tagName.toLowerCase(), before,
          after:[target.scrollLeft, target.scrollTop]};
})(__ARGS__)""".replace('__ARGS__', json.dumps([point[0], point[1], delta_x, delta_y]))
        return cdp.evaluate(script, timeout=2) or {}

    # ------------------------------------------------------------------- actions

    BATCH_JS = r"""
(ops) => {
  const out = [];
  for (const op of ops) {
    try {
      if (op.click !== undefined) {
        const el = document.querySelector(op.click);
        if (el) { el.click(); out.push({click: true, tag: el.tagName.toLowerCase()}); }
        else out.push({click: false, error: "not found: " + op.click});
      } else if (op.type !== undefined) {
        const el = document.querySelector(op.type.selector);
        if (el) {
          el.focus();
          el.value = op.type.text;
          el.dispatchEvent(new Event("input", {bubbles: true}));
          out.push({type: true});
        } else out.push({type: false, error: "not found: " + op.type.selector});
      } else if (op.read !== undefined) {
        const el = document.querySelector(op.read);
        out.push({read: el ? (el.innerText || el.value || "").slice(0, op.limit || 200)
                           : null});
      } else if (op.wait !== undefined) {
        out.push({wait: op.wait});
      } else {
        out.push({error: "unknown op"});
      }
    } catch (e) {
      out.push({error: String(e).slice(0, 120)});
    }
  }
  return JSON.stringify(out);
}
"""

    def batch(self, env: str | None, ops: list[dict]) -> dict:
        """Run a list of page ops inside one evaluate (untrusted events: own sites only)."""
        cdp = self._cdp(env)
        started = time.perf_counter()
        result = cdp.evaluate(
            f"({self.BATCH_JS.strip()})({json.dumps(ops)})", timeout=30)
        elapsed = (time.perf_counter() - started) * 1000
        return {"ops": len(ops), "results": json.loads(result) if result else [],
                "ms": round(elapsed, 2)}


    RECTS_JS = """(() => {
      const sels = %s;
      const dpr = window.devicePixelRatio || 1;
      return JSON.stringify(sels.map((sel) => {
        const el = document.querySelector(sel);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        const cx = r.left + r.width / 2;
        const cy = r.top + r.height / 2;
        const hit = document.elementFromPoint(cx, cy);
        return {x: cx, y: cy, dpr,
                covered: !(hit === el || el.contains(hit) || (hit && hit.contains(el)))};
      }));
    })()"""

    IN_PAGE_CLICKS_JS = """(() => {
      const sels = %s;
      const out = [];
      for (const sel of sels) {
        const el = document.querySelector(sel);
        if (el) { el.click(); out.push({sel, click: true}); }
        else { out.push({sel, click: false}); }
      }
      return JSON.stringify(out);
    })()"""


    # ------------------------------------------------------------- kernel transport
    KERNEL_PORT_FILE = DATA_ROOT / ".lan-automation-port"
    KERNEL_TOKEN_FILE = DATA_ROOT / ".lan-automation-token"

    def kernel_available(self) -> bool:
        """True when something actually answers on the automation port.

        File existence is not enough: a leftover port file from an earlier run pointed at a closed
        socket and every kernel click failed with ConnectionRefused.
        """
        if not (self.KERNEL_PORT_FILE.exists() and self.KERNEL_TOKEN_FILE.exists()):
            return False
        now = time.monotonic()
        cached = getattr(self, "_kernel_probe", None)
        if cached and now - cached[0] < 5.0:
            return cached[1]
        import socket as socket_module
        try:
            port = int(self.KERNEL_PORT_FILE.read_text(encoding="utf-8").strip())
            with socket_module.create_connection(("127.0.0.1", port), timeout=0.3):
                alive = True
        except Exception:                                        # noqa: BLE001
            alive = False
        self._kernel_probe = (now, alive)
        return alive

    def _kernel_request(self, request: dict, timeout: float, *, expected_port: int | None = None) -> dict:
        import socket
        try:
            port = int(self.KERNEL_PORT_FILE.read_text(encoding="utf-8").strip())
        except ValueError as exc:
            raise ConnectionError("Invalid browser control port") from exc
        if not 0 < port <= 65535 or (expected_port is not None and port != expected_port):
            raise ConnectionError("Browser control port changed")
        token = self.KERNEL_TOKEN_FILE.read_text(encoding="utf-8").strip()
        if not token:
            raise ConnectionError("Browser control is starting")
        payload = json.dumps({**request, "token": token})
        started = time.perf_counter()
        buffer = bytearray()
        # A catalog carries up to 512 KiB before JSON escaping. A one-tab
        # ownership response remains limited to 8 KiB.
        reply_limit = 4 * 1024 * 1024 if "tab_catalog" in request else 8192
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as conn:
            conn.sendall((payload + "\n").encode())
            while not buffer.endswith(b"\n"):
                remaining = timeout - (time.perf_counter() - started)
                if remaining <= 0:
                    raise TimeoutError("Browser control timed out")
                conn.settimeout(remaining)
                chunk = conn.recv(65536)
                if not chunk:
                    raise ConnectionError("Browser control closed before a complete response")
                buffer.extend(chunk)
                if expected_port is not None and len(buffer) > reply_limit:
                    raise BrowserControlUnavailable("标签页归属响应过长")
            if (sys.platform == "win32" and expected_port is not None and
                    request.keys() in ({"env", "tab_status"}, {"tab_catalog"})):
                # The local status server sends exactly one newline-terminated
                # reply and closes. Only after receiving the complete reply,
                # release this one-use read socket without holding a Windows
                # ephemeral port in TIME_WAIT. Never apply this to input or
                # other operations, CDP, or any web/proxy traffic.
                try:
                    conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("HH", 1, 0))
                except OSError:
                    pass  # Ordinary close is still correct on older stacks.
        try:
            reply = json.loads(buffer)
        except ValueError as exc:
            raise BrowserControlUnavailable("无法解析内核响应") from exc
        if not isinstance(reply, dict):
            raise BrowserControlUnavailable("内核响应格式不正确")
        reply["wall_ms"] = round((time.perf_counter() - started) * 1000, 2)
        return reply

    def kernel_task(self, env: str | None, ops: list[dict],
                    timeout: float = 10.0,
                    cursor: dict | None = None) -> dict:
        """Run ops once through the in-browser executor (mojom::AutomationTask)."""
        return self._kernel_request({"env": env or "", "ops": ops,
                                     **({"cursor": cursor} if cursor else {})}, timeout)
    def cursor_event(self, env: str | None, x: float, y: float,
                     action: str = "move") -> bool:
        """Send a best-effort native cursor event without touching the page."""
        if not (self.KERNEL_PORT_FILE.exists() and self.KERNEL_TOKEN_FILE.exists()):
            return False
        background = self.background_key()
        if background:
            _, owner, tab_id = background
            if env != owner:
                return False
            try:
                # A pinned task can follow a tab into the foreground. The native
                # cursor is per environment, so only draw for its selected tab.
                if self.require_background_input(owner, tab_id).get("selected") is not True:
                    return False
            except (OSError, ValueError, RuntimeError):
                return False
        # A stale port file is common after an abnormal browser exit. Probe once
        # per cache window instead of waiting 1.5s for every Agent action.
        if not self.kernel_available():
            return False
        try:
            reply = self.kernel_task(env, [], timeout=1.5,
                                     cursor={"x": float(x), "y": float(y),
                                             "action": action})
            # The native layer starts the arc before replying. Wait only for
            # the remaining animation time so the following click, key input,
            # or wheel event lands after the pointer reaches its target.
            cursor_ms = float(reply.get("cursor_ms", 0) or 0)
            elapsed_ms = float(reply.get("wall_ms", 0) or 0)
            remaining_ms = max(0.0, cursor_ms - elapsed_ms)
            if remaining_ms:
                time.sleep(remaining_ms / 1000.0)
            return bool(reply.get("ok", True))
        except Exception:
            self._kernel_probe = (time.monotonic(), False)
            return False

    def click_selectors(self, env: str | None, selectors: list[str],
                        trusted: bool = True, kernel: bool = True) -> dict:
        """Click elements by selector; `trusted` picks the stealthy CDP path.

        trusted=True  -> one evaluate for rects, then CDP Input clicks (isTrusted: true,
                         ~1 ms each)
        trusted=False -> one evaluate that clicks in-page (isTrusted: false, ~0.02 ms each)
        """
        cdp = self._cdp(env)
        payload = json.dumps(selectors)
        # The native click executor resolves only an environment, while pinned
        # tasks must send actual input through their exact tab's CDP connection.
        if trusted and kernel and not self.background_key() and self.kernel_available():
            # In-browser forwarding of WebMouseEvent pairs: 0.02 ms/click measured, isTrusted
            # preserved, and no CDP session involved.
            try:
                reply = self.kernel_task(env, [{"clickTrusted": sel} for sel in selectors])
            except Exception as exc:                             # noqa: BLE001
                self._kernel_probe = (time.monotonic(), False)
                return {'ok': False, 'mode': 'kernel', 'outcome_unknown': True,
                        'error': 'click dispatch could not be confirmed; do not repeat automatically: ' + str(exc)[:160]}
            if reply and reply.get("ok"):
                return {"mode": "kernel", "clicked": len(reply.get("results") or []),
                        "ms": reply.get("ms"), "wall_ms": reply.get("wall_ms"),
                        "ms_per_click": (reply.get("ms", 0) /
                                         max(1, len(selectors))),
                        "trusted": True, "ok": True}
            return {'ok': False, 'mode': 'kernel',
                    'error': (reply or {}).get('error', 'kernel click failed')}
        if not trusted:
            started = time.perf_counter()
            raw = cdp.evaluate(self.IN_PAGE_CLICKS_JS % payload, timeout=30)
            elapsed = (time.perf_counter() - started) * 1000
            return {"mode": "in-page", "results": json.loads(raw) if raw else [],
                    "ms": round(elapsed, 2), "trusted": False}

        started = time.perf_counter()
        raw = cdp.evaluate(self.RECTS_JS % payload, timeout=20)
        rects = json.loads(raw) if raw else []
        rect_ms = (time.perf_counter() - started) * 1000
        clicked = 0
        covered = 0
        for point in rects:
            if not point:
                continue
            if point.get("covered"):
                covered += 1
            self.cursor_event(env, point["x"], point["y"], "click")
            cdp.send("Input.dispatchMouseEvent",
                     {"type": "mousePressed", "x": point["x"], "y": point["y"],
                      "button": "left", "clickCount": 1})
            cdp.send("Input.dispatchMouseEvent",
                     {"type": "mouseReleased", "x": point["x"], "y": point["y"],
                      "button": "left", "clickCount": 1})
            clicked += 1
        elapsed = (time.perf_counter() - started) * 1000
        return {"mode": "trusted", "clicked": clicked, "covered": covered,
                "rects_ms": round(rect_ms, 2), "ms": round(elapsed, 2),
                "ms_per_click": round(elapsed / clicked, 2) if clicked else 0,
                "trusted": True}

    def goto(self, env: str | None, url: str, wait_ms: int | None = None) -> dict:
        cdp = self._cdp(env)
        started = time.monotonic()
        self.observations.pop(self.observation_key(env), None)
        if getattr(self._step_local, 'verified_fields', None):
            self._step_local.verified_fields.clear()
        # Navigation is a browser-control action even when the Agent chooses a
        # direct URL instead of clicking a page link. Move the native pointer
        # to a stable viewport anchor before dispatching the real navigation.
        try:
            raw_anchor = cdp.evaluate(
                "JSON.stringify({x: innerWidth / 2, y: innerHeight / 2})")
            anchor = json.loads(raw_anchor or "{}")
            self.cursor_event(env, float(anchor.get("x", 0)),
                              float(anchor.get("y", 0)), "navigate")
        except Exception:
            pass
        navigation = cdp.send("Page.navigate", {"url": url}, timeout=15)['result']
        if navigation.get('errorText') or navigation.get('isDownload'):
            return {'ok': False, 'url': url, 'navigation_sent': True,
                    'error': navigation.get('errorText') or 'navigation started a download'}
        # Explicit waits retain their former minimum-delay semantics.
        if wait_ms is not None:
            time.sleep(max(0, wait_ms) / 1000)
            return {'url': url, 'waited_ms': max(0, wait_ms)}
        expected_loader = navigation.get('loaderId')
        last_error = ''
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                frame = cdp.send('Page.getFrameTree', timeout=2)['result']['frameTree']['frame']
                ready = cdp.evaluate('document.readyState', timeout=2)
                if (not expected_loader or frame.get('loaderId') == expected_loader) and ready in ('interactive', 'complete'):
                    return {'url': frame.get('url', url), 'ready': ready,
                            'readiness':readiness(ready),
                            'next_action':'observe; wait_for the required target only if it is not ready',
                            'waited_ms': round((time.monotonic() - started) * 1000, 2)}
            except RuntimeError as exc:
                # During navigation an execution context can disappear. Polling
                # readiness is safe; the navigation itself is never replayed.
                last_error = str(exc)
            time.sleep(.05)
        return {'ok': False, 'url': url, 'navigation_sent': True,
                'error': 'navigation sent but page readiness was not confirmed',
                'detail': last_error, 'waited_ms': round((time.monotonic() - started) * 1000, 2)}

    def new_tab(self, env: str | None, url: str | None = None) -> dict:
        import env_cli
        target_env = env or self.env_state().get('active', '')
        command = {'command': 'newtab', 'env_id': target_env}
        if url:
            command['url'] = url
        result = env_cli.send(env_cli.resolve_profile_dir(PROFILE), command, 20)
        return {**result, 'env': target_env, 'url': url or ''}

    def open_background_tab(self, env: str, url: str) -> str:
        import env_cli
        if self.live_state(max_age=0).get("background_tab_creation") is not True:
            raise BrowserControlUnavailable("当前内核不支持后台创建标签页")
        reply = env_cli.send(env_cli.resolve_profile_dir(PROFILE),
                             {"command": "newtab", "env_id": env, "url": url,
                              "background": True}, 20)
        if not reply.get("ok") or not reply.get("target_id"):
            raise RuntimeError(reply.get("error") or "后台标签页创建结果未确认")
        return reply["target_id"]

    def switch_tab(self, env: str | None, index: int) -> dict:
        import env_cli
        target_env = env or self.env_state().get('active', '')
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            return {'ok':False,'error_code':'INVALID_TAB_INDEX','error':'tab index must be a non-negative integer.'}
        result = env_cli.send(env_cli.resolve_profile_dir(PROFILE),
                              {'command':'selecttab','env_id':target_env,'index':index}, 20)
        return {**result, 'env': target_env, 'index': index}

    def close_tab(self, env: str | None) -> dict:
        target = self.target_for_env(env)
        cdp = self._cdp(env)
        result = cdp.send('Page.close', timeout=5)
        self._drop_session(env or self.env_state().get('active', ''))
        return {'ok': True, 'env': env or self.env_state().get('active', ''),
                'target_id': target.get('id',''), 'closed': result.get('result') is not None}

    def pending_dialog(self, env: str | None) -> dict | None:
        cdp = self._cdp(env)
        events = cdp.pop_events()
        for event in events:
            if event.get('method') == 'Page.javascriptDialogOpening':
                params = event.get('params') or {}
                return {'dialog_open': True,
                        'dialog_type': params.get('type',''),
                        'message': params.get('message',''),
                        'default_prompt': params.get('defaultPrompt','')}
        return None

    def handle_dialog(self, env: str | None, accept: bool = True,
                      prompt_text: str | None = None) -> dict:
        cdp = self._cdp(env)
        params = {'accept': bool(accept)}
        if prompt_text is not None:
            params['promptText'] = str(prompt_text)
        result = cdp.send('Page.handleJavaScriptDialog', params, timeout=5)
        if result.get('error'):
            return {'ok':False,'error_code':'DIALOG_NOT_OPEN',
                    'error':result['error'].get('message','dialog is not open')}
        return {'ok':True,'accepted':bool(accept),'prompt_text':prompt_text,
                'trusted':True}

    def act(self, env: str | None, element_id: str, action: str = "click") -> dict:
        if action not in ('click', 'hover', 'focus'):
            raise ValueError(f"unsupported action {action!r}")
        observation = self.observations.get(self.observation_key(env))
        try:
            if observation is None:
                raise KeyError(element_id)
            item = observation.by_id(element_id)
        except KeyError:
            return {'ok':False,'action_sent':False,'error_code':'STALE_OBSERVATION',
                    'error':'Element id is not from the latest observation; observe again.',
                    'next_action':'observe'}
        if item.get('selector') and observation.document_token:
            check = self._target_ready(env, observation, item)
            if not check.get('ok'):
                return check
            item = {**item, 'bbox':check['state']['box'], 'point':check['state'].get('point')}
        return self._act_at(env, observation, item, action)

    def _remember_field(self, item, token, kind, expected):
        # A later blur, hover or framework render can undo an earlier verified
        # edit. Retain only task-local non-sensitive evidence, never audit it.
        fields = getattr(self._step_local, 'verified_fields', None)
        if fields is None or not token or item.get('_sensitive') or not item.get('selector'):
            return
        path = item.get('context_path', [])
        # Selecting the next radio within the same form and group legitimately
        # supersedes the previous selection. Other groups remain independent.
        group = item.get('_radio_group') if kind == 'checked' and expected else None
        key = (json.dumps(path), ('radio', *group) if group else item['selector'])
        if len(fields) >= 64 and key not in fields:
            fields[None] = None
            return
        entry = {'context_path': path, 'token': token, 'selector': item['selector'],
                 'identity': self._identity(item), 'kind': kind, 'expected': expected}
        if len(json.dumps(entry, ensure_ascii=False)) > 32768:
            fields[key] = None
            return
        fields[key] = entry

    def _verify_fields(self, cdp, *, submit=None):
        fields = getattr(self._step_local, 'verified_fields', None)
        if not fields:
            return None
        entries = list(fields.values())
        script = """((checks,submit) => {
        """ + CONTEXT_JS + NAME_JS + """
          const token = String(performance.timeOrigin);
          // A blur handler can revert the last edit. Move focus only from
          // our own verified field to the intended, still-identical button,
          // then recheck the entire form and the button before mouse-down.
          if (submit) {
            const {root} = resolveContext(submit);
            const buttons = root?.querySelectorAll(submit.selector);
            if (buttons?.length !== 1) return false;
            const button = buttons[0];
            if (!matchesIdentity(button, submit.identity) || disabledControl(button)) return false;
            const source = checks.find(check => check.kind === 'value' && check.token === token &&
              resolveContext(check).root === root && root.activeElement?.matches(check.selector) &&
              matchesIdentity(root.activeElement, check.identity));
            if (source && button.matches('button,input[type=submit],input[type=image],input[type=button]')) {
              button.focus({preventScroll:true});
              if (root.activeElement !== button) return false;
            }
          }
          return checks.every(check => {
            if (check.token !== token) return false;
            const {root} = resolveContext(check);
            const candidates = root?.querySelectorAll(check.selector);
            if (candidates?.length !== 1) return false;
            const el = candidates[0];
            if (sensitiveControl(el) || !matchesIdentity(el, check.identity)) return false;
            if (check.kind === 'checked') return checkState(el) === check.expected;
            if (check.kind === 'selected') return el.localName === 'select' &&
              JSON.stringify(Array.from(el.selectedOptions,o=>o.value)) === JSON.stringify(check.expected);
            const value = 'value' in el ? String(el.value) : String(el.innerText ?? el.textContent ?? '');
            return value === check.expected || (!check.expected && el.isContentEditable && el.textContent === '');
          });
        })"""
        button = None
        if submit and submit.get('selector') and submit.get('tag') in ('button', 'input'):
            button = {'context_path': submit.get('context_path', []), 'selector': submit['selector'],
                      'identity': self._identity(submit)}
        if None in entries or cdp.evaluate(script + "(..." + json.dumps([entries, button]) + ")", timeout=3) is not True:
            return {'ok': False, 'action_sent': False, 'error_code': 'FORM_STATE_CHANGED',
                    'error': '此前填写的控件或内容发生变化，已停止后续操作。请重新观察并核对。',
                    'next_action': 'observe'}
        return None

    def _act_at(self, env, observation, item, action, *, desired=None):
        element_id = item['id']
        x, y, w, h = item["bbox"]
        cx, cy = x + max(1, w) // 2, y + max(1, h) // 2
        if item.get('point'):
            cx, cy = item['point']
        cdp = self._cdp(env)
        if action in ("click", "hover"):
            self.cursor_event(env, cx, cy, "click" if action == "click" else "move")
            cdp.send("Input.dispatchMouseEvent", {
                "type": "mouseMoved", "x": cx, "y": cy, "button": "none"})
            if action == "click":
                # Hover can open a menu, reflow a row or swap a button. Recheck
                # before the press, never after it in order to replay a click.
                if item.get('selector') and observation.document_token:
                    check = self._target_ready(env, observation, item, recheck=True)
                    if not check.get('ok'):
                        return check
                    state = check['state']
                    if desired is not None and state.get('checked') is desired:
                        return {'ok': True, 'action_sent': False, 'checked': desired, 'changed': False}
                    if state.get('point') and state['point'] != [cx, cy]:
                        return {'ok': False, 'action_sent': False, 'error_code': 'TARGET_MOVED',
                                'error': 'Target moved after hover. Observe again before clicking.',
                                'next_action': 'observe'}
                if desired is None and getattr(self._step_local, 'verified_fields', None):
                    key = self.background_key()
                    if key:
                        self.require_background_input(key[1], key[2])
                    failure = self._verify_fields(cdp, submit=item)
                    if failure:
                        return failure
                    verified = self._target_ready(env, observation, item, recheck=True)
                    if not verified.get('ok'):
                        return verified
                    if verified['state'].get('point') != [cx, cy]:
                        return {'ok': False, 'action_sent': False, 'error_code': 'TARGET_MOVED',
                                'error': 'Target moved during validation.', 'next_action': 'observe'}
                cdp.send("Input.dispatchMouseEvent", {
                    "type": "mousePressed", "x": cx, "y": cy,
                    "button": "left", "clickCount": 1})
                cdp.send("Input.dispatchMouseEvent", {
                    "type": "mouseReleased", "x": cx, "y": cy,
                    "button": "left", "clickCount": 1})
                if desired is None and getattr(self._step_local, 'verified_fields', None):
                    self._step_local.verified_fields.clear()
        elif action == "focus":
            self.cursor_event(env, cx, cy, "focus")
            if not self._focus_target(cdp, item, observation.document_token):
                return {'ok': False, 'action_sent': True, 'error_code': 'FOCUS_NOT_RETAINED',
                        'error': 'The control did not retain focus.', 'next_action': 'observe'}
        else:
            raise ValueError(f"unsupported action {action!r}")
        return {"element": element_id, "action": action, "at": [cx, cy],
                "name": item["name"], "trusted": True}

    def _focus_target(self, cdp, item, token):
        if not item.get('selector'):
            return False
        focus = element_expression(item["selector"], item, NAME_JS + """
            const [token, identity] = TARGET;
            if (token && (String(performance.timeOrigin) !== token || !matchesIdentity(el,identity)))
              return false;
            if (disabledControl(el) || !el.focus) return false;
            if (root.activeElement !== el) el.focus({preventScroll:true});
            return root.activeElement === el && parents.every(p=>p.root.activeElement === p.host);
        """.replace("TARGET", json.dumps([token, self._identity(item)])))
        return cdp.evaluate(focus, timeout=3) is True

    @staticmethod
    def _key_definition(token: str) -> tuple[str, str, int, int]:
        names = {
            'CTRL': ('Control', 'ControlLeft', 17, 2), 'CONTROL': ('Control', 'ControlLeft', 17, 2),
            'SHIFT': ('Shift', 'ShiftLeft', 16, 8), 'ALT': ('Alt', 'AltLeft', 18, 1),
            'META': ('Meta', 'MetaLeft', 91, 4), 'ENTER': ('Enter', 'Enter', 13, 0),
            'TAB': ('Tab', 'Tab', 9, 0), 'BACKSPACE': ('Backspace', 'Backspace', 8, 0),
            'DELETE': ('Delete', 'Delete', 46, 0), 'ESC': ('Escape', 'Escape', 27, 0),
            'ESCAPE': ('Escape', 'Escape', 27, 0), 'SPACE': (' ', 'Space', 32, 0),
            'ARROWUP': ('ArrowUp', 'ArrowUp', 38, 0), 'ARROWDOWN': ('ArrowDown', 'ArrowDown', 40, 0),
            'ARROWLEFT': ('ArrowLeft', 'ArrowLeft', 37, 0), 'ARROWRIGHT': ('ArrowRight', 'ArrowRight', 39, 0),
            'HOME': ('Home', 'Home', 36, 0), 'END': ('End', 'End', 35, 0),
            'PAGEUP': ('PageUp', 'PageUp', 33, 0), 'PAGEDOWN': ('PageDown', 'PageDown', 34, 0),
        }
        upper = token.upper()
        if upper in names:
            return names[upper]
        if len(token) == 1:
            code = 'Key' + token.upper() if token.isalpha() else 'Digit' + token
            return token, code, ord(token.upper()), 0
        raise ValueError(f'unsupported key token: {token}')

    def _dispatch_keys(self, cdp: Cdp, keys: list[str]) -> None:
        for raw in keys:
            modifiers = 0
            held: list[tuple[str, str, int, int]] = []
            tokens = [part for part in raw.split('+') if part] if '+' in raw else [raw]
            for token in tokens:
                key, code, virtual_key, bit = self._key_definition(token)
                if bit:
                    if not any(item[2] == virtual_key for item in held):
                        cdp.send('Input.dispatchKeyEvent', {'type':'keyDown','key':key,'code':code,
                            'windowsVirtualKeyCode':virtual_key,'nativeVirtualKeyCode':virtual_key,
                            'modifiers':modifiers | bit})
                        held.append((key, code, virtual_key, bit)); modifiers |= bit
                    continue
                text = token if len(token) == 1 else {'Enter': '\r', ' ': ' '}.get(key)
                cdp.send('Input.dispatchKeyEvent', {'type':'keyDown','key':key,'code':code,
                    'windowsVirtualKeyCode':virtual_key,'nativeVirtualKeyCode':virtual_key,
                    'modifiers':modifiers, **({'text':text} if text and not modifiers & 7 else {})})
                cdp.send('Input.dispatchKeyEvent', {'type':'keyUp','key':key,'code':code,
                    'windowsVirtualKeyCode':virtual_key,'nativeVirtualKeyCode':virtual_key,
                    'modifiers':modifiers})
            for key, code, virtual_key, bit in reversed(held):
                modifiers &= ~bit
                cdp.send('Input.dispatchKeyEvent', {'type':'keyUp','key':key,'code':code,
                    'windowsVirtualKeyCode':virtual_key,'nativeVirtualKeyCode':virtual_key,
                    'modifiers':modifiers})

    def _prepare_editable(self, env: str | None, element_id: str,
                          editable: bool = True) -> tuple[dict, Cdp] | dict:
        observation = self.observations.get(self.observation_key(env))
        try:
            if observation is None:
                raise KeyError(element_id)
            item = observation.by_id(element_id)
        except KeyError:
            return {'ok':False,'action_sent':False,'error_code':'STALE_OBSERVATION',
                    'error':'Element id is not from the latest observe; observe again before editing.',
                    'next_action':'observe'}
        if item.get('selector') and observation.document_token:
            if editable and self.background_key():
                conflict = self._check_shared_edit(env, item, observation.document_token)
                if conflict:
                    return conflict
            check = self._target_ready(env, observation, item, editable=editable)
            if not check.get('ok'):
                return check
            item = {**item, 'bbox':check['state']['box'], 'point':check['state'].get('point')}
            item['_document_token'] = observation.document_token
        return item, self._cdp(env)

    def _check_shared_edit(self, env, item, document_token):
        _, owner, tab_id = self.background_key()
        if not self.require_background_input(owner, tab_id).get("selected"):
            return None
        cdp = self._cdp(env)
        probe = self._resolve_element_expression(
            item["selector"], item,
            "return JSON.stringify([String(performance.timeOrigin), "
            "el === root.activeElement, 'value' in el ? String(el.value) : el.textContent]);",
        )
        first = json.loads(cdp.evaluate(probe) or 'null')
        if first and first[1]:
            on_wait = self._step_local.background_on_wait
            if on_wait:
                on_wait(True)
            try:
                stop = self._step_local.background_stop
                if stop is None:
                    time.sleep(.3)
                elif stop.wait(.3):
                    raise InterruptedError("已停止该标签页的任务")
                self.require_background_input(owner, tab_id)
            finally:
                if on_wait:
                    on_wait(False)
        state = json.loads(cdp.evaluate(probe) or 'null') if first and first[1] else first
        if (not state or state[0] != document_token or state[2] != first[2] or
                ("value" in item and item["value"] != state[2] and
                 item.get("tag") in {"input", "textarea"})):
            return {"ok": False, "action_sent": False, "error_code": "EDIT_TARGET_CHANGED",
                    "error": "编辑目标或内容已变化，请重新观察后再决定是否编辑"}
        return None

    @staticmethod
    def _resolve_element_expression(selector: str, item: dict, body: str) -> str:
        return element_expression(selector, item, body)

    def type_text(self, env: str | None, element_id: str, text: str,
                  replace: bool = False, *, typing: str = "auto") -> dict:
        if not isinstance(text, str) or typing not in ('auto', 'keys'):
            return {'ok': False, 'action_sent': False, 'error_code': 'INVALID_TEXT',
                    'error': 'Provide a string and typing auto or keys.'}
        prepared = self._prepare_editable(env, element_id)
        if isinstance(prepared, dict):
            return prepared
        item, cdp = prepared
        shared = self._type_without_moving_user_caret(item, cdp, text, replace)
        if shared is not None:
            if shared.get('ok'):
                shared['verified'] = self._verify_edit(env, item, cdp, text, replace, item.get('value'))
            return {**shared, "element": element_id}
        x, y, w, h = item["bbox"]
        cx, cy = item.get('point') or [x + max(1, w) // 2, y + max(1, h) // 2]
        self.cursor_event(env, cx, cy, "clear" if replace and not text else "type")
        token = item.get('_document_token')
        if token:
            observation = self.observations[self.observation_key(env)]
            check = self._target_ready(env, observation, item, editable=True, recheck=True)
            if not check.get('ok'):
                return check
            if check['state'].get('point') != [cx, cy]:
                return {'ok': False, 'action_sent': False, 'error_code': 'TARGET_MOVED',
                        'error': 'The editor moved before input. Observe again.', 'next_action': 'observe'}
        for event in ("mousePressed", "mouseReleased"):
            cdp.send("Input.dispatchMouseEvent", {
                "type": event, "x": cx, "y": cy, "button": "left", "clickCount": 1})

        # Place the selection inside this field only. A click can redirect focus
        # (autocomplete, modal, virtual row): never send text to the new recipient.
        before = None
        if token:
            selection = element_expression(item["selector"], item, NAME_JS + """
                const [token,replace,identity] = OPTIONS;
                if (String(performance.timeOrigin) !== token || !matchesIdentity(el,identity) ||
                    root.activeElement !== el ||
                    !parents.every(p=>p.root.activeElement === p.host) ||
                    el.readOnly || el.matches(':disabled') || el.closest('[inert],[aria-disabled=true]')) return null;
                const value = 'value' in el ? el.value : el.innerText;
                if (el.isContentEditable) {
                  const range = el.ownerDocument.createRange();
                  range.selectNodeContents(el);
                  if (!replace) range.collapse(false);
                  const sel = el.ownerDocument.getSelection();
                  sel.removeAllRanges(); sel.addRange(range);
                } else if (el.selectionStart !== null && el.setSelectionRange) {
                  el.setSelectionRange(replace ? 0 : value.length, value.length);
                } else if (replace && el.select) {
                  el.select();
                } else if (value.length) {
                  return {before:value, end:true};
                }
                return {before:value};
            """.replace('OPTIONS', json.dumps([token, replace, self._identity(item, editing=True)])))
            selected = cdp.evaluate(selection, timeout=3)
            if not isinstance(selected, dict):
                return {'ok': False, 'action_sent': True, 'error_code': 'EDIT_FOCUS_CHANGED',
                        'error': 'The editor lost focus. No text was sent.', 'next_action': 'observe'}
            before = selected.get('before')
            if selected.get('end'):
                self._dispatch_keys(cdp, ['END'])
        elif replace:
            self._dispatch_keys(cdp, ['CTRL+A'])
        if not text and replace:
            if before != "":
                self._dispatch_keys(cdp, ['BACKSPACE'])
        elif typing == 'keys':
            still_focused = None
            if token:
                still_focused = element_expression(item['selector'], item, NAME_JS + """
                    const [token,identity] = TARGET;
                    return String(performance.timeOrigin) === token && matchesIdentity(el,identity) &&
                      root.activeElement === el && parents.every(p=>p.root.activeElement === p.host);
                """.replace('TARGET', json.dumps([token, self._identity(item)])))
            for i, char in enumerate(text):
                if i and still_focused and cdp.evaluate(still_focused, timeout=3) is not True:
                    return {"ok": False, "action_sent": True, "verified": False, "outcome_unknown": True,
                            "error_code": "EDIT_FOCUS_CHANGED", "next_action": "observe",
                            "error": "输入期间焦点发生变化，已停止后续字符。"}
                cdp.send("Input.dispatchKeyEvent", {"type": "char", "text": char})
        elif text:
            # One browser edit, including CJK/emoji. No per-character sleeps.
            cdp.send("Input.insertText", {"text": text})
        verified = self._verify_edit(env, item, cdp, text, replace, before)
        return {"element": element_id, "typed": text, "replaced": replace,
                "trusted": True, "verified": verified}

    def _verify_edit(self, env, item, cdp, text, replace, before):
        """Only poll the current control. Never replay a write on a mismatched value."""
        if not item.get('selector'):
            return None
        token = item.get('_document_token')
        expected = ('' if replace else (before or '')) + text.replace('\r\n', '\n').replace('\r', '\n')
        expression = element_expression(item['selector'], item, NAME_JS + """
            const [token,identity,expected] = EXPECTED;
            if (token && (String(performance.timeOrigin) !== token || !matchesIdentity(el,identity)))
              return null;
            const value = 'value' in el ? String(el.value) : String(el.innerText ?? el.textContent ?? '');
            const verified = value === expected ||
              (!expected && el.isContentEditable && el.textContent === '');
            return JSON.stringify({verified});
        """.replace("EXPECTED", json.dumps([token, self._identity(item), expected])))
        try:
            # Controlled fields can restore a value on the next render.
            # Require two matching reads before permitting a dependent submit.
            verified = None
            for delay in (0, .02, .035, .055):
                if delay:
                    time.sleep(delay)
                previous = verified
                result = json.loads(cdp.evaluate(expression, timeout=3) or 'null')
                verified = result.get('verified') if isinstance(result, dict) else None
                if not token or (verified and previous):
                    if verified:
                        self._remember_field(item, token, 'value', expected)
                    if verified and token and not item.get('_sensitive') and item.get('tag') in ('input', 'textarea'):
                        observation = self.observations.get(self.observation_key(env))
                        if observation and observation.document_token == token:
                            observation.by_id(item['id'])['value'] = expected
                    return verified
            return False if verified is False else None
        except (OSError, RuntimeError, TypeError, ValueError, KeyError):
            return None
    def clear_text(self, env: str | None, element_id: str) -> dict:
        result = self.type_text(env, element_id, "", replace=True)
        result.pop("typed", None)
        result["cleared"] = result.get("verified") is True
        return result

    def _type_without_moving_user_caret(self, item: dict, cdp: Cdp,
                                        text: str, replace: bool) -> dict | None:
        key = self.background_key()
        if not key or not item.get("selector"):
            return None
        if not self.require_background_input(key[1], key[2]).get("selected"):
            return None
        observation = self.observations[key]
        expression = self._resolve_element_expression(item["selector"], item, NAME_JS + """
            let focused = document.activeElement;
            while (focused) {
              let next = focused.shadowRoot?.activeElement;
              if (!next && focused.localName === 'iframe') {
                try { next = focused.contentDocument?.activeElement; } catch {}
                if (!next) return 'busy';
              }
              if (!next) break;
              focused = next;
            }
            if (!focused || focused === el ||
                !(focused.isContentEditable ||
                  focused.matches('textarea,input:not([type=checkbox]):not([type=radio]):not([type=button])'))) {
              return 'ordinary';
            }
            const [documentToken, expected, text, replace, identity] = OPTIONS;
            if (!matchesIdentity(el,identity)) return 'changed';
            if (String(performance.timeOrigin) !== documentToken) return 'changed';
            if (sensitiveControl(el) || !(el.localName === 'textarea' || el.matches(
                'input:is(:not([type]),[type=text],[type=search],[type=email],[type=url],[type=tel])'))) {
              return 'busy';
            }
            if (el.matches(':disabled') || el.readOnly || el.value !== expected ||
                el.closest('[inert],[aria-disabled=true],[aria-readonly=true]')) return 'changed';
            const win = el.ownerDocument.defaultView;
            const prototype = el.localName === 'textarea'
                ? win.HTMLTextAreaElement.prototype : win.HTMLInputElement.prototype;
            const value = replace ? text : el.value + text;
            if (el.maxLength >= 0 && value.length > el.maxLength) return 'too_long';
            Object.getOwnPropertyDescriptor(prototype, 'value').set.call(el, value);
            el.dispatchEvent(new win.InputEvent('input',
                {bubbles:true, composed:true, inputType:replace?'insertReplacementText':'insertText', data:text}));
            return el.value === value ? 'written' : 'not_retained';
        """.replace("OPTIONS", json.dumps([observation.document_token, item.get("value"),
                                           text, replace, self._identity(item)])))
        status = cdp.evaluate(expression)
        if status == "ordinary":
            return None
        if status == "written":
            return {"ok": True, "typed": text, "replaced": replace, "trusted": False}
        if status == "too_long":
            return {"ok": False, "action_sent": False, "verified": False,
                    "error_code": "EDIT_TOO_LONG", "error": "输入超过字段长度限制。"}
        if status == "not_retained":
            return {"ok": False, "outcome_unknown": True, "error_code": "EDIT_NOT_RETAINED",
                    "error": "页面未保留输入，请重新读取字段"}
        return {"ok": False, "action_sent": False,
                "error_code": "EDIT_TARGET_CHANGED" if status != "busy" else "EDIT_FOCUS_IN_USE",
                "error": "编辑目标已变化或正在使用页面输入焦点，请重新观察后继续"}

    def send_keys(self, env: str | None, element_id: str | None,
                  keys: list[str]) -> dict:
        if not isinstance(keys, list) or not keys or any(not isinstance(key, str) or not key for key in keys):
            return {'ok': False, 'action_sent': False, 'error_code': 'INVALID_KEYS',
                    'error': 'key.keys must be a non-empty array.'}
        cdp = self._cdp(env)
        background = self.background_key()
        if not element_id and background and self.require_background_input(
                background[1], background[2]).get("selected"):
            editing = cdp.evaluate("""(() => {
                let focused = document.activeElement;
                while (focused) {
                  if (focused.isContentEditable || focused.matches(
                      'textarea,input:not([type=button],[type=submit],[type=reset],[type=checkbox],[type=radio],[type=range],[type=color],[type=file])')) {
                    return true;
                  }
                  const child = focused.shadowRoot?.activeElement;
                  if (!child && focused.localName === 'iframe') {
                    if (!focused.contentDocument) return true;
                    focused = focused.contentDocument.activeElement;
                  } else {
                    focused = child;
                  }
                }
                return false;
            })()""")
            if editing:
                return {"ok": False, "action_sent": False, "error_code": "EDIT_FOCUS_IN_USE",
                        "error": "当前焦点位于编辑控件，请重新观察并明确指定按键目标",
                        "next_action": "observe"}
        if element_id:
            prepared = self._prepare_editable(env, element_id, editable=False)
            if isinstance(prepared, dict):
                return prepared
            item, cdp = prepared
            x, y, w, h = item['bbox']
            cx, cy = x + max(1, w) // 2, y + max(1, h) // 2
            if item.get('point'):
                cx, cy = item['point']
            self.cursor_event(env, cx, cy, 'key')
            # Clicking to focus a button can submit it twice (click + Enter).
            # Focus the exact target, leaving an existing input selection intact.
            if not self._focus_target(cdp, item, item.get('_document_token')):
                return {'ok': False, 'action_sent': False, 'error_code': 'KEY_FOCUS_CHANGED',
                        'error': 'Could not focus the exact target. No key sent.', 'next_action': 'observe'}
        submits = any(k.upper().split('+')[-1] in ('ENTER', 'RETURN') for k in keys)
        if submits:
            failure = self._verify_fields(cdp)
            if failure:
                return failure
        self._dispatch_keys(cdp, keys)
        if submits and getattr(self._step_local, 'verified_fields', None):
            self._step_local.verified_fields.clear()
        return {'ok': True, 'element': element_id, 'keys': keys, 'trusted': True}

    def set_checked(self, env: str | None, element_id: str, checked: bool) -> dict:
        resolved_env = env or self.env_state().get("active", "")
        observation = self.observations.get(self.observation_key(env))
        try:
            if observation is None:
                raise KeyError(element_id)
            item = observation.by_id(element_id)
        except KeyError:
            return {'ok':False,'action_sent':False,'error_code':'STALE_OBSERVATION',
                    'error':'Element id is not from the latest observe; observe again before changing the check state.',
                    'next_action':'observe'}
        role = item.get('role')
        native = item.get('tag') == 'input' and item.get('input_type') in ('checkbox', 'radio')
        toggle = role == 'button' and item.get('aria_pressed') in ('true', 'false', 'mixed')
        if not native and not toggle and role not in ('switch', 'checkbox', 'radio', 'menuitemcheckbox', 'menuitemradio'):
            return {'ok': False, 'action_sent': False, 'error_code': 'CHECK_CONTROL_REQUIRED',
                    'error': 'Choose a native checkbox/radio or an ARIA checkable control.'}
        # Stale checked state is not evidence. Re-read before BOTH the no-op and the click.
        check = self._target_ready(env, observation, item)
        if not check.get('ok'):
            return check
        state = check['state']
        current = state.get('checked')
        if current is checked:
            self._remember_field(item, observation.document_token, 'checked', checked)
            return {'ok': True, 'element': element_id, 'checked': current, 'verified': True,
                    'action_sent': False, 'changed': False}
        if current is None or (not checked and (item.get('input_type') == 'radio' or
                                                 role in ('radio', 'menuitemradio'))):
            return {'ok': False, 'action_sent': False, 'error_code': 'CHECK_STATE_UNAVAILABLE',
                    'error': 'State unavailable or radio cannot be cleared. Observe and select an alternative.'}
        active = {**item, 'bbox': state['box'], 'point': state.get('point')}
        result = self._act_at(env, observation, active, 'click', desired=checked)
        if result.get('ok') is False:
            return result
        if result.get('action_sent') is False:
            self._remember_field(item, observation.document_token, 'checked', checked)
            return {**result, 'element': element_id, 'verified': True}
        # Controlled components can commit asynchronously. Only poll the readback.
        scope = {k: item[k] for k in ('frame_path', 'shadow_path', 'context_path') if item.get(k)}
        applied = self.wait_for(env, selector=item['selector'], document_token=observation.document_token,
                                identity=self._identity(item), checked=checked, state='dom', timeout_ms=400,
                                **scope)
        if not applied.get('ok'):
            return {'ok': False, 'action_sent': True, 'error_code': 'CHECK_STATE_NOT_APPLIED',
                    'error': 'The control did not reach the requested state.',
                    'checked': applied.get('state', {}).get('checked'), 'expected': checked,
                    'outcome_unknown': True, 'next_action': 'observe'}
        self._remember_field(item, observation.document_token, 'checked', checked)
        return {'ok': True, 'element': element_id, 'checked': checked, 'verified': True,
                'changed': True, 'trusted': True}
    def set_range(self, env: str | None, element_id: str, value: float) -> dict:
        observation = self.observations.get(self.observation_key(env))
        try:
            if observation is None:
                raise KeyError(element_id)
            item = observation.by_id(element_id)
        except KeyError:
            return {'ok':False,'action_sent':False,'error_code':'STALE_OBSERVATION',
                    'error':'Element id is not from the latest observe; observe again before setting the range.',
                    'next_action':'observe'}
        if item.get('tag') != 'input' or item.get('input_type') != 'range':
            return {'ok':False,'action_sent':False,'error_code':'RANGE_CONTROL_REQUIRED',
                    'error':'range works with native input type range controls.'}
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return {'ok':False,'action_sent':False,'error_code':'INVALID_RANGE_VALUE',
                    'error':'range.value must be a number.'}
        selector = item.get('selector')
        if observation.document_token:
            check = self._target_ready(env, observation, item)
            if not check.get('ok'):
                return check
        cdp = self._cdp(env)
        state = cdp.evaluate(self._resolve_element_expression(
            selector, item, "if(el.type!=='range') return {}; const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set; setter.call(el,String(" +
            json.dumps(value) + ")); el.dispatchEvent(new Event('input',{bubbles:true})); el.dispatchEvent(new Event('change',{bubbles:true})); return JSON.stringify({value:el.value,min:el.min,max:el.max,step:el.step});"), timeout=5)
        result = json.loads(state or '{}') if state else {}
        if result.get('value') is None or result.get('value') == '':
            return {'ok':False,'action_sent':True,'error_code':'RANGE_NOT_APPLIED',
                    'error':'The browser rejected the requested range value.',
                    'outcome_unknown':True}
        return {'ok':True,'element':element_id,'value':result['value'],
                'min':result.get('min'),'max':result.get('max'),'step':result.get('step'),
                'trusted':False,'mode':'native-form-events'}

    def drag(self, env: str | None, from_id: str, to_id: str,
             duration_ms: int = 240) -> dict:
        resolved_env = env or self.env_state().get("active", "")
        observation = self.observations.get(self.observation_key(env))
        try:
            if observation is None:
                raise KeyError(from_id)
            source = observation.by_id(from_id)
            target = observation.by_id(to_id)
        except KeyError:
            return {'ok':False,'action_sent':False,'error_code':'STALE_OBSERVATION',
                    'error':'Drag targets must come from the latest observe.',
                    'next_action':'observe'}
        cdp = self._cdp(env)
        for item in (source, target):
            if item.get('selector') and observation.document_token:
                check = self._target_ready(env, observation, item)
                if not check.get('ok'):
                    return check
                item.update({'bbox':check['state']['box'], 'point':check['state'].get('point')})
        def point(item):
            x,y,w,h=item['bbox']; return item.get('point') or [x+w/2,y+h/2]
        sx, sy = point(source); tx, ty = point(target)
        self.cursor_event(env, sx, sy, 'drag')
        cdp.send('Input.dispatchMouseEvent', {'type':'mouseMoved','x':sx,'y':sy,'button':'none'})
        cdp.send('Input.dispatchMouseEvent', {'type':'mousePressed','x':sx,'y':sy,'button':'left','clickCount':1})
        steps = max(2, min(30, int(max(20, duration_ms) / 20)))
        for index in range(1, steps + 1):
            progress = index / steps
            x = sx + (tx - sx) * progress
            y = sy + (ty - sy) * progress
            cdp.send('Input.dispatchMouseEvent', {'type':'mouseMoved','x':x,'y':y,'button':'left'})
            self.cursor_event(env, x, y, 'drag')
            time.sleep(max(0.001, duration_ms / 1000 / steps))
        cdp.send('Input.dispatchMouseEvent', {'type':'mouseReleased','x':tx,'y':ty,'button':'left','clickCount':1})
        return {'ok':True,'from':from_id,'to':to_id,'at':[tx,ty],
                'duration_ms':duration_ms,'trusted':True}

    def canvas_action(self, env: str | None, action: str,
                      selector: str | None = None, point: list[float] | None = None,
                      from_point: list[float] | None = None,
                      to_point: list[float] | None = None,
                      text: str | None = None, replace: bool = False,
                      delta_y: float = 0, duration_ms: int = 300,
                      modifiers: list[str] | None = None) -> dict:
        """Drive a canvas editor with real pointer paths and keyboard input.

        Coordinates are viewport CSS pixels by default. With selector they are
        local to the selected canvas or board element.
        """
        allowed = {'connect','disconnect','edit','cancel','pan','zoom','select','move'}
        if action not in allowed:
            return {'ok':False,'error_code':'INVALID_CANVAS_ACTION',
                    'error':'canvas.action must be connect, disconnect, edit, cancel, pan, zoom, select, or move.'}
        cdp = self._cdp(env)
        def resolve(value):
            if value is None:
                return None
            if not isinstance(value, (list, tuple)) or len(value) != 2:
                raise ValueError('canvas points must be [x, y]')
            if any(isinstance(item, bool) or not isinstance(item, (int, float)) or
                   not math.isfinite(float(item)) for item in value):
                raise ValueError('canvas points must contain finite numbers')
            raw = cdp.evaluate("JSON.stringify((() => { const el=" +
                ("document.querySelector(" + json.dumps(selector) + ")" if selector else "null") +
                "; if(!el) return {found:false}; const r=el.getBoundingClientRect(); return {found:true,x:r.left,y:r.top}; })())", timeout=5) if selector else None
            origin = json.loads(raw or '{"found":false}') if raw else {'found':False}
            if selector and not origin.get('found'):
                raise LookupError('canvas selector was not found in the current page')
            return [float(value[0]) + float(origin.get('x',0)), float(value[1]) + float(origin.get('y',0))]
        try:
            point = resolve(point)
            from_point = resolve(from_point)
            to_point = resolve(to_point)
        except LookupError as exc:
            return {'ok':False,'error_code':'CANVAS_SELECTOR_NOT_FOUND','error':str(exc)}
        except (TypeError, ValueError) as exc:
            return {'ok':False,'error_code':'INVALID_CANVAS_POINT','error':str(exc)}
        if action in {'connect','pan','move'} and (not from_point or not to_point):
            return {'ok':False,'error_code':'CANVAS_POINTS_REQUIRED',
                    'error':'This canvas action requires from_point and to_point.'}
        if action in {'edit','disconnect','select','zoom'} and not point:
            return {'ok':False,'error_code':'CANVAS_POINT_REQUIRED',
                    'error':'This canvas action requires point.'}
        if isinstance(duration_ms, bool) or not isinstance(duration_ms, (int, float)) or not math.isfinite(float(duration_ms)):
            return {'ok':False,'error_code':'INVALID_CANVAS_DURATION',
                    'error':'canvas.duration_ms must be a finite number.'}
        duration_ms = max(0, min(5000, float(duration_ms)))
        if isinstance(delta_y, bool) or not isinstance(delta_y, (int, float)) or not math.isfinite(float(delta_y)):
            return {'ok':False,'error_code':'INVALID_CANVAS_DELTA',
                    'error':'canvas.delta_y must be a finite number.'}
        def mouse(kind, x, y, button='none', count=1, mods=0):
            cdp.send('Input.dispatchMouseEvent', {'type':kind,'x':x,'y':y,
                'button':button,'clickCount':count,'modifiers':mods})
        def focus_board():
            if not selector:
                return
            cdp.evaluate("(() => { const el=document.querySelector(" + json.dumps(selector) + "); if (el && el.focus) el.focus({preventScroll:true}); return !!el; })()", timeout=5)
        def move_path(start, end, button='left'):
            steps=max(2,min(60,int(max(40,duration_ms)/16)))
            for index in range(1,steps+1):
                linear=index/steps
                progress=linear * linear * (3 - 2 * linear)
                x=start[0]+(end[0]-start[0])*progress
                y=start[1]+(end[1]-start[1])*progress
                self.cursor_event(env,x,y,'canvas')
                mouse('mouseMoved',x,y,button)
                if duration_ms:
                    time.sleep(max(.001,duration_ms/1000/steps))
        mods=0
        for token in modifiers or []:
            try: mods |= self._key_definition(token)[3]
            except ValueError: pass
        if action == 'connect' or action == 'move':
            focus_board()
            self.cursor_event(env,from_point[0],from_point[1],'canvas')
            mouse('mouseMoved',from_point[0],from_point[1], 'none', 1, mods)
            mouse('mousePressed',from_point[0],from_point[1], 'left', 1, mods)
            move_path(from_point,to_point,'left')
            mouse('mouseReleased',to_point[0],to_point[1], 'left', 1, mods)
        elif action == 'pan':
            focus_board()
            self.cursor_event(env,from_point[0],from_point[1],'canvas')
            mouse('mouseMoved',from_point[0],from_point[1], 'none', 1, mods)
            mouse('mousePressed',from_point[0],from_point[1], 'middle', 1, mods)
            move_path(from_point,to_point,'middle')
            mouse('mouseReleased',to_point[0],to_point[1], 'middle', 1, mods)
        elif action == 'zoom':
            focus_board()
            self.cursor_event(env,point[0],point[1],'canvas')
            mouse('mouseMoved',point[0],point[1], 'none', 1, mods)
            cdp.send('Input.dispatchMouseEvent', {'type':'mouseWheel','x':point[0],'y':point[1],
                'deltaX':0,'deltaY':float(delta_y),'modifiers':mods})
        elif action == 'select':
            focus_board()
            self.cursor_event(env,point[0],point[1],'canvas')
            mouse('mouseMoved',point[0],point[1], 'none', 1, mods)
            mouse('mousePressed',point[0],point[1], 'left', 1, mods)
            mouse('mouseReleased',point[0],point[1], 'left', 1, mods)
        elif action == 'disconnect':
            focus_board()
            self.cursor_event(env,point[0],point[1],'canvas')
            mouse('mouseMoved',point[0],point[1], 'none', 1, mods)
            mouse('mousePressed',point[0],point[1], 'left', 1, mods)
            mouse('mouseReleased',point[0],point[1], 'left', 1, mods)
            focus_board()
            self._dispatch_keys(cdp,['DELETE'])
        elif action == 'edit':
            focus_board()
            self.cursor_event(env,point[0],point[1],'canvas')
            mouse('mouseMoved',point[0],point[1], 'none', 2, mods)
            # A few canvas editors only synthesize dblclick after two complete
            # click cycles. Sending both cycles keeps those editors compatible
            # while clickCount=2 preserves the native double-click semantics.
            mouse('mousePressed',point[0],point[1], 'left', 1, mods)
            mouse('mouseReleased',point[0],point[1], 'left', 1, mods)
            mouse('mousePressed',point[0],point[1], 'left', 2, mods)
            mouse('mouseReleased',point[0],point[1], 'left', 2, mods)
            if replace:
                self._dispatch_keys(cdp,['CTRL+A','BACKSPACE'])
            if text is not None:
                for char in text:
                    cdp.send('Input.dispatchKeyEvent',{'type':'char','text':char})
        elif action == 'cancel':
            self._dispatch_keys(cdp,['ESC'])
        return {'ok':True,'action':action,'trusted':True,
                'point':point,'from_point':from_point,'to_point':to_point,
                'duration_ms':round(duration_ms, 2)}

    def scroll_into_view(self, env: str | None, element_id: str | None = None,
                         selector: str | None = None) -> dict:
        resolved_env = env or self.env_state().get("active", "")
        observation = self.observations.get(self.observation_key(env))
        item = None
        if element_id:
            try:
                if observation is None:
                    raise KeyError(element_id)
                item = observation.by_id(element_id)
            except KeyError:
                return {'ok':False,'action_sent':False,'error_code':'STALE_OBSERVATION',
                        'error':'Element id is not from the latest observe; observe again before scrolling.',
                        'next_action':'observe'}
            selector = item.get('selector')
        if not selector:
            return {'ok':False,'action_sent':False,'error_code':'SCROLL_TARGET_REQUIRED',
                    'error':'Provide an observed id or a CSS selector to scroll into view.'}
        cdp = self._cdp(env)
        script = element_expression(selector, item or {}, NAME_JS + GEOMETRY_JS + """
            const [token,identity] = EXPECTED;
            if ((token && String(performance.timeOrigin) !== token) || !matchesIdentity(el,identity)) return null;
            el.scrollIntoView({block:'center', inline:'center', behavior:'instant'});
            const ctx=layoutContext(parents), r=targetBox(el,ctx);
            return {box:[r.x,r.y,r.width,r.height],point:pickPoint(el,root,ctx,r,true)};
        """.replace("EXPECTED", json.dumps([observation.document_token if item else None,
            self._identity(item) if item else None])))
        result = cdp.evaluate(script, timeout=5)
        if not result:
            return {'ok':False,'action_sent':False,'error_code':'TARGET_NOT_FOUND',
                    'error':'The observed element is no longer in the document.',
                    'next_action':'observe'}
        return {'ok':True,'element':element_id,'selector':selector,
                'box':result['box'],'point':result['point']}

    def upload_file(self, env: str | None, element_id: str, path: str) -> dict:
        resolved_env = env or self.env_state().get("active", "")
        observation = self.observations.get(self.observation_key(env))
        try:
            if observation is None:
                raise KeyError(element_id)
            item = observation.by_id(element_id)
        except KeyError:
            return {'ok':False,'action_sent':False,'error_code':'STALE_OBSERVATION',
                    'error':'Element id is not from the latest observe; observe again before uploading.',
                    'next_action':'observe'}
        if item.get('tag') != 'input' or item.get('input_type') != 'file':
            return {'ok':False,'action_sent':False,'error_code':'FILE_INPUT_REQUIRED',
                    'error':'upload_file requires an input type file control.'}
        file_path = Path(path).expanduser().resolve()
        if not file_path.is_file():
            return {'ok':False,'action_sent':False,'error_code':'FILE_NOT_FOUND',
                    'error':'The selected upload file does not exist.'}
        cdp = self._cdp(env)
        root = cdp.send('DOM.getDocument', {'depth': 1})['result']['root']['nodeId']
        node = cdp.send('DOM.querySelector', {'nodeId': root, 'selector': item['selector']})['result'].get('nodeId')
        if not node:
            return {'ok':False,'action_sent':False,'error_code':'FILE_INPUT_NOT_FOUND',
                    'error':'The upload control is no longer in the document.',
                    'next_action':'observe'}
        cdp.send('DOM.setFileInputFiles', {'nodeId':node,'files':[str(file_path)]})
        return {'ok':True,'element':element_id,'file_name':file_path.name,
                'file_count':1,'trusted':False,'mode':'browser-file-picker'}

    def download_wait(self, env: str | None, timeout_ms: int = 30000,
                      wait: bool = True) -> dict:
        resolved_env = env or self.env_state().get('active', '')
        folder = DATA_ROOT / 'downloads' / (resolved_env or 'active')
        folder.mkdir(parents=True, exist_ok=True)
        before = {item.name: (item.stat().st_mtime_ns, item.stat().st_size)
                  for item in folder.iterdir() if item.is_file()}
        cdp = self._cdp(env)
        behavior = {'behavior':'allow','downloadPath':str(folder)}
        reply = cdp.send('Page.setDownloadBehavior', behavior, timeout=5)
        if reply.get('error'):
            cdp.send('Browser.setDownloadBehavior', behavior, timeout=5)
        if not wait:
            return {'ok':True,'env':resolved_env,'configured':True,
                    'download_dir':str(folder)}
        timeout = max(0, min(120000, int(timeout_ms))) / 1000
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            candidates = [item for item in folder.iterdir()
                          if item.is_file() and not item.name.endswith('.crdownload') and
                          (item.name not in before or
                           (item.stat().st_mtime_ns, item.stat().st_size) != before[item.name])]
            if candidates:
                chosen = max(candidates, key=lambda item: item.stat().st_mtime)
                return {'ok':True,'env':resolved_env,'file_name':chosen.name,
                        'path':str(chosen),'size':chosen.stat().st_size}
            time.sleep(.1)
        return {'ok':False,'error_code':'DOWNLOAD_TIMEOUT',
                'error':'No completed download appeared before the timeout.',
                'download_dir':str(folder),'timeout_ms':int(timeout_ms)}

    def clipboard(self, env: str | None, mode: str, text: str | None = None) -> dict:
        cdp = self._cdp(env)
        if mode == 'write':
            if not isinstance(text, str):
                return {'ok':False,'error_code':'INVALID_CLIPBOARD_TEXT','error':'clipboard.write requires text.'}
            raw = cdp.evaluate("navigator.clipboard.writeText(" + json.dumps(text) + ").then(()=>true).catch(()=>false)", timeout=5, await_promise=True)
            if raw is not True:
                return {'ok':False,'error_code':'CLIPBOARD_WRITE_DENIED','error':'The page or browser denied clipboard write access.'}
            return {'ok':True,'mode':'write','length':len(text)}
        if mode == 'read':
            raw = cdp.evaluate("navigator.clipboard.readText().then(v=>JSON.stringify({ok:true,text:v})).catch(e=>JSON.stringify({ok:false,error:String(e)}))", timeout=5, await_promise=True)
            result = json.loads(raw or '{}') if raw else {}
            if not result.get('ok'):
                return {'ok':False,'error_code':'CLIPBOARD_READ_DENIED','error':'The page or browser denied clipboard read access.'}
            return {'ok':True,'mode':'read','text':result.get('text','')}
        return {'ok':False,'error_code':'INVALID_CLIPBOARD_MODE','error':'clipboard.mode must be read or write.'}

    def accessibility_tree(self, env: str | None, limit: int = 120) -> dict:
        cdp = self._cdp(env)
        reply = cdp.send('Accessibility.getFullAXTree', timeout=10)
        if reply.get('error'):
            return {'ok':False,'error_code':'ACCESSIBILITY_UNAVAILABLE',
                    'error':reply['error'].get('message','accessibility tree unavailable')}
        nodes = (reply.get('result') or {}).get('nodes') or []
        return {'ok':True,'nodes':nodes[:max(1,min(500,int(limit)))],
                'total':len(nodes)}

    def select_options(self, env: str | None, element_id: str,
                       values: Any = None) -> dict:
        """Select one or more native HTML options through trusted keyboard input.

        The page is inspected for the current option list, then the focused
        native select is driven with Home, ArrowDown, and Ctrl+Space. This
        keeps input events in Chromium's normal trusted path and works for
        collapsed single-selects as well as multi-selects without opening a
        platform popup that the Agent cannot observe.
        """
        resolved_env = env or self.env_state().get("active", "")
        observation = self.observations.get(self.observation_key(env))
        try:
            if observation is None:
                raise KeyError(element_id)
            item = observation.by_id(element_id)
        except KeyError:
            return {'ok': False, 'action_sent': False,
                    'error_code': 'STALE_OBSERVATION',
                    'error': 'Element id is not from the latest observation; observe again before selecting.',
                    'next_action': 'observe'}
        if item.get('tag') != 'select':
            return {'ok': False, 'action_sent': False,
                    'error_code': 'SELECT_CONTROL_REQUIRED',
                    'error': 'select works with native HTML select controls. For a custom dropdown, act on its combobox, observe again, then act on the option.',
                    'next_action': 'act_then_observe'}
        selector = item.get('selector')
        if not selector:
            return {'ok': False, 'action_sent': False,
                    'error_code': 'SELECTOR_UNAVAILABLE',
                    'error': 'The select control has no stable selector; observe again.',
                    'next_action': 'observe'}
        if values is None:
            values = []
        if isinstance(values, str):
            requested = [values]
        elif isinstance(values, list):
            requested = [str(value) for value in values]
        else:
            return {'ok': False, 'action_sent': False,
                    'error_code': 'INVALID_SELECT_VALUES',
                    'error': 'select.values must be a string or an array of strings.'}
        requested = list(dict.fromkeys(requested))
        cdp = self._cdp(env)
        if observation.document_token:
            check = self._target_ready(env, observation, item)
            if not check.get('ok'):
                return check
            item = {**item, 'bbox': check['state']['box'], 'point': check['state'].get('point')}
        raw = cdp.evaluate(self._resolve_element_expression(
            selector, item, r"""if(el.tagName !== 'SELECT') return '';
            return JSON.stringify({multiple:el.multiple,
              options:Array.from(el.options,o=>({value:o.value,label:o.label.trim().replace(/\s+/g,' '),
                disabled:o.matches(':disabled')})),
              selected:Array.from(el.selectedOptions,o=>o.index)});"""), timeout=5)
        state = json.loads(raw or '{}') if raw else {}
        options = state.get('options') or []
        if not options:
            return {'ok': False, 'action_sent': False,
                    'error_code': 'SELECT_OPTIONS_UNAVAILABLE',
                    'error': 'The select control has no available options.'}
        multiple = bool(state.get('multiple'))
        if not multiple and len(requested) != 1:
            return {'ok': False, 'action_sent': False,
                    'error_code': 'SINGLE_SELECT_VALUE_COUNT',
                    'error': 'This control accepts exactly one option value.'}
        wanted = []
        missing = []
        for value in requested:
            matches = [i for i, option in enumerate(options)
                       if option['value'] == value and not option['disabled']]
            if not matches:
                matches = [i for i, option in enumerate(options)
                           if option['label'].casefold() == value.casefold() and not option['disabled']]
            if len(matches) > 1:
                return {'ok': False, 'action_sent': False, 'error_code': 'SELECT_OPTION_AMBIGUOUS',
                        'error': 'Multiple options match. Read the options and provide a unique value or label.',
                        'next_action': 'read', 'options': [options[i] for i in matches[:12]]}
            if not matches:
                missing.append(value)
            else:
                wanted.append(matches[0])
        if missing:
            return {'ok': False, 'action_sent': False,
                    'error_code': 'SELECT_OPTION_NOT_FOUND',
                    'error': 'Option value or label not found: ' + ', '.join(missing),
                    'options': [{'value': option.get('value', ''),
                                 'label': option.get('label', '')}
                            for option in options[:20] if not option.get('disabled')],
                    'option_count': len(options), 'next_action': 'read'}
        wanted = sorted(set(wanted))
        if wanted == state.get('selected'):
            self._remember_field(item, observation.document_token, 'selected', [options[i]['value'] for i in wanted])
            return {'ok': True, 'action_sent': False, 'element': element_id,
                    'selected': [options[i] for i in wanted], 'verified': True, 'multiple': multiple}
        # Hundreds of ArrowDown events are costly and can trigger intermediate
        # change handlers. Apply large or non-contiguous lists in one edit.
        if len(options) > 32 or any(o['disabled'] for o in options) or len({o['value'] for o in options}) != len(options):
            key = self.background_key()
            if key:
                self.require_background_input(key[1], key[2])
            payload = [observation.document_token, self._identity(item), wanted,
                       [[options[i]['value'], options[i]['label']] for i in wanted]]
            edit = element_expression(selector, item, NAME_JS + r"""
                const [token,identity,indices,expected] = PLAN;
                if (String(performance.timeOrigin) !== token || !matchesIdentity(el,identity) ||
                    el.matches(':disabled') || el.closest('[inert],[aria-disabled=true]') ||
                    !indices.every((i,j)=>el.options[i] && !el.options[i].matches(':disabled') &&
                      el.options[i].value === expected[j][0] && clean(el.options[i].label) === expected[j][1]))
                  return false;
                const wanted = new Set(indices);
                for (const o of el.options) o.selected = wanted.has(o.index);
                const Event = el.ownerDocument.defaultView.Event;
                el.dispatchEvent(new Event('input', {bubbles:true,composed:true}));
                el.dispatchEvent(new Event('change', {bubbles:true}));
                return true;
            """.replace('PLAN', json.dumps(payload)))
            if cdp.evaluate(edit, timeout=5) is not True:
                return {'ok': False, 'action_sent': False, 'error_code': 'STALE_OBSERVATION',
                        'next_action': 'observe'}
            selected = cdp.evaluate(element_expression(selector, item, NAME_JS + """
                if (String(performance.timeOrigin) !== TOKEN) return null;
                return Array.from(el.selectedOptions,o=>[o.value,clean(o.label)]);
            """.replace('TOKEN', json.dumps(observation.document_token))), timeout=3)
            if selected != payload[-1]:
                return {'ok': False, 'action_sent': True, 'error_code': 'SELECT_NOT_APPLIED',
                        'outcome_unknown': True, 'next_action': 'observe'}
            self._remember_field(item, observation.document_token, 'selected', [options[i]['value'] for i in wanted])
            return {'ok': True, 'element': element_id, 'multiple': multiple, 'trusted': False,
                    'mode': 'dom-events', 'verified': True, 'selected': [options[i] for i in wanted]}
        x, y, w, h = item['bbox']
        cx, cy = x + max(1, w) // 2, y + max(1, h) // 2
        if item.get('point'):
            cx, cy = item['point']
        self.cursor_event(env, cx, cy, 'select')
        for event_type in ('mousePressed', 'mouseReleased'):
            cdp.send('Input.dispatchMouseEvent', {
                'type': event_type, 'x': cx, 'y': cy,
                'button': 'left', 'clickCount': 1})

        def key(key_name: str, code: str, virtual_key: int,
                modifiers: int = 0) -> None:
            for event_type in ('keyDown', 'keyUp'):
                cdp.send('Input.dispatchKeyEvent', {
                    'type': event_type, 'key': key_name, 'code': code,
                    'windowsVirtualKeyCode': virtual_key,
                    'nativeVirtualKeyCode': virtual_key,
                    'modifiers': modifiers})

        key('Home', 'Home', 36)
        if multiple:
            if 0 not in wanted:
                key(' ', 'Space', 32, 2)
            for index in range(1, len(options)):
                key('ArrowDown', 'ArrowDown', 40, 2)
                if index in wanted:
                    key(' ', 'Space', 32, 2)
        else:
            for _ in range(wanted[0] if wanted else 0):
                key('ArrowDown', 'ArrowDown', 40)
        key('Enter', 'Enter', 13)
        # Input.dispatchKeyEvent acknowledges the browser-side enqueue before
        # the renderer runs the select's default action. Yield one renderer
        # task so the selection and its trusted input/change events settle
        # before reading the result.
        cdp.evaluate('new Promise(resolve => setTimeout(resolve, 0))',
                     timeout=5, await_promise=True)
        expected_indexes = wanted if multiple else [wanted[0] if wanted else 0]
        expected_values = [options[index].get('value', '')
                           for index in expected_indexes]
        selected = []
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline:
            selected_raw = cdp.evaluate(self._resolve_element_expression(
                selector, item, "return JSON.stringify(Array.from(el.selectedOptions).map(o=>({value:o.value,label:(o.textContent||'').trim()})));"), timeout=5)
            selected = json.loads(selected_raw or '[]') if selected_raw else []
            if [option.get('value', '') for option in selected] == expected_values:
                break
            time.sleep(0.01)
        if [option.get('value', '') for option in selected] != expected_values:
            return {'ok': False, 'action_sent': True,
                    'error_code': 'SELECT_NOT_APPLIED',
                    'error': 'The page did not apply the requested selection.',
                    'selected': selected,
                    'expected': expected_values,
                    'outcome_unknown': True,
                    'retry_hint': 'Observe the select again before retrying.'}
        self._remember_field(item, observation.document_token, 'selected', expected_values)
        return {'ok': True, 'element': element_id, 'multiple': multiple,
                'selected': selected, 'trusted': True, 'mode': 'keyboard', 'verified': True}

    def _set_custom_date_time(self, env: str | None, element_id: str,
                              item: dict, value: str) -> dict:
        """Operate the date/time picker used by custom survey controls."""
        cdp = self._cdp(env)
        selector = item.get('selector')
        if not selector:
            return {'ok': False, 'action_sent': False,
                    'error_code': 'DATE_TIME_SELECTOR_UNAVAILABLE',
                    'error': 'The custom date/time control has no stable selector.'}
        kind_raw = cdp.evaluate(
            "JSON.stringify((() => { const el=document.querySelector(" + json.dumps(selector) + ");"
            "if(!el) return ''; const cls=String(el.className);"
            "return /(^|[-_\\s])q-time([-_\\s]|$)/i.test(cls) ? 'time' : 'date'; })())")
        kind = json.loads(kind_raw or '"date"') if kind_raw else 'date'
        pattern = r'^\d{2}:\d{2}$' if kind == 'time' else r'^\d{4}-\d{2}-\d{2}$'
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            return {'ok': False, 'action_sent': False,
                    'error_code': 'INVALID_DATE_TIME_VALUE',
                    'error': 'Use YYYY-MM-DD for a custom date or HH:MM for a custom time.'}
        if item.get('point'):
            cx, cy = item['point']
        else:
            x, y, w, h = item['bbox']
            cx, cy = x + max(1, w) / 2, y + max(1, h) / 2

        def click(x: float, y: float) -> None:
            self.cursor_event(env, x, y, 'date-time')
            cdp.send('Input.dispatchMouseEvent',
                     {'type': 'mouseMoved', 'x': x, 'y': y, 'button': 'none'})
            time.sleep(0.02)
            for event_type in ('mousePressed', 'mouseReleased'):
                cdp.send('Input.dispatchMouseEvent',
                         {'type': event_type, 'x': x, 'y': y,
                          'button': 'left', 'clickCount': 1})

        def wait_box(css: str) -> bool:
            previous = None
            stable = 0
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                raw = cdp.evaluate(
                    "JSON.stringify((() => { const e=[...document.querySelectorAll(" +
                    json.dumps(css) + ")].find(x=>{const r=x.getBoundingClientRect(),s=getComputedStyle(x);"
                    "return r.width>0&&r.height>0&&s.display!=='none'&&s.visibility!=='hidden'});"
                    "if(!e) return null; const r=e.getBoundingClientRect(); return [r.x,r.y,r.width,r.height]; })())")
                box = json.loads(raw or 'null') if raw else None
                if box and previous and max(abs(box[i] - previous[i]) for i in range(4)) < 1:
                    stable += 1
                    if stable >= 2:
                        return True
                else:
                    stable = 0
                previous = box
                time.sleep(0.05)
            return bool(previous)

        click(cx, cy)
        if kind == 'date':
            year, month, day = map(int, value.split('-'))
            wait_box('.ws-date-picker')
            for _ in range(24):
                state = None
                for _attempt in range(20):
                    raw = cdp.evaluate("""JSON.stringify((() => {
                      const panel=[...document.querySelectorAll('.ws-date-picker')].find(e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>0&&r.height>0&&s.display!=='none'&&s.visibility!=='hidden'});
                      if(!panel) return null; const header=panel.querySelector('.ws-date-picker__header');
                      const nums=((header?.innerText||'').match(/\\d+/g)||[]).map(Number);
                      return {year:nums[0]||0,month:nums[1]||0};
                    })())""")
                    state = json.loads(raw or 'null') if raw else None
                    if state:
                        break
                    time.sleep(0.05)
                if not state or not state.get('year'):
                    return {'ok': False, 'action_sent': True,
                            'error_code': 'CUSTOM_DATE_PANEL_NOT_FOUND',
                            'error': 'The custom date picker did not open.',
                            'outcome_unknown': True}
                current = state['year'] * 12 + state['month']
                target = year * 12 + month
                if current == target:
                    break
                direction = 'next' if current < target else 'prev'
                raw = cdp.evaluate("JSON.stringify((() => { const panel=[...document.querySelectorAll('.ws-date-picker')].find(e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0}); if(!panel) return null; const b=panel.querySelector(" + json.dumps('.ws-date-picker__' + direction + '-btn') + "); if(!b) return null; const r=b.getBoundingClientRect(); return [r.left+r.width/2,r.top+r.height/2]; })())")
                arrow = json.loads(raw or 'null') if raw else None
                if not arrow:
                    return {'ok': False, 'action_sent': True,
                            'error_code': 'CUSTOM_DATE_NAVIGATION_UNAVAILABLE',
                            'error': 'The custom date picker has no month navigation button.',
                            'outcome_unknown': True}
                click(float(arrow[0]), float(arrow[1]))
                wait_box('.ws-date-picker')
            wait_box('.ws-date-picker')
            raw = cdp.evaluate("JSON.stringify((() => { const panel=[...document.querySelectorAll('.ws-date-picker')].find(e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0}); if(!panel) return null; const cells=[...panel.querySelectorAll('td')].filter(e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e); return r.width>0&&r.height>0&&s.display!=='none'&&!e.classList.contains('prev-month')&&!e.classList.contains('next-month')&&!e.classList.contains('disabled')&&e.textContent.trim()===" + json.dumps(str(day)) + "}); const e=cells[cells.length-1]; if(!e) return null; const r=e.getBoundingClientRect(); return [r.left+r.width/2,r.top+r.height/2]; })())")
            cell = json.loads(raw or 'null') if raw else None
            if not cell:
                return {'ok': False, 'action_sent': True,
                        'error_code': 'CUSTOM_DATE_NOT_VISIBLE',
                        'error': 'The requested date is not visible in the custom calendar.',
                        'outcome_unknown': True}
            click(float(cell[0]), float(cell[1]))
        else:
            hour, minute = value.split(':')
            wait_box('.ws-time-panel')
            for column, wanted in enumerate((hour, minute)):
                option = None
                for _attempt in range(20):
                    raw = cdp.evaluate("JSON.stringify((() => { const panel=[...document.querySelectorAll('.ws-time-panel')].find(e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0}); if(!panel) return null; const list=panel.querySelectorAll('.ws-time-spinner__list')[" + str(column) + "]; if(!list) return null; const e=[...list.querySelectorAll('.ws-time-spinner__item')].find(x=>x.textContent.trim()===" + json.dumps(wanted) + "); if(!e) return null; e.scrollIntoView({block:'center'}); const r=e.getBoundingClientRect(); return [r.left+r.width/2,r.top+r.height/2]; })())")
                    option = json.loads(raw or 'null') if raw else None
                    if option:
                        # Scrolling a spinner item can animate the list after
                        # its first rect is returned. Re-read the settled point
                        # before sending the trusted click.
                        time.sleep(0.12)
                        raw = cdp.evaluate("JSON.stringify((() => { const panel=[...document.querySelectorAll('.ws-time-panel')].find(e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0}); if(!panel) return null; const list=panel.querySelectorAll('.ws-time-spinner__list')[" + str(column) + "]; const e=[...list.querySelectorAll('.ws-time-spinner__item')].find(x=>x.textContent.trim()===" + json.dumps(wanted) + "); if(!e) return null; const r=e.getBoundingClientRect(); return [r.left+r.width/2,r.top+r.height/2]; })())")
                        option = json.loads(raw or 'null') if raw else None
                    if option:
                        break
                    time.sleep(0.05)
                if not option:
                    return {'ok': False, 'action_sent': True,
                            'error_code': 'CUSTOM_TIME_OPTION_NOT_FOUND',
                            'error': 'The requested time option is not available.',
                            'outcome_unknown': True}
                click(float(option[0]), float(option[1]))
        return {'ok': True, 'element': element_id, 'input_type': 'custom-' + kind,
                'value': value, 'trusted': True, 'mode': 'custom-picker'}

    def set_date_time(self, env: str | None, element_id: str,
                      value: str) -> dict:
        """Set a native date/time input using its HTML value format."""
        resolved_env = env or self.env_state().get("active", "")
        observation = self.observations.get(self.observation_key(env))
        try:
            if observation is None:
                raise KeyError(element_id)
            item = observation.by_id(element_id)
        except KeyError:
            return {'ok': False, 'action_sent': False,
                    'error_code': 'STALE_OBSERVATION',
                    'error': 'Element id is not from the latest observation; observe again before setting date or time.',
                    'next_action': 'observe'}
        if item.get('control_kind') == 'custom-date-time':
            return self._set_custom_date_time(env, element_id, item, value)
        input_type = item.get('input_type') or ''
        patterns = {
            'date': r'^\d{4}-\d{2}-\d{2}$',
            'time': r'^\d{2}:\d{2}(?::\d{2}(?:\.\d{1,3})?)?$',
            'datetime-local': r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,3})?)?$',
            'month': r'^\d{4}-\d{2}$',
            'week': r'^\d{4}-W\d{2}$',
        }
        if input_type not in patterns:
            return {'ok': False, 'action_sent': False,
                    'error_code': 'DATE_TIME_CONTROL_REQUIRED',
                    'error': 'date_time works with native date, time, datetime-local, month, or week inputs.'}
        if not isinstance(value, str) or not re.fullmatch(patterns[input_type], value):
            return {'ok': False, 'action_sent': False,
                    'error_code': 'INVALID_DATE_TIME_VALUE',
                    'error': f'Use the HTML {input_type} value format.'}
        selector = item.get('selector')
        cdp = self._cdp(env)
        if observation.document_token:
            check = self._target_ready(env, observation, item)
            if not check.get('ok'):
                return check
            item = {**item, 'bbox': check['state']['box'], 'point': check['state'].get('point')}
        x, y, w, h = item['bbox']
        cx, cy = x + max(1, w) // 2, y + max(1, h) // 2
        if item.get('point'):
            cx, cy = item['point']
        self.cursor_event(env, cx, cy, 'date-time')
        for event_type in ('mousePressed', 'mouseReleased'):
            cdp.send('Input.dispatchMouseEvent', {
                'type': event_type, 'x': cx, 'y': cy,
                'button': 'left', 'clickCount': 1})
        script = (
            "if (el.tagName !== 'INPUT' || el.type !== " + json.dumps(input_type) + ") return ''; const setter = "
            "Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;"
            "setter.call(el, " + json.dumps(value) + ");"
            "el.dispatchEvent(new Event('input', {bubbles:true}));"
            "el.dispatchEvent(new Event('change', {bubbles:true}));"
            "el.blur(); return JSON.stringify({value:el.value,valid:el.value === " +
            json.dumps(value) + "});")
        script = self._resolve_element_expression(selector, item, script)
        raw = cdp.evaluate(script, timeout=5)
        state = json.loads(raw or '{}') if raw else {}
        if state.get('value') != value:
            return {'ok': False, 'action_sent': True,
                    'error_code': 'DATE_TIME_NOT_APPLIED',
                    'error': 'The browser rejected the supplied date or time value.',
                    'value': state.get('value', ''), 'outcome_unknown': True,
                    'retry_hint': 'Observe the control and verify its min, max, and step constraints.'}
        return {'ok': True, 'element': element_id, 'input_type': input_type,
                'value': value, 'trusted': False, 'mode': 'native-form-events'}

    def menu_select(self, env: str | None, element_id: str,
                    path: list[str], timeout_ms: int = 10000) -> dict:
        """Click a trigger and then each visible item in a cascading menu path."""
        resolved_env = env or self.env_state().get('active', '')
        observation = self.observations.get(self.observation_key(env))
        try:
            if observation is None:
                raise KeyError(element_id)
            trigger = observation.by_id(element_id)
        except KeyError:
            return {'ok': False, 'action_sent': False,
                    'error_code': 'STALE_OBSERVATION',
                    'error': 'Element id is not from the latest observation; observe again before opening the menu.',
                    'next_action': 'observe'}
        if not isinstance(path, list) or not path or any(not isinstance(label, str) or not label.strip() for label in path):
            return {'ok': False, 'action_sent': False,
                    'error_code': 'INVALID_MENU_PATH',
                    'error': 'menu_select.path must contain one or more non-empty labels.'}
        if not trigger.get('selector'):
            return {'ok': False, 'action_sent': False,
                    'error_code': 'MENU_TRIGGER_UNAVAILABLE',
                    'error': 'The menu trigger has no stable selector; observe again.',
                    'next_action': 'observe'}
        cdp = self._cdp(env)
        if observation.document_token:
            check = self._target_ready(env, observation, trigger)
            if not check.get('ok'):
                return check
            trigger = {**trigger, 'bbox': check['state']['box'], 'point': check['state'].get('point')}
        # Only related menu items can compete. A page-wide button with the
        # same name or an arbitrary suffix match must never be auto-clicked.
        def locate(label, opening=False):
            script = element_expression(trigger['selector'], trigger, GEOMETRY_JS + NAME_JS + r"""
                const [token,label,opening] = SEARCH;
                if (String(performance.timeOrigin) !== token) return {error:'STALE_OBSERVATION'};
                const ctx = layoutContext(parents);
                const normalize = s => clean(s).normalize('NFKC').toLowerCase();
                const key = s => normalize(s).replace(/^(?:[a-z]|\d+)[.)、．]\s*/i,'');
                const wanted = normalize(label);
                const menu = '[role=menu],[role=listbox],[role=tree],[popover]:popover-open';
                const strong = '[role=menuitem],[role=menuitemcheckbox],[role=menuitemradio],[role=option],'+
                  '[role=treeitem],[data-menu-item],[data-option],[class*="cascader-node"],'+
                  '[class*="menu-item"],[class*="option-item"],[class*="select-option"]';
                const owners = clean(el.getAttribute('aria-controls') || el.getAttribute('aria-owns')).split(' ')
                   .filter(Boolean).map(id=>root.getElementById(id)).filter(Boolean);
                const results = [];
                for (const node of root.querySelectorAll(strong + ',li,[role=gridcell],button,a,[class*="option"]')) {
                  if (node === el || node.contains(el) || node.matches(':disabled') ||
                      node.closest('[inert],[aria-disabled=true]')) continue;
                  const owned = owners.some(o=>o.contains(node));
                  const inMenu = node.matches(strong) || !!node.closest(menu);
                  if (opening && owners.length && !owned) continue;
                  if (!owned && !inMenu && (opening || !node.matches('li,[role=gridcell],[class*="option"]'))) continue;
                  const text = clean(node.getAttribute('aria-label') || node.innerText);
                  if (!text || (normalize(text) !== wanted && (!key(label) || key(text) !== key(label)))) continue;
                  if (!node.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})) continue;
                  const point = pickPoint(node, root, ctx, targetBox(node,ctx), true);
                  if (!point) continue;
                  const score = (owned ? 4 : 0) + (normalize(text) === wanted ? 2 : 0) + (inMenu ? 1 : 0);
                  results.push({node, score, x:point[0],y:point[1],label:text});
                }
                if (!results.length) return null;
                const best = Math.max(...results.map(item=>item.score));
                const matches = results.filter(item=>item.score === best);
                const distinct = matches.filter(m=>!matches.some(o=>o!==m && m.node.contains(o.node)));
                if (distinct.length !== 1) return {error:'MENU_ITEM_AMBIGUOUS'};
                const {x,y,label:actual} = distinct[0];
                return {x,y,label:actual};
            """.replace('SEARCH', json.dumps([observation.document_token, label, opening])))
            return cdp.evaluate(script, timeout=3)

        chosen = []
        sent = False

        def failure(code, label):
            return {'ok': False, 'action_sent': sent, 'error_code': code, 'path': chosen,
                    'error': 'Menu item missing, changed or ambiguous: ' + label,
                    'next_action': 'observe'}

        first = locate(path[0], opening=True)
        if first and first.get('error'):
            return failure(first['error'], path[0])
        if not first and trigger.get('aria_expanded') != 'true':
            result = self._act_at(env, observation, trigger, 'click')
            if result.get('ok') is False:
                return result
            sent = True
        timeout = max(0, min(30000, int(timeout_ms))) / 1000
        for label in path:
            deadline = time.monotonic() + timeout
            while True:
                state = locate(label)
                if state:
                    break
                if time.monotonic() >= deadline:
                    return failure('MENU_ITEM_NOT_FOUND', label)
                time.sleep(.04)
            if state.get('error'):
                return failure(state['error'], label)
            self.cursor_event(env, state['x'], state['y'], 'menu')
            cdp.send('Input.dispatchMouseEvent', {
                'type': 'mouseMoved', 'x': state['x'], 'y': state['y'], 'button': 'none'})
            time.sleep(.04)
            if locate(label) != state:
                return failure('MENU_ITEM_CHANGED', label)
            for event_type in ('mousePressed', 'mouseReleased'):
                cdp.send('Input.dispatchMouseEvent', {
                    'type': event_type, 'x': state['x'], 'y': state['y'],
                    'button': 'left', 'clickCount': 1})
            sent = True
            chosen.append(state['label'])
        return {'ok': True, 'element': element_id, 'path': chosen,
                'trusted': True, 'mode': 'cascading-menu'}

    @staticmethod
    def _preview_scroll_ready(cdp: Cdp, viewport: dict) -> bool:
        # Capturing a background tab makes document.hidden false. A page can
        # already report scrollY=0 after a reset while the compositor still
        # clamps the next gesture against the old offset. Wait for its next
        # frame, and never send input to a newly navigated or resized view.
        ready = cdp.evaluate("""new Promise(resolve => {
          const frame = requestAnimationFrame(() => {
            clearTimeout(timer);
            resolve({width:innerWidth, height:innerHeight, hidden:document.hidden,
                     token:String(performance.timeOrigin)});
          });
          const timer = setTimeout(() => {
            cancelAnimationFrame(frame);
            resolve(null);
          }, 1600);
        })""", timeout=3, await_promise=True)
        return ready == viewport

    def scroll(self, env: str | None, delta_x: float = 0,
               delta_y: float = 640, x: float | None = None,
               y: float | None = None, *, limit: int = OBSERVE_DEFAULT_LIMIT,
               viewport_only: bool = False) -> dict:
        if type(limit) is not int or type(viewport_only) is not bool:
            return {'ok': False, 'action_sent': False, 'error_code': 'INVALID_SCROLL'}
        cdp = self._cdp(env)
        viewport = cdp.evaluate('({width:innerWidth,height:innerHeight,hidden:document.hidden, '
                                'token:String(performance.timeOrigin)})')
        x = viewport['width'] / 2 if x is None else float(x)
        y = viewport['height'] / 2 if y is None else float(y)
        distance = math.hypot(delta_x, delta_y)
        if (not math.isfinite(distance) or not 0 <= x < viewport['width'] or
                not 0 <= y < viewport['height']):
            return {'ok': False, 'action_sent': False, 'error_code': 'INVALID_SCROLL',
                    'error': '滚动坐标或距离无效，请使用网页可视区域内的坐标。'}

        result = {'at': [x, y], 'delta_x': delta_x, 'delta_y': delta_y,
                  'observe_after_scroll': True}
        self.observations.pop(self.observation_key(env), None)
        hidden_before = (self._hidden_scroll_snapshot(cdp, (x, y))
                         if viewport['hidden'] and distance else None)
        if distance:
            key = self.background_key()
            preview = (not viewport['hidden'] and key is not None and
                       self.require_background_input(key[1], key[2]).get('selected') is False)
            if preview:
                if not self._preview_scroll_ready(cdp, viewport):
                    return {**result, 'ok': False, 'action_sent': False,
                            'error_code': 'SCROLL_VIEW_CHANGED', 'next_action': 'observe',
                            'error': '预览页已变化或未能完成绘制，请重新观察页面。'}
            else:
                self.cursor_event(env, x, y, 'scroll')
            if viewport['hidden']:
                # A hidden tab may have no compositor ticks to drive a gesture.
                cdp.send('Input.dispatchMouseEvent', {'type': 'mouseWheel', 'x': x, 'y': y,
                         'deltaX': delta_x, 'deltaY': delta_y})
            else:
                # Only the selected page needs the extended cursor animation.
                duration_ms = 10 if preview else min(480, max(150, distance / 2.4))
                speed = min(2_147_483_647, max(1, round(distance * (1000 / duration_ms))))
                cdp.send('Input.synthesizeScrollGesture', {'x': x, 'y': y,
                         'xDistance': -delta_x, 'yDistance': -delta_y, 'speed': speed,
                         'gestureSourceType': 'mouse', 'preventFling': True}, timeout=4)

        settled = self._wait_for_render(cdp, wheel_point=(x, y), hidden=viewport['hidden'])
        if viewport['hidden'] and distance and hidden_before:
            before_positions = hidden_before.get('positions') or []
            after_positions = settled.get('positions') or []
            moved = (len(before_positions) == len(after_positions) and
                     any(abs(float(a) - float(b)) > 0.5
                         for a, b in zip(before_positions, after_positions)))
            if not moved:
                # Hidden renderers can accept the CDP wheel event while their
                # compositor drops the scroll. Apply the same delta to the
                # actual scroll container, then wait for a fresh frame.
                settled['fallback'] = self._fallback_hidden_scroll(
                    cdp, (x, y), delta_x, delta_y)
                settled = {**settled, **self._wait_for_render(
                    cdp, wheel_point=(x, y), hidden=True)}
        result['render_settled'] = settled
        if not settled.get('settled') or settled.get('document_token') != viewport['token']:
            return {**result, 'ok': False, 'error_code': 'SCROLL_VIEW_CHANGED',
                    'error': '页面还在滚动、更新或已跳转，请重新观察页面后再操作。',
                    'next_action': 'observe'}
        try:
            observation = self.observe(env, limit=limit, viewport_only=viewport_only)
            if observation.get('document_token') != viewport['token']:
                self.observations.pop(self.observation_key(env), None)
                return {**result, 'ok': False, 'error_code': 'SCROLL_VIEW_CHANGED',
                        'error': '滚动后页面已跳转，请重新观察页面。', 'next_action': 'observe'}
            result['observation'] = observation
        except (OSError, RuntimeError, ValueError) as exc:
            return {**result, 'ok': False, 'observation_error': str(exc)[:160],
                    'error': '滚动后无法读取新画面，请重新观察页面。', 'next_action': 'observe'}
        return {**result, 'ok': True}

    _READ_TEXT_JS = r"""
    function readText(el, offset, limit, query) {
      if (!el) return {found:false};
      if (sensitiveText(el)) return {found:true,redacted:true};
      const text = el.matches('input,textarea') ? el.value : (el.innerText ?? el.textContent ?? '');
      const match = query ? text.indexOf(query,offset) : offset;
      if (match < 0) return {found:false};
      let start = query ? Math.max(offset, match-Math.min(120,Math.floor(limit/4))) : offset;
      if (start && /[\uDC00-\uDFFF]/.test(text[start])) start--;
      let end = Math.min(text.length,start+limit);
      if (end < text.length && /[\uD800-\uDBFF]/.test(text[end-1])) end++;
      return {found:true,text:text.slice(start,end),...(query ? {match_offset:match} : {}),
              ...(end < text.length ? {next_offset:end} : {})};
    }
    """

    @staticmethod
    def simple_read(args) -> bool:
        # Only bounded, selector-only text windows can share a DOM snapshot.
        # Other requests retain the original validation and per-step semantics.
        return (isinstance(args, dict) and not set(args) - {'selector','limit','offset','query'}
                and isinstance(args.get('selector'), str) and 0 < len(args['selector']) <= 2048
                and type(args.get('limit', 2000)) is int and 1 <= args.get('limit', 2000) <= 2000
                and type(args.get('offset', 0)) is int and 0 <= args.get('offset', 0) <= 100_000_000
                and isinstance(args.get('query', ''), str) and len(args.get('query', '')) <= 512)

    def read_windows(self, env: str, windows: list[dict]) -> list[dict]:
        if not 2 <= len(windows) <= 128 or not all(map(self.simple_read, windows)):
            raise ValueError('invalid read windows')
        script = """(windows => {
        """ + SENSITIVE_JS + self._READ_TEXT_JS + """
          const results = [];
          for (const {selector,offset=0,limit=2000,query=''} of windows) {
            let el;
            try { el = document.querySelector(selector); }
            catch {
              results.push({ok:false,action_sent:false,error_code:'INVALID_SELECTOR',
                            error:'请检查读取步骤的 CSS 选择器。'});
              break;
            }
            results.push(readText(el,offset,limit,query));
          }
          return results;
        })(""" + json.dumps(windows, separators=(',', ':')) + ")"
        result = self._cdp(env).evaluate(script, timeout=20)
        if (not isinstance(result, list) or not 1 <= len(result) <= len(windows)
                or any(not isinstance(row, dict) for row in result)
                or len(result) < len(windows) and result[-1].get('ok') is not False):
            raise BrowserControlUnavailable("未获取到完整的读取结果")
        return result

    # Resolve and validate an observed anchor in the same evaluation as the
    # read. A stale frame or replaced control must not fall back to the page.
    _READ_SCOPE_JS = CONTEXT_JS + NAME_JS + r"""
    function readScope(anchor) {
      if (!anchor) return {root:document};
      if (anchor.token && anchor.token !== String(performance.timeOrigin)) return null;
      const {root} = resolveContext(anchor);
      if (!root) return null;
      const controls = root.querySelectorAll(anchor.selector);
      if (controls.length !== 1 || !matchesIdentity(controls[0],anchor.identity)) return null;
      return {root,control:controls[0]};
    }
    """

    # A single read-only renderer evaluation keeps columns from the same DOM
    # revision, including pages that update/reorder the list while it is read.
    _READ_FIELDS_JS = r"""
    ((selector, fields, offset, limit, query, anchor) => {
    """ + _READ_SCOPE_JS + r"""
      const context = readScope(anchor);
      if (!context) return null;
      let records;
      try {
        records = context.root.querySelectorAll(selector);
        const validate = document.createDocumentFragment();
        for (const [,css] of fields) validate.querySelector(css);
      } catch {
        return {ok:false, action_sent:false, error_code:'INVALID_SELECTOR',
                error:'请检查行选择器和各列 CSS 选择器。'};
      }
      const result = {found:false, headers:fields.map(([label])=>label), rows:[]};
      const needle = clean(query).normalize('NFKC').toLowerCase();
      const visible = el => el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}) &&
                            el.getClientRects().length;
      let matches = 0, chars = 0;
      for (const record of records) {
        if (!visible(record)) continue;
        if (!needle && matches < offset) { matches++; continue; }
        const issues = [];
        const row = fields.map(([,css], column) => {
          let node = record;
          if (css !== ':scope') {
            const nodes = record.querySelectorAll(css);
            if (!nodes.length) return null;
            if (nodes.length !== 1) {
              issues.push([column,'ambiguous']);
              return null;
            }
            node = nodes[0];
          }
          if (sensitiveText(node) || node.matches('input[type=hidden]')) {
            issues.push([column,'redacted']);
            return null;
          }
          if (!visible(node)) return null;
          return node.matches('input,textarea') ? node.value : clean(node.innerText);
        });
        if (needle && !row.some(value => value?.normalize('NFKC').toLowerCase().includes(needle))) continue;
        if (matches++ < offset) continue;
        const size = row.reduce((sum, v)=>sum+Math.min(400, v?.length || 0), 0);
        if (result.rows.length >= limit || chars + size > 8000) {
          result.next_offset = offset + result.rows.length;
          break;
        }
        for (const [column,reason] of issues) {
          (result.issues ??= {});
          result.issues[reason] = (result.issues[reason] || 0) + 1;
          if ((result.issue_cells?.length || 0) < 12)
            (result.issue_cells ??= []).push([result.rows.length,column,reason]);
        }
        result.found = true;
        result.rows.push(row.map(value=>{
          if (!value || value.length <= 400) return value;
          result.truncated_cells = true;
          return value.slice(0, /[\uD800-\uDBFF]/.test(value[399]) ? 399 : 400);
        }));
        chars += size;
      }
      return result;
    })
    """

    def read(self, env: str | None, selector: str = "body", limit: int = 2000, *,
             offset: int = 0, query: str = "", element_id: str | None = None,
             options: bool = False, rows: bool = False, links: bool = False,
             fields: dict[str, str] | None = None, context_id: str | None = None) -> dict:
        if (not isinstance(selector, str) or not selector or len(selector) > 2048 or
                type(offset) is not int or not 0 <= offset <= 100_000_000 or
                not isinstance(query, str) or len(query) > 512 or not 1 <= limit <= 100_000 or
                any(type(flag) is not bool for flag in (options, rows, links)) or
                sum((options, rows, links)) > 1):
            raise ValueError('invalid read selector, offset, limit or query')
        if context_id is not None and (element_id is not None or
                not isinstance(context_id, str) or not context_id):
            raise ValueError("read.context_id requires one observed control and cannot be combined with id")
        if fields is not None:
            if (element_id is not None or options or rows or links or not isinstance(fields, dict)
                    or not 1 <= len(fields) <= 16 or any(
                        not isinstance(k, str) or not k.strip() or len(k) > 64 or
                        not isinstance(v, str) or not v.strip() or len(v) > 512
                        for k, v in fields.items())):
                raise ValueError('read.fields requires 1–16 named CSS columns and a row selector')
        anchor = None
        handle = context_id if context_id is not None else element_id
        stale = {'ok': False, 'action_sent': False, 'error_code': 'STALE_OBSERVATION',
                 'next_action': 'observe'}
        if handle is not None:
            observation = self.observations.get(self.observation_key(env))
            if not observation:
                return stale
            try:
                item = observation.by_id(handle)
            except KeyError:
                return stale
            anchor = {key: item[key] for key in ('context_path', 'frame_path', 'shadow_path') if item.get(key)}
            anchor.update(token=observation.document_token, selector=item["selector"], identity=self._identity(item))
        if fields is not None:
            args = [selector, list(fields.items()), offset, min(limit, 100), query, anchor]
            script = self._READ_FIELDS_JS + "(..." + json.dumps(args) + ")"
            result = self._cdp(env).evaluate(script, timeout=20)
            if result is None and anchor:
                return stale
            if not isinstance(result, dict):
                raise BrowserControlUnavailable("未获取到完整的分列读取结果")
            return result
        script = """(() => {
        """ + self._READ_SCOPE_JS + self._READ_TEXT_JS + r"""
            const [anchor,direct,selector,offset,limit,query,options,asRows,links] = OPTIONS;
            const context = readScope(anchor);
            if (!context) return null;
            let el;
            try { el = direct ? context.control : context.root.querySelector(selector); }
            catch { return {ok:false, action_sent:false, error_code:'INVALID_SELECTOR',
                            error:'请检查读取步骤的 CSS 选择器。'}; }
            if (!el) return {found:false};
            if (sensitiveControl(el))
              return {found:true,redacted:true};
            if (links) {
              const result = {found:true,links:[]}, needle = query.toLowerCase();
              const seen = new Set();
              let i = 0, chars = 0;
              for (const a of el.matches('a[href]') ? [el] : el.querySelectorAll('a[href]')) {
                if (!a.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}) ||
                    !a.getClientRects().length || !a.getAttribute('href')?.trim()) continue;
                let url;
                try { url = new URL(a.getAttribute('href'), a.baseURI); } catch { continue; }
                if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) continue;
                const name = accessibleName(a);
                if (needle && !name.toLowerCase().includes(needle) && !url.href.toLowerCase().includes(needle)) continue;
                if (seen.has(url.href)) continue;
                seen.add(url.href);
                if (i++ < offset) continue;
                if (result.links.length >= Math.min(limit,100) || chars >= 8000) {
                  result.next_offset = offset + result.links.length;
                  break;
                }
                const row = {name:name.slice(0,160)};
                if (url.href.length <= 2048) row.url = url.href;
                else row.url_omitted = true;
                result.links.push(row);
                chars += row.name.length + (row.url?.length || 0);
              }
              return result;
            }
            if (asRows) {
              const tableSelector = 'table,[role=table],[role=grid],[role=treegrid]';
              const table = el.matches(tableSelector) ? el : el.querySelector(tableSelector);
              if (!table) return {found:false};
              const result = {found:true,rows:[]}, needle = query.toLowerCase();
              let i = 0, chars = 0;
              for (const row of table.querySelectorAll('tr,[role=row]')) {
                if (row.closest(tableSelector) !== table || !row.getClientRects().length ||
                    !row.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})) continue;
                const columns = Array.from(row.querySelectorAll(
                  'th,td,[role=cell],[role=rowheader],[role=columnheader],[role=gridcell]'
                )).filter(cell=>cell.closest('tr,[role=row]') === row && cell.getClientRects().length);
                if (!columns.length) continue;
                const cells = columns.slice(0,60).map(cell=>sensitiveText(cell) ? '' : clean(cell.innerText));
                if (columns.length > 60 || cells.some(s=>s.length > 400)) result.truncated_cells = true;
                if (!result.headers && columns.every(c=>c.matches('th,[role=columnheader]'))) {
                  result.headers = cells.map(s=>s.slice(0,400));
                  continue;
                }
                if (needle && !cells.some(s=>s.toLowerCase().includes(needle))) continue;
                if (i++ < offset) continue;
                if (result.rows.length === Math.min(limit,100) || chars >= 8000) {
                  result.next_offset = offset + result.rows.length;
                  break;
                }
                result.rows.push(cells.map(s=>s.slice(0,400)));
                chars += result.rows.at(-1).join('').length;
              }
              return result;
            }
            if (options) {
              if (el.localName !== 'select') return {found:false};
              const rows = [], needle = query.toLowerCase(), size = Math.min(limit,120);
              let i = 0;
              for (const o of el.options) {
                if (needle && !o.label.toLowerCase().includes(needle) &&
                    !o.value.toLowerCase().includes(needle)) continue;
                if (i++ < offset) continue;
                if (rows.length === size) return {found:true,options:rows,next_offset:offset+size};
                rows.push({value:o.value,label:o.label,...(o.selected ? {selected:true} : {}),
                           ...(o.matches(':disabled') ? {disabled:true} : {})});
              }
              return {found:true,options:rows};
            }
            return readText(el,offset,limit,query);
        })()
        """.replace("OPTIONS", json.dumps([anchor, element_id is not None, selector, offset, limit,
                                          query, options, rows, links]))
        result = self._cdp(env).evaluate(script, timeout=20)
        if result is None and anchor:
            return stale
        return result or {"found": False}

    def screenshot(self, env: str | None, element_id: str | None = None,
                   fast: bool = True) -> dict:
        """Capture a screenshot.

        Visible tabs use the low-latency renderer surface for `fast=True`.
        Hidden tabs use the compositor surface so a background scroll cannot
        leave the returned image on an older viewport.
        """
        clip = None
        if element_id:
            resolved_env = env or self.env_state().get("active", "")
            observation = self.observations.get(self.observation_key(env))
            if observation is None:
                raise RuntimeError("screenshot by element id needs a prior observe")
            x, y, w, h = observation.by_id(element_id)["bbox"]
            clip = {"x": x, "y": y, "width": max(8, w), "height": max(8, h), "scale": 1}
        cdp = self._cdp(env)
        # A renderer surface can retain the last visible frame while a tab is
        # parked in the background. The DOM scroll position then advances, but
        # a fast screenshot still shows the old viewport. Ask the compositor
        # for the current surface whenever the target is hidden. Visible tabs
        # keep the low-latency renderer path.
        hidden = bool(cdp.evaluate('document.hidden'))
        if fast and not hidden:
            params: dict[str, Any] = {"format": "jpeg", "quality": 60,
                                      "fromSurface": False}
        elif fast:
            params = {"format": "jpeg", "quality": 60, "fromSurface": True}
        else:
            params = {"format": "png", "fromSurface": True}
        if clip:
            params["clip"] = clip
        started = time.perf_counter()
        reply = cdp.send("Page.captureScreenshot", params, timeout=30)
        elapsed = (time.perf_counter() - started) * 1000
        self.last_screenshot_ms = round(elapsed, 1)
        data = (reply.get("result") or {}).get("data") or ""
        return {"bytes": len(data) * 3 // 4, "clip": clip,
                "ms": self.last_screenshot_ms, "fast": fast,
                "data_prefix": data[:48]}
