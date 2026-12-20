"""lan_bridge — the only component that talks to both DSH and the browser.

P0 surface:
  GET  /v1/health            liveness + capability flags
  GET  /v1/envs              environments with their live tabs
  POST /v1/task              {task_id?, env|targets, mode?, steps:[...]} -> results
  POST /v1/chat              {ask, session_id?} -> assistant text (proxies the SDK runtime)
  POST /v1/ping              tiny tool used by the DSH plugin to prove the chain

Auth: bearer token from `<workspace>/.lan-bridge.json`, generated on first start.
Every action lands in `logs/agent-audit.jsonl` (one line per step, per environment).
"""

from __future__ import annotations

import argparse
import json
from _nowindow import no_window
import logging
import os
import secrets
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import lru_cache
from io import BufferedReader
from urllib.parse import urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from _runtime_state import atomic_json

sys.path.insert(0, str(Path(__file__).parent))
from bluebean_paths import APP_ROOT, DATA_ROOT, PROFILE_DIR
from browser_backend import BackgroundTabInUse, BrowserBackend, BrowserControlUnavailable  # noqa: E402
from browser_results import compact_defaults, compact_result
from browser_task_control import BrowserJobs, task_lock
from dsh_sessions import SessionManager                              # noqa: E402
from session_browser_scope import SessionBrowserScopes               # noqa: E402
from bridge_runtime import source_revision

# Capture once at import. Reading the disk on each health request would make an
# old interpreter falsely claim it has loaded newly edited modules.
LOADED_RUNTIME_REVISION = source_revision(Path(__file__).resolve().parent)

LOG = logging.getLogger("lan_bridge")
PROTOCOL_VERSION = "1"
TOKEN_FILE = DATA_ROOT / ".lan-bridge.json"
AUDIT_FILE = DATA_ROOT / "logs" / "agent-audit.jsonl"
_AUDIT_LOCK = threading.Lock()

# Permission preset per §18 of the design doc; `full` is the operator's choice, so the
# bridge allows writes and only keeps the audit trail and the kill switch.
DEFAULT_PERMISSIONS = {
    "preset": "full",
    "envs": "any",
    "browser": {"read": "allow", "navigate": "allow", "click": "allow",
                "type": "allow", "clear": "allow", "key": "allow",
                "select": "allow", "check": "allow", "range": "allow",
                "drag": "allow",
                "canvas": "allow",
                "date_time": "allow", "menu_select": "allow",
                "scroll_into_view": "allow", "upload_file": "allow",
                "download_wait": "allow",
                "clipboard": "allow", "accessibility": "allow",
                "new_tab": "allow", "switch_tab": "allow", "close_tab": "allow",
                "dialog": "allow",
                "env_activate": "allow", "shot": "allow"},
    "max_parallel": 4,
    "audit": True,
    "kill_switch": False,
    "approval_timeout_s": 120,
}


def load_token(port_hint: int) -> tuple[int, str]:
    if TOKEN_FILE.exists():
        data = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        return port_hint, data["token"]
    # First launch publishes one complete endpoint only after bind succeeds.
    return port_hint, secrets.token_urlsafe(32)


def publish_endpoint(port: int, token: str) -> None:
    state = {"port": port, "token": token, "pid": os.getpid(),
             "app_root": str(APP_ROOT.resolve()), "data_root": str(DATA_ROOT.resolve())}
    atomic_json(TOKEN_FILE, state)


MUTATING_STEPS = {"act", "type", "clear", "key", "select", "check", "range",
                  "date_time", "menu_select", "scroll_into_view", "upload_file",
                  "drag", "download_wait",
                  "canvas", "clipboard", "accessibility",
                  "goto", "new_tab", "switch_tab", "close_tab", "dialog",
                  "clicks", "batch", "scroll"}

BACKGROUND_READS = {"observe", "read", "shot", "wait", "accessibility"}
BACKGROUND_STEPS = BACKGROUND_READS | {
    "act", "type", "clear", "key", "select", "check", "range", "drag",
    "canvas", "date_time", "menu_select", "scroll_into_view", "goto", "scroll", "wait_for",
}


def needs_approval(preset: str, step: str) -> bool:
    """`full` never asks; `workspace` asks before anything that changes the page."""
    return preset != "full" and step in MUTATING_STEPS


def page_url(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return None
        if parsed.username is not None or parsed.password is not None:
            return None
        port = parsed.port or {"http": 80, "https": 443}[parsed.scheme]
    except ValueError:
        return None
    return parsed.scheme, parsed.hostname, port, parsed.path or "/", parsed.query, parsed.fragment


def _open_audit():
    # Windows log readers can briefly deny shared write access. Only retry
    # obtaining a handle, never a partial write or the browser action itself.
    for delay in (.005, .015, .04, .08):
        try:
            return AUDIT_FILE.open("a", encoding="utf-8")
        except PermissionError:
            time.sleep(delay)
    return AUDIT_FILE.open("a", encoding="utf-8")


def audit(record: dict | list[dict]) -> None:
    AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True)
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    lines = []
    for entry in record if isinstance(record, list) else [record]:
        entry = {"ts": timestamp, **entry}
        if entry.get("step") in {"type", "clipboard", "canvas", "dialog", "wait_for"}:
            args = dict(entry.get("args") or {})
            for key in ("text", "prompt_text", "value"):
                if key in args:
                    args[key + "_length"] = len(str(args.pop(key)))
            entry["args"] = args
        lines.append(json.dumps(entry, ensure_ascii=False) + "\n")
    with _AUDIT_LOCK, _open_audit() as fh:
        fh.writelines(lines)


def page_steps(steps):
    """Coalesce adjacent plain reads. Never cross an action, wait or special read."""
    windows = []
    for step in steps:
        if BrowserBackend.simple_read(step.get("read")):
            windows.append(step["read"])
            if len(windows) == 128:
                yield "read", windows
                windows = []
            continue
        if windows:
            yield "read", windows if len(windows) > 1 else windows[0]
            windows = []
        yield next(iter(step.items()))
    if windows:
        yield "read", windows if len(windows) > 1 else windows[0]


def validate_proxy_config(value: str) -> str:
    """Validate Chromium's per-environment proxy URL form; never accept userinfo."""
    proxy = value.strip()
    if proxy.lower() in ("", "direct", "system"):
        return proxy.lower()
    try:
        parsed = urlsplit(proxy)
    except ValueError as exc:
        raise ValueError("代理地址格式无效") from exc
    if parsed.scheme.lower() not in {"http", "https", "socks4", "socks5"}:
        raise ValueError("代理协议仅支持 http、https、socks4、socks5、direct 或 system")
    if (not parsed.hostname or any(ch.isspace() for ch in parsed.hostname) or
            parsed.username is not None or parsed.password is not None):
        raise ValueError("代理地址需要主机名和端口；当前版本不支持代理用户名/密码认证")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("代理端口无效") from exc
    if port is None or not 1 <= port <= 65535:
        raise ValueError("代理端口必须是 1–65535")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("代理地址只能包含协议、主机和端口")
    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    return f"{parsed.scheme.lower()}://{host}:{port}"


class BrowserExecutionLock:
    """Exclusive access for environment switching and shared access for pinned tabs."""

    def __init__(self):
        self._condition = threading.Condition()
        self._background_requests = 0
        self._exclusive_waiters = 0
        self._active_tabs = set()
        self._queued_tabs = {}

    def acquire(self, blocking=True, *, job=None):
        condition = self._condition
        if job is not None and blocking:
            while not condition.acquire(timeout=.05):
                job.check()
        elif not condition.acquire(blocking):
            return False
        if not blocking and self._background_requests:
            condition.release()
            return False
        self._exclusive_waiters += 1
        try:
            try:
                self._wait(lambda: not self._background_requests, job)
            finally:
                self._exclusive_waiters -= 1
        except BaseException:
            condition.notify_all()
            condition.release()
            raise
        return True

    def release(self):
        self._condition.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()

    @contextmanager
    def foreground(self, job):
        self.acquire(job=job)
        try:
            yield
        finally:
            self.release()

    def _wait(self, predicate, job):
        if job is None:
            self._condition.wait_for(predicate)
            return
        while not predicate():
            job.check()
            self._condition.wait(.05)
        job.check()

    @contextmanager
    def background(self, job=None):
        condition = self._condition
        with task_lock(condition, job):
            self._wait(lambda: not self._exclusive_waiters, job)
            self._background_requests += 1
        try:
            yield
        finally:
            with condition:
                self._background_requests -= 1
                condition.notify_all()

    @contextmanager
    def tab(self, tab_id, limit, job=None):
        condition = self._condition
        ticket = object()
        with condition:
            queue = self._queued_tabs.setdefault(tab_id, [])
            queue.append(ticket)
            try:
                self._wait(lambda: queue[0] is ticket and tab_id not in self._active_tabs
                           and len(self._active_tabs) < limit, job)
                self._active_tabs.add(tab_id)
            finally:
                queue.remove(ticket)
                if not queue:
                    del self._queued_tabs[tab_id]
                condition.notify_all()
        try:
            yield
        finally:
            with condition:
                self._active_tabs.remove(tab_id)
                condition.notify_all()


class Bridge:
    def __init__(self) -> None:
        self.backend = BrowserBackend()
        self.snapshots: dict[str, dict] = {}
        self.udd = PROFILE_DIR
        self.approval_seq = 0
        self._approval_lock = threading.Lock()
        self.sessions = SessionManager(DATA_ROOT / ".dsh-sdk")
        self.permissions = dict(DEFAULT_PERMISSIONS)
        from environment_status import AgentActivity
        self.agent_activity = AgentActivity()
        self.browser_scopes = SessionBrowserScopes(
            DATA_ROOT / ".session-browser-scopes.json")
        from local_account_vault import LocalAccountVault
        profile_dir = self.udd / "Default"
        if not profile_dir.is_dir():
            profile_dir = self.udd
        self.account_vault = LocalAccountVault(profile_dir / "env-account-vault.dpapi.json")
        from env_management import EnvironmentManagement
        self.env_management = EnvironmentManagement(self)
        # Switching a parked environment changes the shared native window.
        self.execution_lock = BrowserExecutionLock()
        self._background_open_lock = threading.Lock()
        self._page_activity_lock = threading.Lock()
        self._page_activity = {}
        self._page_waiting = set()
        perm_file = DATA_ROOT / "lan-permissions.json"
        if perm_file.exists():
            try:
                self.permissions.update(json.loads(perm_file.read_text(encoding="utf-8")))
            except json.JSONDecodeError:
                pass

    # ------------------------------------------------------------------ steps

    # ------------------------------------------------------------------ approvals
    def ask_approval(self, env: str | None, step: str, args: dict,
                     *, check_pending=None, stop: threading.Event | None = None) -> tuple[bool, str]:
        """Ask the UI and wait for an answer; returns (allowed, decision_string)."""
        self.approval_seq += 1
        request_id = f"ap-{int(time.time())}-{self.approval_seq}"
        request_path = self.udd / "approval-request.json"
        response_path = self.udd / "approval-response.json"
        if response_path.exists():
            response_path.unlink()
        atomic_json(request_path, {
            "id": request_id, "env": env or "", "step": step, "args": args,
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        })
        deadline = time.monotonic() + float(self.permissions.get("approval_timeout_s", 120))
        next_check = time.monotonic()
        while time.monotonic() < deadline:
            try:
                if stop is not None and stop.is_set():
                    raise InterruptedError("已停止该标签页的任务")
                if check_pending is not None and time.monotonic() >= next_check:
                    check_pending()
                    next_check = time.monotonic() + 1
            except (InterruptedError, BrowserControlUnavailable, PermissionError):
                try:
                    request_path.unlink(missing_ok=True)
                except OSError:
                    LOG.warning("Could not remove cancelled browser approval", exc_info=True)
                raise
            try:
                answer = json.loads(response_path.read_text(encoding="utf-8"))
            except (FileNotFoundError, json.JSONDecodeError):
                answer = {}
            if isinstance(answer, dict) and answer.get("id") == request_id:
                allowed = bool(answer.get("allow"))
                print(f"[approval] {request_id} {step} -> "
                      f"{'allow' if allowed else 'deny'}", flush=True)
                return allowed, ("allow" if allowed else "deny")
            if stop is not None:
                stop.wait(0.05)
            else:
                time.sleep(0.05)
        print(f"[approval] {request_id} {step} -> timeout", flush=True)
        return False, "timeout"


    def ensure_live(self, env: str) -> None:
        """Activate the environment when it has no live tab.

        Single-window mode parks inactive environments: their CDP targets disappear, so a step
        would fail with "no live tab". Activating brings the tab back (and, per §33.3, is also
        what a trusted click needs).
        """
        if not env:
            raise ValueError("explicit environment required")
        live = self.backend.live_state(max_age=0)
        active = live.get("active")
        if active == env:
            return
        known = {entry.get("env_id") for entry in live.get("envs", [])}
        if env not in known:
            raise ValueError(f"unknown environment {env}")
        try:
            import env_cli
            profile = env_cli.resolve_profile_dir(self.udd)
            reply = env_cli.send(profile, {"command": "activate", "env_id": env}, 20)
        except Exception as exc:                                   # noqa: BLE001
            reply = {"ok": False, "error": str(exc)[:120]}
        audit({"step": "env_activate", "env": env, "args": {"from": active},
               "ms": 0, "preset": self.permissions.get("preset"),
               "decision": "allow" if reply.get("ok") else "failed"})
        if not reply.get("ok"):
            raise RuntimeError(f"cannot activate {env}: {reply.get('error', 'activation failed')}")
        # The native command reply is the authoritative acknowledgement. A second
        # list round-trip added latency to every click and could race with a status
        # reader on the single native command channel. Refresh lazily on next use.
        self.backend._live_cache = None
        self.backend._runtime_cache = None
        acknowledged = reply.get("active")
        if acknowledged and acknowledged != env:
            raise RuntimeError(f"environment activation returned unexpected active environment: {acknowledged}")

    def _execute_action(self, env, name, args, background_key):
        if "target" not in args:
            return self._apply_action(env, name, args, background_key)
        if (name not in {"act", "type", "clear", "check", "key", "read", "range", "select",
                        "date_time", "menu_select", "scroll_into_view"} or
                "id" in args or "selector" in args):
            return {"ok": False, "action_sent": False, "error_code": "INVALID_TARGET",
                    "error": "此动作不支持 target 或同时提供了 id、selector。"}
        with self.backend.named_target(env, args["target"]) as resolved:
            if not resolved["ok"]:
                return resolved
            by_id = {k: v for k, v in args.items() if k != "target"}
            by_id["id"] = resolved["id"]
            result = self._apply_action(env, name, by_id, background_key)
            # Private ids for name-based actions expire at the end of this step.
            result.pop("element", None)
            return result

    def run_step(self, env: str | None, step: dict, session_id: str | None = None) -> dict:
        with self.backend.step_context():
            return self._run_step(env, step, session_id)

    def _run_step(self, env: str | None, step: dict, session_id: str | None = None) -> dict:
        if len(step) != 1:
            raise ValueError(f"a step must have exactly one key, got {list(step)}")
        name, args = next(iter(step.items()))
        args = args or {}
        decision = "allow"
        preset = str(self.permissions.get("preset", "full"))
        background_key = self.backend.background_key() if isinstance(self.backend, BrowserBackend) else None
        if needs_approval(preset, name):
            approval_lock = getattr(self, "_approval_lock", None)
            if background_key:
                activity_key = (background_key[0], background_key[2])
                with self._page_activity_lock:
                    _, _, stop = self._page_activity[activity_key]
                    self._page_waiting.add(activity_key)

                def check_pending():
                    if self.backend._owned_background_tab(background_key[1], background_key[2]) is None:
                        raise BrowserControlUnavailable("指定标签页已关闭或不属于所选环境")

                try:
                    self._publish_page_activity()
                    next_check = time.monotonic()
                    while not approval_lock.acquire(timeout=0.05):
                        if stop.is_set():
                            raise InterruptedError("已停止该标签页的任务")
                        if time.monotonic() >= next_check:
                            check_pending()
                            next_check = time.monotonic() + 1
                    try:
                        if stop.is_set():
                            raise InterruptedError("已停止该标签页的任务")
                        allowed, decision = self.ask_approval(env, name, args, check_pending=check_pending, stop=stop)
                    finally:
                        approval_lock.release()
                finally:
                    with self._page_activity_lock:
                        self._page_waiting.discard(activity_key)
                    self._publish_page_activity()
            elif approval_lock is None:
                allowed, decision = self.ask_approval(env, name, args)
            else:
                with approval_lock:
                    stop = getattr(getattr(self.backend, '_step_local', None), 'task_stop', None)
                    allowed, decision = self.ask_approval(env, name, args, **({'stop': stop} if stop else {}))
            if not allowed:
                audit({"step": name, "env": env, "args": args, "ms": 0,
                       "preset": preset, "decision": decision})
                return {"step": name, "denied": True, "decision": decision,
                        "error": f"approval {decision}"}
        started = time.perf_counter()
        if background_key and name not in BACKGROUND_READS and (
                name != "wait_for" or args.get("auto_scroll")):
            self.backend.require_background_input(background_key[1], background_key[2])
        result = self._execute_action(env, name, args, background_key)
        if name in {"type", "clear"} and result.get("ok") is not False and result.get("verified") is not True:
            # Never let a dependent submit run after a truncated or unverifiable edit.
            result.update(ok=False, action_sent=True, outcome_unknown=True,
                          error_code="EDIT_NOT_VERIFIED", next_action="observe",
                          error="输入未通过页面回读核对。请检查格式、长度和校验状态，不要直接重试或提交。")
        if name in MUTATING_STEPS and result.get('ok') is not False:
            dialog = self.backend.pending_dialog(env)
            if isinstance(dialog, dict) and dialog:
                result.update(dialog, ok=False, action_sent=True, error_code='JAVASCRIPT_DIALOG_OPEN',
                              next_action={'kind':'browser_task','step':'dialog',
                                           'message':'先由用户或 Agent 处理当前网页对话框，再继续后续页面操作。'})
        changed = None
        snapshot_warning = None
        # Mutating steps answer "what happened" without a second round trip from the agent.
        if (name in MUTATING_STEPS and name not in {"accessibility", "clicks", "batch"} and
                result.get("ok") is not False and result.get("action_sent") is not False):
            key = background_key or env or ""
            before = self.snapshots.get(key, {})
            try:
                observed = self.backend.observations.get(key) if name == "scroll" and result.get('observation') else None
                after = getattr(observed, 'summary', None) or self.backend.snapshot(env)
                self.snapshots[key] = after
                changed = BrowserBackend.diff(before, after)
            except Exception as exc:
                # The action already succeeded. A failed optional fingerprint
                # must not make the agent replay a click/type/navigation.
                self.snapshots.pop(key, None)
                snapshot_warning = str(exc)[:200]
                self.backend._drop_session(key)
        elapsed = (time.perf_counter() - started) * 1000
        record = {"step": name, "env": env, "args": args, "ms": round(elapsed, 2),
                  "session_id": session_id,
                  "preset": preset,
                  "decision": decision}
        if changed is not None:
            record["changed"] = changed
        audit(record)
        payload = {"step": name, **result, "ms": round(elapsed, 2)}
        if session_id is not None and "typed" in payload:
            payload["typed_length"] = len(payload.pop("typed"))
        if snapshot_warning:
            payload['snapshot_warning'] = snapshot_warning
        if changed is not None:
            payload["changed"] = changed
        return payload

    def _apply_action(self, env, name, args, background_key):
        if name == "observe":
            result = self.backend.observe(
                env, int(args.get("limit", 160)),
                visual=bool(args.get('visual', False)),
                accessibility=bool(args.get('accessibility', False)),
                query=args.get('query', ''), role=args.get('role', ''), within=args.get('within', ''),
                offset=args.get('offset', 0), viewport_only=args.get('viewport_only', False),
                timeout_ms=args.get('timeout_ms'),
            )
            observation = self.backend.observations.get(background_key or result.get('env', env or ''))
            summary = getattr(observation,'summary',None)
            if isinstance(summary,dict):
                self.snapshots[background_key or env or ''] = summary
            else:
                self.snapshots.pop(background_key or env or '', None)
        elif name == "act":
            result = self.backend.act(env, args["id"], args.get("action", "click"))
        elif name == "type":
            result = self.backend.type_text(env, args["id"], args.get("text", ""), bool(args.get("replace", False)),
                                            **({"typing": args["typing"]} if "typing" in args else {}))
        elif name == "clear":
            result = self.backend.clear_text(env, args["id"])
        elif name == "key":
            result = self.backend.send_keys(env, args.get("id"), args.get("keys") or [])
        elif name == "select":
            result = self.backend.select_options(
                env, args["id"], args.get("values", args.get("value")))
        elif name == "check":
            if not isinstance(args.get("checked", True), bool):
                raise ValueError("check.checked must be boolean")
            result = self.backend.set_checked(env, args["id"], args.get("checked", True))
        elif name == "range":
            result = self.backend.set_range(env, args["id"], args.get("value"))
        elif name == "drag":
            result = self.backend.drag(env, args["from"], args["to"], args.get("duration_ms", 240))
        elif name == "canvas":
            result = self.backend.canvas_action(env, args.get("action", ""), args.get("selector"), args.get("point"), args.get("from_point"), args.get("to_point"), args.get("text"), bool(args.get("replace", False)), args.get("delta_y", 0), args.get("duration_ms", 300), args.get("modifiers"))
        elif name == "date_time":
            result = self.backend.set_date_time(env, args["id"], args.get("value", ""))
        elif name == "menu_select":
            result = self.backend.menu_select(
                env, args["id"], args.get("path") or [], args.get("timeout_ms", 10000))
        elif name == "scroll_into_view":
            result = self.backend.scroll_into_view(env, args.get("id"), args.get("selector"))
        elif name == "upload_file":
            result = self.backend.upload_file(env, args["id"], args["path"])
        elif name == "download_wait":
            result = self.backend.download_wait(env, args.get("timeout_ms", 30000), bool(args.get("wait", True)))
        elif name == "clipboard":
            result = self.backend.clipboard(env, args.get("mode", ""), args.get("text"))
        elif name == "accessibility":
            result = self.backend.accessibility_tree(env, args.get("limit", 120))
        elif name == "goto":
            result = self.backend.goto(env, args["url"], int(args["wait_ms"]) if "wait_ms" in args else None)
        elif name == "new_tab":
            result = self.backend.new_tab(env, args.get("url"))
        elif name == "switch_tab":
            result = self.backend.switch_tab(env, args.get("index", -1))
        elif name == "close_tab":
            result = self.backend.close_tab(env)
        elif name == "dialog":
            result = self.backend.handle_dialog(env, bool(args.get("accept", True)), args.get("prompt_text"))
        elif name == "clicks":
            selectors = args.get("selectors") or []
            trusted = bool(args.get("trusted", True))
            if args.get("selectorsFromObserve"):
                observation = self.backend.observations.get(env or "")
                ids = args.get("ids") or []
                if observation is None:
                    raise RuntimeError("clicks needs a prior observe in this env")
                selectors = [observation.by_id(item).get("href") or "" for item in ids]
            result = self.backend.click_selectors(env, selectors, trusted)
        elif name == "batch":
            result = self.backend.batch(env, args.get("ops") or [])
        elif name == "scroll":
            result = self.backend.scroll(
                env,
                float(args.get("delta_x", 0)),
                float(args.get("delta_y", 640)),
                float(args["x"]) if "x" in args else None,
                float(args["y"]) if "y" in args else None,
                **{k: args[k] for k in ("limit", "viewport_only") if k in args},
            )
        elif name == "read":
            if "fields" in args and (not isinstance(args["fields"], dict) or "selector" not in args):
                raise ValueError("read.fields requires a row selector and named CSS columns")
            if "context_id" in args and ("selector" not in args or not isinstance(args["context_id"], str)
                                         or not args["context_id"] or "id" in args):
                raise ValueError("read.context_id requires an observed control and a separate selector")
            result = self.backend.read(env, args.get("selector", "body"),
                                       int(args.get("limit", 20 if any(args.get(k) for k in
                                           ('rows', 'options', 'links', 'fields')) else 2000)),
                                       element_id=args.get('id'), offset=args.get('offset', 0),
                                       query=args.get('query', ''), options=args.get('options', False),
                                       rows=args.get('rows', False), links=args.get('links', False),
                                       **{k: args[k] for k in ("fields", "context_id") if k in args})
        elif name == "shot":
            result = self.backend.screenshot(env, args.get("id"))
        elif name == "wait":
            duration = float(args.get("ms", 200)) / 1000
            if not 0 <= duration <= 30:
                raise ValueError("wait.ms must be between 0 and 30000")
            stop = getattr(getattr(self.backend, '_step_local', None), 'task_stop', None)
            if stop is None:
                time.sleep(duration)
            elif stop.wait(duration):
                raise InterruptedError("DSH 已停止本次浏览器任务")
            result = {"waited_ms": args.get("ms", 200)}
        elif name == 'wait_for':
            if any(key in args for key in ("identity", "auto_scroll", "editable", "document_token", "_previous")):
                raise ValueError("unsupported page wait condition")
            result = self.backend.wait_for(env, **args)
        elif name == "env":
            result = {"note": "env switching happens through env_cli; use targets"}
        else:
            raise ValueError(f"unknown step {name!r}")
        return result

    def execution_busy(self) -> bool:
        # Health requests run on another HTTP thread. Observe the task/focus
        # lock without waiting or interrupting the operation holding it.
        lock = getattr(self, 'execution_lock', None)
        if lock is None:
            return False
        if not lock.acquire(blocking=False):
            return True
        lock.release()
        return False

    def run_task(self, payload: dict, *, session_id: str | None = None, job=None) -> dict:
        if not isinstance(payload, dict) or payload.get("response_format", "full") not in ("full", "compact"):
            return {"ok": False, "error": "invalid task or response_format"}
        compact = payload.get("response_format") == "compact"
        if compact:
            payload = compact_defaults(payload)
        if job is not None:
            job.check()
            result = self._dispatch_task(payload, session_id, job)
        else:
            result = self._dispatch_task(payload, session_id)
        return compact_result(result) if compact else result

    def _dispatch_task(self, payload: dict, session_id: str | None, job=None) -> dict:
        if session_id is not None and ("pages" in payload or payload.get("mode") == "parallel"):
            with self.execution_lock.background(job):
                return self._run_background_task(payload, session_id, job)
        with self.execution_lock.foreground(job) if job else self.execution_lock:
            if job:
                job.check()
            self.backend.strict_resolution = session_id is not None
            try:
                return self._run_task(payload, session_id=session_id, job=job)
            finally:
                self.backend.strict_resolution = False

    def _session_environment(self, session_id: str, env: str) -> str:
        self.browser_scopes.require(session_id, [env])
        manager = getattr(self, "env_management", None)
        if manager and hasattr(manager, "agent_session"):
            return manager.agent_session(self.browser_scopes, session_id, env)
        return manager.selected_session(env) if manager else env

    def _session_pages(self, session_id: str, environments: list[str]) -> dict:
        owners = {env: self._session_environment(session_id, env) for env in environments}
        if isinstance(self.backend, BrowserBackend):
            tabs = self.backend.tab_catalog(owners.values())
        else:
            live = self.backend.live_state(max_age=0).get("envs", []) if owners else []
            tabs = {row["env_id"]: row.get("tabs", []) for row in live}
        return {env: (owner, tabs.get(owner, [])) for env, owner in owners.items()}

    def _task_pages(self, session_id: str, environments: list[str], pages) -> dict:
        # A URL or an implicit selection needs the complete, current catalog.
        # For explicitly pinned tasks ask the native browser about each exact
        # target instead. CDP metadata is never proof of tab ownership.
        if (not pages or not all(page.get("tab_id") for page in pages) or
                not isinstance(self.backend, BrowserBackend) or not self.backend.tab_status_port):
            return self._session_pages(session_id, environments)
        catalog = {env: (self._session_environment(session_id, env), []) for env in environments}
        for page in pages:
            owner, tabs = catalog[page["env"]]
            tab = self.backend._owned_background_tab(owner, page["tab_id"])
            if tab is None:
                raise BrowserControlUnavailable("标签页已关闭或不属于所选环境")
            tabs.append(tab)
        try:
            endpoints = {target["id"]: target for target in self.backend.targets()}
        except (OSError, ValueError, RuntimeError, KeyError):
            endpoints = {}
        sampled = time.monotonic()
        for _, tabs in catalog.values():
            for tab in tabs:
                target = endpoints.get(tab["target_id"], {})
                tab["title"] = target.get("title", "")
                if target.get("webSocketDebuggerUrl"):
                    tab["_endpoint"] = (sampled, target)
        return catalog

    def _publish_page_activity(self) -> None:
        import env_cli
        path = env_cli.resolve_profile_dir(self.udd) / "agent-page-activity.json"
        with self._page_activity_lock:
            pages = {key[1]: self._page_state(key, stop)
                     for key, (_, _, stop) in self._page_activity.items()}
            try:
                atomic_json(path, {"pages": pages, "recent": list(pages)})
            except OSError:
                LOG.warning("Could not update browser tab activity", exc_info=True)

    def _page_state(self, key, stop):
        if stop.is_set():
            return "stopping"
        return "waiting" if key in self._page_waiting else "running"

    def page_activity(self, session_id: str, stop_tab_id: str | None = None) -> list[dict]:
        session_id = self.browser_scopes.session_key(session_id)
        with self._page_activity_lock:
            rows = []
            for (session, tab_id), (env, title, stop) in self._page_activity.items():
                if session != session_id:
                    continue
                if stop_tab_id == tab_id:
                    stop.set()
                rows.append({"env": env, "tab_id": tab_id, "title": title,
                             "state": self._page_state((session, tab_id), stop)})
        if stop_tab_id and any(row["tab_id"] == stop_tab_id for row in rows):
            self._publish_page_activity()
        return rows

    def _track_page_cache(self, key, active):
        """Bound idle observations across chats. Caller holds _page_activity_lock."""
        if not isinstance(self.backend, BrowserBackend):
            return
        idle = self.__dict__.setdefault('_idle_pages', {})
        now = time.monotonic()
        if not active and (key in self.backend.observations or key in getattr(self, 'snapshots', {})):
            idle[key] = now
        # Active pages are absent from this ordered dict and never evicted.
        while idle and (len(idle) > 128 or now - next(iter(idle.values())) >= 1800):
            oldest = next(iter(idle))
            idle.pop(oldest)
            self.backend.observations.pop(oldest, None)
            getattr(self, 'snapshots', {}).pop(oldest, None)
        if active:
            idle.pop(key, None)

    def _run_background_task(self, payload: dict, session_id: str, job=None) -> dict:
        if self.permissions.get("kill_switch"):
            return {"ok": False, "error": "bridge disabled by kill_switch"}
        if payload.get("mode", "parallel") != "parallel":
            return {"ok": False, "error": "pages requires parallel mode"}
        pages = payload.get("pages")
        shared_steps = payload.get("steps")
        if "pages" in payload:
            if ("env" in payload or "targets" in payload or not isinstance(pages, list) or
                    not 1 <= len(pages) <= 32 or any(
                        not isinstance(page, dict) or
                        not isinstance(page.get("env"), str) or not page["env"] or
                        ("tab_id" in page and (
                            not isinstance(page["tab_id"], str) or not page["tab_id"] or "url" in page)) or
                        ("url" in page and page_url(page["url"]) is None)
                        for page in pages)):
                return {"ok": False, "error": "pages requires 1–32 environments with optional tab_id or HTTP(S) URL"}
            environments = list(dict.fromkeys(page["env"] for page in pages))
        else:
            allowed = self.browser_scopes.get(session_id)["env_ids"]
            environments = payload.get("targets")
            env = payload.get("env")
            if "targets" in payload and ("env" in payload or not isinstance(environments, list)):
                return {"ok": False, "error": "use env or targets"}
            environments = environments or ([env] if "env" in payload else allowed)
            if environments == ["*"]:
                environments = allowed
            if not environments or any(not isinstance(item, str) or not item for item in environments):
                return {"ok": False, "error": "请选择本会话可操作的浏览器环境"}
            environments = list(dict.fromkeys(environments))
        try:
            self.browser_scopes.require(session_id, environments)
            catalog = self._task_pages(session_id, environments, pages)
        except (RuntimeError, ValueError, PermissionError) as exc:
            return {"ok": False, "error": str(exc), "scope_denied": isinstance(exc, PermissionError)}

        def selection_required(env, candidates):
            return {"ok": False, "error_code": "TAB_SELECTION_REQUIRED",
                    "error": "请选择要操作的标签页", "env": env,
                    "candidates": [{"tab_id": tab["target_id"], "title": tab.get("title", ""),
                                    "url": tab.get("url", "")} for tab in candidates]}

        jobs = {}
        titles = {}
        endpoints = {}
        planned = {}
        for page in pages if pages is not None else [{"env": env} for env in environments]:
            env = page["env"]
            owner, tabs = catalog[env]
            tabs = [tab for tab in tabs if tab.get("target_id")]
            tab_id = page.get("tab_id")
            url = page.get("url")
            if tab_id:
                if not any(tab["target_id"] == tab_id for tab in tabs):
                    return {"ok": False, "error": "标签页已关闭或不属于所选环境", "tab_id": tab_id}
            else:
                candidates = ([tab for tab in tabs if page_url(tab.get("url")) == page_url(url)]
                              if url else [tab for tab in tabs if tab.get("selected") is True] or tabs)
                if len(candidates) != 1 and (candidates or not url):
                    return selection_required(env, candidates)
                if candidates:
                    tab_id = candidates[0]["target_id"]
            steps = page.get("steps", shared_steps)
            if not isinstance(steps, list) or not steps:
                return {"ok": False, "error": "每个标签页需要至少一个步骤", "tab_id": tab_id}
            for step in steps:
                if not isinstance(step, dict) or len(step) != 1:
                    return {"ok": False, "error": "每个步骤必须包含一个动作"}
                name, args = next(iter(step.items()))
                if name not in BACKGROUND_STEPS or (args is not None and not isinstance(args, dict)):
                    return {"ok": False, "error": f"后台任务不支持此动作：{name}"}
                if name == "goto":
                    if page_url((args or {}).get("url")) is None:
                        return {"ok": False, "error": "后台导航需要有效的 HTTP 或 HTTPS 地址"}
                if name == "key":
                    keys = (args or {}).get("keys")
                    if not isinstance(keys, list) or not keys or any(
                            not isinstance(key, str) or "+" in key or key.upper() in
                            {"CONTROL", "CTRL", "ALT", "META", "SHIFT", "INSERT"} for key in keys):
                        return {"ok": False, "error": "后台键盘步骤仅支持独立按键"}
            key = tab_id or (owner, page_url(url))
            if key in planned:
                return {"ok": False, "error": "标签页重复", "tab_id": tab_id}
            planned[key] = (tab_id, env, owner, url, steps)

        for tab_id, env, owner, url, steps in planned.values():
            if job:
                job.check()
            if tab_id is None:
                if needs_approval(str(self.permissions.get("preset", "full")), "new_tab"):
                    with task_lock(self._approval_lock, job):
                        approved, reason = self.ask_approval(owner, "new_tab", {"url": url},
                                                             **({"stop": job.stop} if job else {}))
                    if not approved:
                        return {"ok": False, "error": f"approval {reason}", "env": env}
                try:
                    with task_lock(self._background_open_lock, job):
                        current_owner, tabs = self._session_pages(session_id, [env])[env]
                        if current_owner != owner:
                            raise PermissionError("本会话的账号目标已变化")
                        matches = [tab for tab in tabs if tab.get("target_id")
                                   and page_url(tab.get("url")) == page_url(url)]
                        if len(matches) > 1:
                            return selection_required(env, matches)
                        if job:
                            job.check()
                        tab_id = (matches[0]["target_id"] if matches
                                  else self.backend.open_background_tab(owner, url))
                except (RuntimeError, ValueError, PermissionError) as exc:
                    return {"ok": False, "error": str(exc), "env": env}
            if tab_id in jobs:
                return {"ok": False, "error": "标签页重复", "tab_id": tab_id}
            jobs[tab_id] = (env, owner, steps)
            tab = next((t for t in catalog[env][1] if t.get("target_id") == tab_id), {})
            titles[tab_id] = tab.get("title") or tab.get("url", url or "")
            if tab.get("_endpoint"):
                endpoints[tab_id] = tab["_endpoint"]

        def run_page(page):
            try:
                with self.execution_lock.tab(page[0], limit, job):
                    return run_active_page(page)
            except InterruptedError:
                return {"ok": False, "env": page[1][0], "results": [], "action_sent": False,
                        "error_code": "TAB_TASK_CANCELLED"}

        def run_active_page(page):
            tab_id, (env, owner, _) = page
            cache_key = session_id, owner, tab_id
            stop = job.page_stop() if job else threading.Event()
            activity_key = (session_id, tab_id)
            with self._page_activity_lock:
                self._track_page_cache(cache_key, True)
                self._page_activity[activity_key] = (env, titles[tab_id], stop)
            try:
                self._publish_page_activity()
                return execute_page(page, stop)
            finally:
                with self._page_activity_lock:
                    self._page_activity.pop(activity_key, None)
                    self._page_waiting.discard(activity_key)
                    self._track_page_cache(cache_key, False)
                self._publish_page_activity()

        def execute_page(page, stop):
            tab_id, (env, owner, steps) = page
            results = []
            activity_key = (session_id, tab_id)
            def set_waiting(waiting):
                with self._page_activity_lock:
                    if waiting:
                        self._page_waiting.add(activity_key)
                    else:
                        self._page_waiting.discard(activity_key)
                self._publish_page_activity()

            def authorize():
                if stop.is_set():
                    raise InterruptedError("已停止该标签页的任务")
                if self._session_environment(session_id, env) != owner:
                    raise PermissionError("本会话的账号目标已变化")

            hint = {"endpoint": endpoints[tab_id]} if tab_id in endpoints else {}
            with self.backend.background_page(session_id, owner, tab_id, authorize, set_waiting, stop=stop, **hint):
                reads = (isinstance(self.backend, BrowserBackend) and
                         not needs_approval(str(self.permissions.get("preset", "full")), "read"))
                plan = page_steps(steps) if reads else (next(iter(step.items())) for step in steps)
                for name, args in plan:
                    dispatched = False
                    try:
                        authorize()
                        with self._page_activity_lock:
                            entry = self._page_activity.pop(activity_key)
                            self._page_activity[activity_key] = entry
                        if name == "wait":
                            duration = float((args or {}).get("ms", 200)) / 1000
                            if not 0 <= duration <= 30:
                                raise ValueError("wait.ms must be between 0 and 30000")
                            deadline = time.monotonic() + duration
                            while True:
                                stop.wait(min(1.0, max(0.0, deadline - time.monotonic())))
                                authorize()
                                if self.backend._owned_background_tab(owner, tab_id) is None:
                                    raise BrowserControlUnavailable("指定标签页已关闭或不属于所选环境")
                                if time.monotonic() >= deadline:
                                    break
                            results.append({"step": "wait", "waited_ms": duration * 1000})
                            continue
                        with self.backend.step_context():
                            self.backend._cdp(owner)
                            dispatched = True
                            if name == "read" and isinstance(args, list):
                                started = time.perf_counter()
                                rows = self.backend.read_windows(owner, args)
                                # Results stay private until both checks still match.
                                authorize()
                                if self.backend._owned_background_tab(owner, tab_id) is None:
                                    raise BrowserControlUnavailable("读取期间标签页已关闭或不属于所选环境")
                                ms = round((time.perf_counter() - started) * 1000 / len(rows), 2)
                                preset = str(self.permissions.get("preset", "full"))
                                audit([{"step": "read", "env": owner, "args": a, "ms": ms,
                                        "session_id": session_id, "preset": preset, "decision": "allow",
                                        "batch_size": len(rows)} for a in args[:len(rows)]])
                                results.extend({"step": "read", **row, "ms": ms} for row in rows)
                                if rows[-1].get("ok") is False:
                                    return {"ok": False, "env": env, "results": results}
                                continue
                            result = self._run_step(owner, {name: args}, session_id)
                        results.append(result)
                        if result.get("ok") is False or result.get("denied") or result.get("error"):
                            return {"ok": False, "env": env, "results": results}
                    except Exception as exc:
                        failure = {"ok": False, "env": env, "results": results,
                                "error": str(exc)[:300],
                                "outcome_unknown": dispatched and name in MUTATING_STEPS}
                        if isinstance(exc, BackgroundTabInUse):
                            failure["error_code"] = "TAB_IN_USE"
                        elif isinstance(exc, InterruptedError):
                            failure["error_code"] = "TAB_TASK_CANCELLED"
                        elif isinstance(exc, BrowserControlUnavailable):
                            failure["error_code"] = exc.error_code
                        elif isinstance(exc, PermissionError):
                            failure["scope_denied"] = True
                        return failure
            return {"ok": True, "env": env, "results": results}

        limit = max(1, min(32, int(self.permissions.get("max_parallel", 4))))
        if len(jobs) == 1:
            # The HTTP handler already owns a thread. Preserve the same tab
            # queue and global concurrency limit without spawning a worker.
            results = {tab_id: run_page((tab_id, plan)) for tab_id, plan in jobs.items()}
        else:
            with ThreadPoolExecutor(max_workers=limit, thread_name_prefix="background-tab") as workers:
                results = dict(zip(jobs, workers.map(run_page, jobs.items())))
        return {"ok": all(result["ok"] for result in results.values()),
                "mode": "parallel", "per_page": results}

    def _enter_foreground(self, session_id, env):
        # Foreground CDP connections and the last public observation are keyed
        # by environment. A different conversation must start with a fresh view.
        owners = self.__dict__.setdefault("_foreground_owners", {})
        if owners.get(env) != session_id:
            self.backend.observations.pop(env, None)
            self.snapshots.pop(env, None)
            self.backend._drop_session(env)
            owners[env] = session_id

    def _run_task(self, payload: dict, *, session_id: str | None = None, job=None) -> dict:
        if self.permissions.get("kill_switch"):
            return {"ok": False, "error": "bridge disabled by kill_switch"}
        steps = payload.get("steps") or []
        targets = payload.get("targets")
        mode = payload.get("mode", "parallel")
        fail_fast = bool(payload.get("failFast", False))
        env = payload.get("env")
        if not steps:
            return {"ok": False, "error": "no steps"}
        if not isinstance(steps, list) or any(not isinstance(step, dict) or len(step) != 1 for step in steps):
            return {"ok": False, "error": "steps must be an array of single-action objects"}
        supported = {'observe', 'act', 'type', 'clear', 'key', 'select', 'check', 'range', 'drag', 'canvas', 'dialog', 'clipboard', 'accessibility',
                     'date_time', 'menu_select', 'scroll_into_view', 'upload_file',
                     'download_wait', 'goto', 'new_tab', 'switch_tab', 'close_tab', 'clicks', 'batch',
                     'scroll', 'read', 'shot', 'wait', 'wait_for', 'env'}
        for step in steps:
            name, args = next(iter(step.items()))
            if name not in supported or (args is not None and not isinstance(args, dict)):
                return {"ok": False, "error": "invalid browser step: " + name}
        if session_id is not None:
            allowed = self.browser_scopes.get(session_id)["env_ids"]
            if targets is not None and not isinstance(targets, list):
                return {"ok": False, "error": "targets must be an array"}
            if targets and env:
                return {"ok": False, "error": "use env or targets, not both"}
            targets = targets or ([env] if env else allowed)
            if targets == ["*"]:
                targets = allowed
            if any(not isinstance(x, str) or not x for x in targets):
                return {"ok": False, "error": "invalid environment id"}
            try:
                self.browser_scopes.require(session_id, targets)
                known = {e["env_id"] for e in self.backend.env_state().get("envs", [])}
                if set(targets) - known:
                    raise PermissionError("选择的环境已不存在，请重新选择浏览器环境。")
            except PermissionError as exc:
                audit({"session_id": session_id, "step": "scope_denied", "envs": targets,
                       "decision": "deny", "error": str(exc)})
                return {"ok": False, "error": str(exc), "scope_denied": True}
            targets = list(dict.fromkeys(targets))
            mode = "sequential"
        elif not targets and not env:
            targets = [self.backend.live_state().get("active", "")]
        if targets == ["*"] or targets == "*":
            targets = [e.get("env_id") for e in self.backend.live_state().get("envs", [])]
        if not targets:
            targets = [env]
        if not isinstance(targets, list) or any(not isinstance(target, str) or not target for target in targets):
            return {'ok': False, 'error': 'targets must contain valid environment ids'}
        targets = list(dict.fromkeys(targets))

        started = time.perf_counter()
        results: dict[str, dict] = {}

        def execute_for(one_env: str, effective_env: str) -> None:
            steps_out = []
            activated = False
            for step in steps:
                dispatched = False
                try:
                    if job:
                        job.check()
                    if session_id is not None:
                        # Starting authorization is atomic with saves. Allow
                        # this in-flight step to finish, but don't hold the
                        # grant lock during browser I/O or approval waits.
                        self.browser_scopes.require(session_id, [one_env])
                        manager = getattr(self, 'env_management', None)
                        if manager and hasattr(manager, 'agent_session') and manager.agent_session(self.browser_scopes, session_id, one_env) != effective_env:
                            raise ValueError('本会话账号目标已变化，请重新选择后再执行')
                        # Read-only steps use an exact target and do not
                        # depend on which environment currently has focus.
                        # Mutations recheck focus; every step checks ownership.
                        if not activated or next(iter(step)) not in {'read', 'observe', 'shot', 'wait', 'wait_for'}:
                            self.ensure_live(effective_env)
                            activated = True
                        dispatched = True
                        if job:
                            job.check()
                        steps_out.append(self.run_step(effective_env, step, session_id))
                    else:
                        self.ensure_live(effective_env)
                        dispatched = True
                        steps_out.append(self.run_step(effective_env, step))
                    outcome = steps_out[-1]
                    if outcome.get('denied') or outcome.get('ok') is False or outcome.get('error'):
                        results[one_env] = {'ok': False, 'results': steps_out,
                                            'error': outcome.get('error') or 'browser step failed'}
                        return
                except Exception as exc:                          # noqa: BLE001
                    failure = {"step": next(iter(step)), "error": str(exc)[:300]}
                    if getattr(exc,'action_sent',None) is False:
                        failure.update(action_sent=False,error_code=getattr(exc,'error_code','BROWSER_CONTROL_UNAVAILABLE'),
                            next_action='restore_browser_connection; do not reopen environments or fall back to shell')
                    elif dispatched and next(iter(step)) in MUTATING_STEPS:
                        failure.update(outcome_unknown=True,
                                       retry_hint='操作可能已经执行；先读取页面确认结果，不要自动重复操作。')
                    steps_out.append(failure)
                    results[one_env] = {"ok": False, "results": steps_out,
                                        "error": str(exc)[:300]}
                    return
            results[one_env] = {"ok": True, "results": steps_out}

        def run_for(one_env: str) -> None:
            tracker = getattr(self, 'agent_activity', None)
            token = None
            try:
                manager = getattr(self, 'env_management', None)
                if manager and session_id is not None and hasattr(manager, 'agent_session'):
                    effective_env = manager.agent_session(self.browser_scopes, session_id, one_env)
                else:
                    effective_env = manager.selected_session(one_env) if manager else one_env
                token = tracker.begin(effective_env) if tracker else None
                if session_id and isinstance(self.backend, BrowserBackend):
                    if job:
                        job.check()
                    self._enter_foreground(session_id, effective_env)
                    with self.backend.foreground_task(job.stop if job else None):
                        execute_for(one_env, effective_env)
                else:
                    execute_for(one_env, effective_env)
            except Exception as exc:
                # A failed account mapping must not silently disappear from a
                # multi-environment task or turn its summary into success.
                results[one_env] = {'ok': False, 'results': [], 'error': str(exc)[:300]}
                if getattr(exc, 'reply', {}).get('account_target_changed'):
                    results[one_env].update(error_code='ACCOUNT_TARGET_CHANGED', next_action={
                        'tool':'environment_accounts','arguments':{'env_id':one_env,'action':'list'},
                        'message':'刷新账号列表并重新选择目标账号，不要回退或重复旧操作。'})
            finally:
                if tracker and token:
                    manager = getattr(self, 'env_management', None)
                    if manager and hasattr(manager, '_invalidate_live'):
                        manager._invalidate_live()
                    outcome = results.get(one_env, {})
                    tracker.finish(token, bool(outcome.get('ok')), outcome.get('error', ''))

        # The browser knows whether it runs one window per environment; the permissions file
        # does not (and has been rewritten more than once).
        window_per_env = False
        if session_id is None:
            try:
                window_per_env = bool(self.backend.live_state().get("window_per_env"))
            except Exception:                                      # noqa: BLE001
                window_per_env = bool(self.permissions.get("window_per_env", False))
        effective_mode = mode
        if len(targets) > 1 and not window_per_env:
            # One window can only keep one environment live; parallel activation would make one
            # of them lose its tab mid-run (measured).
            effective_mode = "sequential"

        if len(targets) == 1:
            run_for(targets[0])
        elif effective_mode == "sequential":
            for one_env in targets:
                run_for(one_env)
                if (job and job.stop.is_set()) or (fail_fast and not results[one_env]["ok"]):
                    break
        else:
            from concurrent.futures import ThreadPoolExecutor
            limit = max(1, min(32, int(self.permissions.get("max_parallel", 4))))
            with ThreadPoolExecutor(max_workers=limit, thread_name_prefix='environment-task') as executor:
                # The limit caps concurrency, never the number of requested environments.
                list(executor.map(run_for, targets))

        ok = all(entry.get("ok") for entry in results.values()) if results else False
        return {"ok": ok, "protocol": PROTOCOL_VERSION, "mode": effective_mode,
                "requested_mode": mode,
                "per_env": results,
                "summary": {"envs": len(results),
                            "ok": sum(1 for e in results.values() if e.get("ok")),
                            "failed": sum(1 for e in results.values() if not e.get("ok")),
                            "ms": round((time.perf_counter() - started) * 1000, 1)}}



def watch_chat_channel(bridge: "Bridge", profile: Path) -> None:
    """Serve `<profile>/chat-request.json` -> `chat-response.json` for the float window."""
    request_path = profile / "chat-request.json"
    response_path = profile / "chat-response.json"
    handled = ""
    # A leftover request from an earlier run already has its answer on disk; without this the new
    # bridge replayed it (measured: 16-23 s of model time and a spurious "busy" for the next message).
    try:
        stale = json.loads(request_path.read_text(encoding="utf-8"))
        answered = json.loads(response_path.read_text(encoding="utf-8"))
        if stale.get("nonce") and stale.get("nonce") == answered.get("nonce"):
            handled = str(stale["nonce"])
            print(f"chat channel: ignoring already answered request {handled}", flush=True)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass
    print(f"chat channel watching {request_path}", flush=True)
    while True:
        try:
            raw = request_path.read_text(encoding="utf-8")
        except (FileNotFoundError, PermissionError):
            time.sleep(0.15)
            continue
        try:
            request = json.loads(raw)
        except json.JSONDecodeError:
            time.sleep(0.15)
            continue
        nonce = str(request.get("nonce", ""))
        if not nonce or nonce == handled:
            time.sleep(0.15)
            continue
        handled = nonce
        ask = str(request.get("ask", ""))
        session_id = str(request.get("session_id", "ui-session"))
        started = time.perf_counter()
        try:
            result = bridge.sessions.chat(session_id, ask)
        except Exception as exc:                                  # noqa: BLE001
            result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        result["nonce"] = nonce
        response_path.write_text(json.dumps(result, ensure_ascii=False),
                                 encoding="utf-8")
        # Consume the request: leaving it behind is what made a restart replay it.
        try:
            request_path.unlink()
        except OSError:
            pass
        print(f"[{time.strftime('%H:%M:%S')}] {session_id}: "
              f"{(time.perf_counter() - started):.1f}s "
              f"{'ok' if result.get('ok') else result.get('error')}", flush=True)



@lru_cache(maxsize=128)
def _session_metadata(log: Path, mtime_ns: int, size: int) -> tuple[str, int]:
    """Stream one version of a compressed log once, with bounded memory."""
    title = ""
    turns = 0
    marker = b'"turn/end"'
    tail = b""
    line_index = 0
    line_start = True
    try:
        import zstandard
        with log.open("rb") as handle:
            stream = zstandard.ZstdDecompressor().stream_reader(handle, read_across_frames=True)
            with BufferedReader(stream) as reader:
                while chunk := reader.readline(65536):
                    # A tool result can be a single multi-megabyte JSON line.
                    # Keep just the suffix needed to count a split turn marker.
                    block = tail + chunk
                    turns += block.count(marker)
                    tail = block[1 - len(marker):]
                    complete = chunk.endswith(b"\n") or len(chunk) < 65536
                    if (not title and line_index < 120 and line_start and complete
                            and b'"session/title"' in chunk):
                        try:
                            value = json.loads(chunk).get("data", {}).get("title")
                            if isinstance(value, str):
                                title = value
                        except (ValueError, AttributeError):
                            pass
                    line_start = complete
                    line_index += int(complete)
    except (ImportError, OSError, ValueError):
        pass
    except Exception as exc:  # Corrupt or partially written zstd frame.
        LOG.debug("Session metadata unavailable: %s", type(exc).__name__)
    return title, turns


# Sessions created by this project's own probes; they are not conversations and must not show up as
# if they were. Matched as prefixes, so `e2e-1793041135` and `p0-session` both drop out.
TEST_SESSION_PREFIXES = ("e2e-", "p0-", "diag-", "diagnostic-", "refresh-check-",
                         "http-check", "cli-check", "official-check",
                         "crashloop-", "reuse-", "child-test", "zrt-test", "soak-",
                         "layer-", "follow-", "accept-", "ui-accept")


def is_test_session(session_id: str) -> bool:
    return any(session_id.startswith(prefix) for prefix in TEST_SESSION_PREFIXES)


def _session_snapshot(bridge: "Bridge", sessions_root: Path) -> list[dict]:
    candidates = []
    for folder in sorted(sessions_root.glob("*/*")):
        if not folder.is_dir() or is_test_session(folder.name):
            continue
        log = folder / "session.v4.jsonl.zstd"
        try:
            stat = log.stat()
        except FileNotFoundError:
            stat = None
        candidates.append((folder, log, stat))

    # Only the 60 newest sessions are published. Older logs need no decoding.
    candidates.sort(key=lambda row: row[2].st_mtime_ns if row[2] else 0, reverse=True)
    live = {entry["session_id"]: entry for entry in bridge.sessions.list_sessions()}
    items = []
    for folder, log, stat in candidates[:60]:
        title, turns = _session_metadata(log, stat.st_mtime_ns, stat.st_size) if stat else ("", 0)
        entry = live.get(folder.name, {})
        items.append({
            "id": folder.name,
            "workspace": folder.parent.name,
            "mtime": stat.st_mtime if stat else 0.0,
            "bytes": stat.st_size if stat else 0,
            "title": entry.get("title") or title,
            "turns": max(int(entry.get("turns", 0)), turns),
            "live": bool(entry),
        })
    return items


def watch_sessions(bridge: "Bridge", home: Path, udd: Path) -> None:
    """Publish complete session snapshots only when the contents change."""
    target = udd / "sessions.json"
    previous = None
    while True:
        try:
            items = _session_snapshot(bridge, home / "sessions")
            if items != previous or not target.is_file():
                atomic_json(target, {"sessions": items})
                previous = items
        except Exception as exc:
            # A transient read failure must not erase the last good snapshot.
            LOG.debug("Session snapshot deferred: %s", type(exc).__name__)
        time.sleep(2.0)


# --------------------------------------------------------------------------- workbench watchdog
def workbench_watchdog(bridge: "Bridge") -> None:
    """Keep the embedded workbench alive and keep the layer pointed at it.

    Native DSH turns need not use the bridge. Keep a live workbench intact
    even when its API stalls and all bridge activity counters are idle.
    """
    import _dsh_web
    import env_cli

    failures = 0
    pause = 15.0
    while True:
        time.sleep(pause)
        try:
            state = _dsh_web.load_state()
            if _dsh_web.owns_state(state):
                # A live process is preserved even if its API stalls. Opening
                # its launch URL here issued a new persistent login every tick.
                failures, pause = 0, 15.0
                continue
            pause = 15.0 if not failures else pause
            failures += 1
            # Give startup, transient load and active agent turns time to finish.
            if failures < 3 or bridge.sessions.turn_started or bridge.execution_busy():
                continue
            gateway = getattr(bridge, "environment_agent", None)
            if gateway and gateway.busy():
                continue
            LOG.warning("workbench health unavailable; recovery attempt %s", failures - 2)
            replacement = _dsh_web.ensure(recovery_only=True)
            if not replacement.get("ok"):
                pause = min(300.0, pause * 2)
                continue
            profile = env_cli.resolve_profile_dir(bridge.udd)
            # Reconnect without reopening a panel the user deliberately hid.
            env_cli.send(profile, {"command": "overlay", "mode": "refresh",
                                   "url": replacement["url"]}, 3)
            failures, pause = 0, 15.0
        except Exception as exc:
            pause = min(300.0, pause * 2)
            LOG.warning("workbench recovery deferred: %s", type(exc).__name__)


def start_workbench_watchdog(bridge: "Bridge") -> None:
    import threading

    thread = threading.Thread(target=workbench_watchdog, args=(bridge,),
                              name="workbench-watchdog", daemon=True)
    thread.start()
    LOG.info("workbench watchdog started")


def make_handler(bridge: Bridge, token: str):
    browser_jobs = BrowserJobs()
    agent_gateway_lock = threading.Lock()
    def addon_gateway():
        with agent_gateway_lock:
            if not hasattr(bridge, 'addon_broker'):
                from environment_addons import AddonBroker
                bridge.addon_broker = AddonBroker(bridge)
            return bridge.addon_broker

    def agent_gateway():
        with agent_gateway_lock:
            if not hasattr(bridge, 'environment_agent'):
                from environment_agent import EnvironmentAgentService
                bridge.environment_agent = EnvironmentAgentService(bridge, token)
            return bridge.environment_agent

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True

        def handle_one_request(self):
            try:
                super().handle_one_request()
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                # Aborted keep-alive clients may leave while we read the next
                # request line. There is no second request or response to retry.
                self.close_connection = True

        def log_message(self, fmt: str, *args) -> None:        # noqa: A003
            return

        def _authorized(self) -> bool:
            header = self.headers.get("Authorization", "")
            if header == f"Bearer {token}":
                return True
            # The seat runs inside the product's own workbench page. Its origin is unique to that page on loopback,
            # and baking a token into the bundle goes stale whenever either side restarts.
            origin = self.headers.get("Origin", "")
            if not (origin.startswith("http://127.0.0.1:") or origin.startswith("http://localhost:")):
                return False
            try:
                import pathlib as _pl

                state = json.loads((DATA_ROOT / ".dsh-web.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return False
            workbench_port = str(state.get("port") or "")
            return bool(workbench_port) and origin.rsplit(":", 1)[-1] == workbench_port

        def _cors(self) -> None:
            """Allow the local workbench page to call the bridge from the browser."""
            origin = self.headers.get("Origin", "")
            allowed = origin.startswith("http://127.0.0.1:") or origin.startswith(
                "http://localhost:")
            if allowed:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Headers",
                                 "Authorization, Content-Type")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Max-Age", "600")

        def _send(self, payload: dict, status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(errors="replace")
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self._cors()
                self.end_headers()
                self.wfile.write(body)
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                # A cancelling plugin can close the original HTTP connection
                # while the worker is returning. Never send a second response.
                self.close_connection = True

        def do_OPTIONS(self) -> None:                          # noqa: N802
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self._cors()
            self.end_headers()

        def do_GET(self) -> None:                              # noqa: N802
            if not self._authorized():
                self._send({"ok": False, "error": "unauthorized"}, 401)
                return
            if self.path == "/v1/health":
                self._send({"ok": True, "protocol": PROTOCOL_VERSION,
                            "pid": os.getpid(), "data_root": str(DATA_ROOT.resolve()),
                            "app_root": str(APP_ROOT.resolve()),
                            "profile_root": str(PROFILE_DIR.resolve()),
                            "runtime_revision": LOADED_RUNTIME_REVISION,
                            "env_management_api": 2,
                            "environment_status_api": 1,
                            "environment_activity_api": 2,
                            "environment_import_api": 2,
                            "environment_agent_api": 2,
                            "environment_agent_busy": getattr(getattr(bridge, 'environment_agent', None), 'busy', lambda: False)(),
                            "environment_import_busy": getattr(getattr(getattr(bridge, 'env_management', None), 'imports', None), 'busy', lambda: False)(),
                            "browser_busy": getattr(bridge, 'execution_busy', lambda: False)(),
                            "chat_busy": bool(getattr(bridge.sessions, 'turn_started', None)),
                            "features": ["observe", "act", "type", "clear", "key", "select", "check", "range", "drag", "canvas", "dialog", "clipboard", "accessibility", "date_time", "menu_select", "scroll_into_view", "upload_file", "download_wait", "new_tab", "switch_tab", "close_tab", "batch", "targets", "chat", "wait_for"],
                            "backend": "cdp", "preset": bridge.permissions.get("preset")})
            elif self.path in ('/v1/lan/manage/openapi', '/v1/lan/manage/catalog'):
                from environment_api import openapi, catalogue
                document = openapi() if self.path.endswith('/openapi') else catalogue()
                if 'servers' in document:
                    document['servers'] = [{'url': 'http://127.0.0.1:' + str(self.server.server_port)}]
                self._send(document)
            elif self.path == "/v1/envs":
                self._send({"ok": True, **bridge.backend.live_state()})
            elif self.path == "/v1/sessions":
                self._send({"ok": True, "sessions": bridge.sessions.list_sessions()})
            else:
                self._send({"ok": False, "error": "not found"}, 404)

        def _lan_state(self) -> dict:
            live = bridge.backend.live_state(max_age=0)
            persisted = {e.get("env_id"): e for e in
                         bridge.backend.env_state().get("envs", [])}
            try:
                account_summaries = bridge.account_vault.summaries(
                    [e.get("env_id", "") for e in live.get("envs", [])])
            except Exception:
                # A locked/corrupt vault must not make browser environments unavailable.
                LOG.exception("local account metadata could not be read")
                account_summaries = {}
            envs = []
            for live_env in live.get("envs", []):
                env_id = live_env.get("env_id", "")
                row = dict(live_env)
                row.update({k: persisted.get(env_id, {}).get(k, row.get(k, ""))
                            for k in ("group", "tags", "notes", "homepage",
                                      "start_url", "locale", "accept_languages",
                                      "fingerprint_seed")})
                row.update(account_summaries.get(env_id, {"has_account": False}))
                envs.append(row)
            return {"ok": True, "active": live.get("active", ""), "envs": envs}

        def do_POST(self) -> None:                             # noqa: N802
            if self.path == '/v1/addon-host':
                # Only the DSH server can call this. Never fall back to a web Origin.
                if ('Origin' in self.headers or not token or
                        self.headers.get('Authorization') != f'Bearer {token}'):
                    self.close_connection = True
                    self._send({'ok': False, 'error': 'unauthorized'}, 401)
                    return
                try:
                    length = int(self.headers.get('Content-Length') or 0)
                    if not 0 < length <= 1024 * 1024 or 'Transfer-Encoding' in self.headers:
                        self.close_connection = True
                        self._send({'ok': False, 'error': '请求长度无效'}, 413)
                        return
                    payload = json.loads(self.rfile.read(length))
                except (ValueError, TypeError, RecursionError):
                    self.close_connection = True
                    self._send({'ok': False, 'error': '格式无效'}, 400)
                    return
                try:
                    reply = addon_gateway().dispatch(payload)
                except Exception:
                    reply = {'ok': False, 'outcome_unknown': True, 'error': '插件服务暂时不可用，请刷新后核实。'}
                self._send(reply)
                return
            if self.path == '/v1/session/manage':
                # This route is for trusted DSH hosts only. The UI Origin
                # fallback must never authorize approval grants/session claims.
                if self.headers.get('Authorization', '') != f'Bearer {token}':
                    self._send({'ok': False, 'error': 'unauthorized'}, 401)
                    return
                from env_management import ManagementError
                try:
                    length = int(self.headers.get('Content-Length') or 0)
                    if not 0 <= length <= 4 * 1024 * 1024:
                        self.close_connection = True
                        self._send({'ok': False, 'error': '请求过大'}, 413)
                        return
                    payload = json.loads(self.rfile.read(length) or b'{}')
                    self._send(agent_gateway().dispatch(payload))
                except ManagementError as exc:
                    self._send(agent_gateway().failure(exc, payload.get('tool') if isinstance(payload,dict) else None,
                        payload.get('arguments') if isinstance(payload,dict) else None), exc.status)
                except (ValueError, TypeError):
                    self._send({'ok': False, 'error_code': 'VALIDATION_ERROR',
                        'error': '管理请求格式无效，未执行后续操作',
                        'next_action': {'tool': 'environment_catalog', 'arguments': {},
                                        'message': '先核对工具参数和导入格式，再提交修正后的请求。'}}, 400)
                except Exception:
                    # Arguments can contain credentials; do not log raw exceptions.
                    self._send({'ok': False, 'outcome_unknown': True,
                                'error': '管理请求结果待核实，请先查询请求状态再决定下一步'}, 500)
                return
            if self.path.startswith('/v1/lan/manage/'):
                if not self._authorized():
                    self._send({'ok': False, 'error': 'unauthorized'}, 401)
                    return
                from env_management import ManagementError
                try:
                    length = int(self.headers.get('Content-Length') or 0)
                    if not 0 <= length <= 4 * 1024 * 1024:
                        self._send({'ok': False, 'error': '请求过大'}, 413)
                        self.close_connection = True
                        return
                    payload = json.loads(self.rfile.read(length) or b'{}')
                    if not isinstance(payload, dict):
                        raise ManagementError('请求必须是对象')
                    self._send(bridge.env_management.dispatch(self.path.rsplit('/', 1)[-1], payload))
                except ManagementError as exc:
                    self._send(exc.reply, exc.status)
                except (ValueError, TypeError):
                    self._send({'ok': False, 'error': '配置数据格式无效，未执行后续操作'}, 400)
                except Exception:
                    LOG.exception('environment management request failed')
                    self._send({'ok': False, 'error': '本地管理服务暂时不可用，请保留输入后重试'}, 500)
                return
            if self.path in ("/v1/lan/envs", "/v1/lan/envs/save", "/v1/lan/envs/delete",
                             "/v1/lan/envs/account", "/v1/lan/proxy/test",
                             "/v1/lan/activate", "/v1/lan/hide", "/v1/lan/layer",
                             "/v1/lan/expand", "/v1/lan/rail"):
                if not self._authorized():
                    self._send({"ok": False, "error": "unauthorized"}, 401)
                    return
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}") if length else {}
                if self.path == "/v1/lan/envs/save":
                    import env_cli
                    from local_account_vault import valid_env_id
                    env_id = payload.get("env_id")
                    if not valid_env_id(env_id):
                        self._send({"ok": False, "error": "环境编号仅能使用字母、数字、- 和 _，长度 1–64"}, 400)
                        return
                    allowed = ("display_name", "group", "tags", "notes", "proxy",
                               "expected_exit_ip", "locale", "accept_languages",
                               "fingerprint_seed", "start_url", "homepage", "ip_mode")
                    command = {"command": "create", "env_id": env_id}
                    for key in allowed:
                        value = payload.get(key)
                        if value is not None:
                            if not isinstance(value, str) or len(value) > 2048:
                                self._send({"ok": False, "error": f"字段格式不正确：{key}"}, 400)
                                return
                            command[key] = value.strip()
                    try:
                        if "proxy" in command:
                            command["proxy"] = validate_proxy_config(command["proxy"])
                    except ValueError as exc:
                        self._send({"ok": False, "error": str(exc)}, 400)
                        return
                    state = bridge.backend.env_state()
                    exists = any(e.get("env_id") == env_id for e in state.get("envs", []))
                    if payload.get("create_only") and exists:
                        self._send({"ok": False, "error": "环境编号已存在，请重新生成编号"}, 409)
                        return
                    if not exists and not command.get("display_name"):
                        self._send({"ok": False, "error": "请填写环境名称"}, 400)
                        return
                    profile = env_cli.resolve_profile_dir(bridge.udd)
                    reply = env_cli.send(profile, command, 20)
                    if not reply.get("ok"):
                        self._send({"ok": False, "error": reply.get("error", "保存环境失败")}, 400)
                        return
                    bridge.backend._live_cache = None
                    LOG.info("lan: saved local environment %s", env_id)
                    self._send(self._lan_state())
                    return
                if self.path == "/v1/lan/envs/delete":
                    import env_cli
                    from local_account_vault import valid_env_id
                    env_id = payload.get("env_id")
                    if not valid_env_id(env_id):
                        self._send({"ok": False, "error": "无效的环境编号"}, 400)
                        return
                    profile = env_cli.resolve_profile_dir(bridge.udd)
                    reply = env_cli.send(profile, {"command": "delete", "env_id": env_id}, 20)
                    if not reply.get("ok"):
                        self._send({"ok": False, "error": reply.get("error", "删除环境失败")}, 400)
                        return
                    bridge.backend._live_cache = None
                    LOG.info("lan: removed environment definition %s; partition data kept", env_id)
                    self._send({**self._lan_state(), "storage_preserved": True})
                    return
                if self.path == "/v1/lan/envs/account":
                    from local_account_vault import valid_env_id
                    env_id = payload.get("env_id")
                    known = {e.get("env_id") for e in bridge.backend.env_state().get("envs", [])}
                    if not valid_env_id(env_id) or env_id not in known:
                        self._send({"ok": False, "error": "环境不存在"}, 404)
                        return
                    if payload.get("action") == "clear":
                        bridge.account_vault.delete(env_id)
                        self._send({"ok": True, "account": {"has_account": False}})
                        return
                    account = payload.get("account")
                    if not isinstance(account, dict):
                        self._send({"ok": False, "error": "账号信息格式错误"}, 400)
                        return
                    try:
                        summary = bridge.account_vault.save(env_id, account)
                    except Exception as exc:
                        LOG.exception("local account vault write failed")
                        self._send({"ok": False, "error": f"本机加密保存失败：{str(exc)[:160]}"}, 500)
                        return
                    self._send({"ok": True, "account": summary})
                    return
                if self.path == "/v1/lan/proxy/test":
                    import urllib.request
                    proxy = str(payload.get("proxy") or "").strip()
                    if proxy in ("", "direct", "system"):
                        self._send({"ok": False, "error": "请先填写代理地址"}, 400)
                        return
                    try:
                        proxy = validate_proxy_config(proxy)
                    except ValueError as exc:
                        self._send({"ok": False, "error": str(exc)}, 400)
                        return
                    if proxy.startswith(("socks4://", "socks5://")):
                        self._send({"ok": False, "error": "当前 Python 代理检测只支持 HTTP/HTTPS 代理；SOCKS 配置仍可由浏览器使用"}, 400)
                        return
                    try:
                        opener = urllib.request.build_opener(urllib.request.ProxyHandler({
                            "http": proxy, "https": proxy}))
                        with opener.open("https://api.ipify.org?format=json", timeout=8) as response:
                            data = json.loads(response.read(512).decode("utf-8"))
                        self._send({"ok": True, "exit_ip": str(data.get("ip") or ""),
                                    "note": "连接测试成功"})
                    except Exception as exc:
                        self._send({"ok": False, "error": f"代理连接失败：{str(exc)[:180]}"}, 400)
                    return
                if self.path == "/v1/lan/layer":
                    # Served from the file the browser writes on every collapse/expand: no command-channel round trip.
                    import pathlib as _pl
                    state_file = _pl.Path(bridge.udd) / "Default" / "lan-layer-state.json"
                    if not state_file.exists():
                        state_file = _pl.Path(bridge.udd) / "lan-layer-state.json"
                    if state_file.exists():
                        try:
                            payload = json.loads(state_file.read_text(encoding="utf-8"))
                            self._send({"ok": True, "visible": bool(payload.get("visible", True)),
                                        "collapsed": bool(payload.get("collapsed", False)),
                                        "source": "file"})
                            return
                        except (OSError, ValueError):
                            pass
                    import env_cli
                    profile = env_cli.resolve_profile_dir(bridge.udd)
                    reply = env_cli.send(profile, {"command": "overlay", "query": True}, 25)
                    geometry = str(reply.get("geometry") or "")
                    self._send({"ok": True,
                                "visible": bool(reply.get("visible")),
                                "collapsed": "collapsed=1" in geometry,
                                "geometry": geometry})
                    return
                if self.path in ("/v1/lan/expand", "/v1/lan/rail"):
                    import env_cli
                    profile = env_cli.resolve_profile_dir(bridge.udd)
                    mode = "expand" if self.path.endswith("expand") else "rail"
                    reply = env_cli.send(profile, {"command": "overlay", "on": True, "mode": mode}, 30)
                    LOG.info("lan: layer mode %s -> %s", mode, str(reply.get("geometry"))[:60])
                    self._send({"ok": bool(reply.get("ok")), "mode": mode,
                                "geometry": reply.get("geometry")})
                    return
                if self.path == "/v1/lan/hide":
                    import env_cli
                    profile = env_cli.resolve_profile_dir(bridge.udd)
                    env_cli.send(profile, {"command": "overlay", "on": False, "mode": "hide"}, 6)
                    LOG.info("lan: hiding the assistant layer on request")
                    self._send({"ok": True, "hidden": True})
                    return
                if self.path == "/v1/lan/activate":
                    env_id = str(payload.get("env_id") or "")
                    if not env_id:
                        self._send({"ok": False, "error": "env_id required"}, 400)
                        return
                    known = {entry.get("env_id")
                             for entry in bridge.backend.live_state().get("envs", [])}
                    if env_id not in known:
                        self._send({"ok": False, "error": f"unknown env {env_id}",
                                    "envs": sorted(known)}, 404)
                        return
                    # ensure_live is the same path the agent's steps use: it drives the browser's own
                    # activate command, so the seat and the panel cannot drift apart.
                    bridge.ensure_live(env_id)
                    LOG.info("lan: activate %s", env_id)
                self._send(self._lan_state())
                return
            if not self._authorized():
                self._send({"ok": False, "error": "unauthorized"}, 401)
                return
            length = int(self.headers.get("Content-Length") or 0)
            try:
                payload = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError as exc:
                self._send({"ok": False, "error": f"bad json: {exc}"}, 400)
                return
            try:
                if self.path == "/v1/lan/conversation-layout":
                    path = DATA_ROOT / "conversation-layout.json"
                    if payload == {}:
                        try:
                            layout = json.loads(path.read_text(encoding="utf-8"))
                        except (FileNotFoundError, ValueError):
                            layout = None
                    else:
                        if (not isinstance(payload, dict) or
                                payload.get("mode") not in ("left", "right") or
                                type(payload.get("width")) is not int or
                                not 240 <= payload["width"] <= 720):
                            self._send({"ok": False, "error": "invalid conversation layout"}, 400)
                            return
                        layout = {"mode": payload["mode"], "width": payload["width"]}
                        atomic_json(path, layout)
                    self._send({"ok": True, "layout": layout})
                elif self.path == "/v1/lan/session-scope":
                    session_id = bridge.browser_scopes.session_key(payload.get("session_id"))
                    # Selecting a grant needs metadata, not a native command
                    # round trip (which can contend with live browser tasks).
                    live = bridge.backend.env_state()
                    internal = bridge.env_management.internal_session_ids()
                    allowed_envs = {e["env_id"] for e in live.get("envs", [])} - internal
                    if "env_ids" in payload:
                        scope = bridge.browser_scopes.set(session_id, payload["env_ids"],
                            allowed_envs)
                    else:
                        scope = bridge.browser_scopes.get(session_id)
                    envs = [{"env_id": e["env_id"], "display_name": e.get("display_name", e["env_id"])}
                            for e in live.get("envs", []) if e["env_id"] in allowed_envs]
                    self._send({"ok": True, **scope, "envs": envs})
                elif self.path == "/v1/session/page-activity":
                    tab_id = payload.get("stop_tab_id")
                    if tab_id is not None and (not isinstance(tab_id, str) or not tab_id):
                        self._send({"ok": False, "error": "invalid stop_tab_id"}, 400)
                        return
                    rows = bridge.page_activity(payload.get("session_id"), tab_id)
                    self._send({"ok": True, "pages": rows})
                elif self.path == "/v1/session/envs":
                    session_id = payload.get("session_id")
                    scope = bridge.browser_scopes.get(session_id)
                    envs = [{"env_id": e["env_id"], "display_name": e.get("display_name", e["env_id"])}
                            for e in bridge.backend.env_state().get("envs", [])
                            if e["env_id"] in scope["env_ids"]]
                    if payload.get("include_tabs"):
                        catalog = bridge._session_pages(session_id, [e["env_id"] for e in envs])
                        for env in envs:
                            env["tabs"] = [{"tab_id": tab["target_id"], "title": tab.get("title", ""),
                                            "url": tab.get("url", ""), "selected": tab.get("selected")}
                                           for tab in catalog[env["env_id"]][1] if tab.get("target_id")]
                    self._send({"ok": True, **scope, "envs": envs})
                elif self.path in ("/v1/session/task", "/v1/session/task/cancel"):
                    cancel = self.path.endswith('/cancel')
                    if not isinstance(payload, dict):
                        self._send({"ok": False, "error": "invalid task"}, 400)
                        return
                    session_id = bridge.browser_scopes.session_key(payload.get("session_id"))
                    if cancel or "call_id" in payload or "attempt_id" in payload:
                        if ("Origin" in self.headers or not token or
                                self.headers.get("Authorization") != f"Bearer {token}"):
                            self._send({"ok": False, "error": "unauthorized"}, 401)
                            return
                        self._send(browser_jobs.dispatch(session_id, payload, bridge.run_task, cancel=cancel))
                    else:
                        self._send(bridge.run_task(payload.get("task") or {}, session_id=session_id))
                elif self.path == "/v1/task":
                    self._send(bridge.run_task(payload))
                elif self.path == "/v1/ping":
                    self._send({"ok": True, "pong": True,
                                "browser": bridge.backend.debug_port(),
                                "active": bridge.backend.live_state().get("active"),
                                "ts": time.time()})
                elif self.path == "/v1/chat":
                    self._send(bridge.sessions.chat(
                        payload.get("session_id") or "ui-session",
                        payload.get("ask") or "",
                        float(payload.get("timeout", 180))))
                else:
                    self._send({"ok": False, "error": "not found"}, 404)
            except Exception as exc:                            # noqa: BLE001
                self._send({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 500)

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8799)
    args = parser.parse_args()
    port, token = load_token(args.port)
    bridge = Bridge()
    bridge._publish_page_activity()
    def refresh_page_activity():
        while True:
            time.sleep(2)
            with bridge._page_activity_lock:
                active = bool(bridge._page_activity)
            if active:
                bridge._publish_page_activity()
    threading.Thread(target=refresh_page_activity, daemon=True).start()
    profile_dir = PROFILE_DIR
    threading.Thread(target=watch_chat_channel, args=(bridge, profile_dir),
                     daemon=True).start()
    threading.Thread(target=watch_sessions,
                     args=(bridge, DATA_ROOT / ".dsh-sdk", profile_dir),
                     daemon=True).start()
    # Never reuse another installation's socket on Windows.
    class PrivateHTTPServer(ThreadingHTTPServer):
        allow_reuse_address = False
        def server_bind(self):
            import socket
            if os.name == "nt":
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()
    server = PrivateHTTPServer(("127.0.0.1", port), make_handler(bridge, token))
    port = server.server_port
    publish_endpoint(port, token)
    print(f"lan-bridge listening on http://127.0.0.1:{port} "
          f"(token in {TOKEN_FILE.name})", flush=True)
    start_workbench_watchdog(bridge)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
