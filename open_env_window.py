"""Open the built browser with the environment panel on screen.

Start the built chrome.exe with the user's profile and show the environment
panel. New profiles remain empty until the user explicitly creates an environment.

Idempotent: if a browser with this profile is already running it is reused, so a
second invocation just re-opens the panel.

    python open_env_window.py
    python open_env_window.py --profile E:\\chromium-envs\\env-ui
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import subprocess
import urllib.parse
import urllib.request

from _nowindow import no_window
from _nowindow import console_python, detached_no_window, hidden_startup_info
from _runtime_state import atomic_json, process_identity, startup_lock
import sys
import pathlib
import secrets
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import bluebean_paths  # noqa: E402
from bluebean_paths import CHROME_EXE, PROFILE_DIR, DATA_ROOT  # noqa: E402
from _env_driver import (                                     # noqa: E402
    Cdp, EnvBrowser, focus_window, free_port, window_rect, windows_of_process)

DEFAULT_CHROME = str(CHROME_EXE)
DEFAULT_PROFILE = str(PROFILE_DIR)


def repair_dsh_auth_cookies(browser: EnvBrowser, profile: Path) -> int:
    """Remove old DSH cookies while preserving the running workbench's cookie.

    Every ephemeral ``dsh web`` port uses a distinct cookie name. After many
    restarts, sending all of those cookies can exceed the local server header
    limit and the UI reports ``authentication required`` or HTTP 431. Only
    loopback cookies with the DSH auth prefix are removed. Website cookies and
    account data remain untouched.
    """
    removed = 0
    try:
        import _dsh_web

        url = _dsh_web.load_state().get("url", "")
        endpoint = urllib.parse.urlsplit(url)
        if endpoint.scheme != "http" or endpoint.hostname != "127.0.0.1" or not endpoint.port:
            return 0
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                            urllib.request.HTTPCookieProcessor(jar))
        with opener.open(url, timeout=1.5):
            current = {cookie.name for cookie in jar
                       if cookie.domain == "127.0.0.1" and cookie.name.startswith("dsh-auth-")}
        if not current:
            return 0
        targets = browser.targets()
        for target in targets:
            websocket_url = target.get("webSocketDebuggerUrl")
            if not websocket_url:
                continue
            with Cdp(websocket_url) as connection:
                cookies = connection.send("Network.getAllCookies").get(
                    "result", {}).get("cookies", [])
                stale = [cookie for cookie in cookies
                         if cookie.get("domain") == "127.0.0.1" and
                         str(cookie.get("name", "")).startswith("dsh-auth-") and
                         cookie["name"] not in current]
                for cookie in stale:
                    connection.send("Network.deleteCookies", {
                        "name": cookie["name"],
                        "domain": "127.0.0.1",
                        "path": cookie.get("path", "/"),
                    })
                removed += len(stale)
            if removed:
                break
    except Exception as exc:  # noqa: BLE001
        print(f"  DSH auth-cookie cleanup skipped: {type(exc).__name__}: {exc}")
        return removed

    if removed:
        try:
            import _dsh_web
            import env_cli
            state = _dsh_web.load_state()
            url = state.get("url") if state.get("ok", True) else ""
            if url:
                reply = env_cli.send(
                    env_cli.resolve_profile_dir(profile),
                    {"command": "overlay", "on": True, "url": url}, 35)
                if not reply.get("ok"):
                    print(f"  DSH auth-cookie refresh failed: {reply.get('error')}")
        except Exception as exc:  # noqa: BLE001
            print(f"  DSH auth-cookie refresh skipped: {type(exc).__name__}: {exc}")
    if removed:
        print(f"  removed {removed} stale DSH loopback auth cookie(s)")
    return removed

def ensure_proxies_bound(profile: pathlib.Path) -> None:
    """Make sure every environment still points at its own relay before a window is shown."""
    import json as _json

    def unbound() -> list[str]:
        # The manager persists its definitions as Default/envs.json (measured: kStateFileName == "envs.json").
        state_file = profile / "Default" / "envs.json"
        for candidate in (state_file, profile / "envs.json"):
            if not candidate.exists():
                continue
            try:
                data = _json.loads(candidate.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            return [str(env.get("env_id")) for env in (data.get("envs") or [])
                    if str(env.get("proxy") or "").strip().lower() not in {"direct", "system"}
                    and not str(env.get("proxy") or "").startswith("socks5://127.0.0.1:")]
        return []

    bad = unbound()
    if not bad:
        return
    print(f"  environments without a relay proxy: {bad}; restoring relays")
    result = subprocess.run([sys.executable, str(pathlib.Path(__file__).parent / "bind_env_proxies.py"),
                    "--profile", str(profile), "--accounts", ",".join(bad),
                    "--restore-only", "--no-restart"],
                   capture_output=True, text=True, timeout=90,
                   creationflags=no_window(), cwd=str(pathlib.Path(__file__).parent))
    print(f"  relay restore rc={result.returncode}; still unbound: {unbound()}")


def running_browser_for(profile: Path) -> int | None:
    """PID of a chrome process started with this user-data-dir, if any."""
    try:
        saved = json.loads((DATA_ROOT / ".env-ui-port.json").read_text(encoding="utf-8"))
        identity = process_identity(int(saved.get("pid") or 0))
        if not identity.get("alive"):
            return None
        if saved.get("process_started"):
            valid = (saved.get("profile_root") == str(profile.resolve()) and
                     saved["process_started"] == identity.get("started") and
                     Path(identity.get("image", "")).resolve() == Path(DEFAULT_CHROME).resolve())
            return int(saved["pid"]) if valid else None
    except (OSError, ValueError, TypeError):
        return None
    # A legacy record gets one migration lookup; normal starts use native APIs.
    script = (
        "Get-CimInstance Win32_Process -Filter \"name='chrome.exe'\" | "
        "Where-Object { $line = $_.CommandLine; $line -like '*--user-data-dir="
        + str(profile).replace("'", "''")
        + "*' -and $line -notlike '*--type=*' } "
        "| Select-Object -First 1 -ExpandProperty ProcessId"
    )
    out = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                         creationflags=no_window(),
                         capture_output=True, text=True, encoding="utf-8",
                         errors="replace")
    text = (out.stdout or "").strip()
    return int(text) if text.isdigit() else None


def recorded_cdp_port(pid: int) -> int | None:
    """Reuse the port recorded by this launch instead of waiting for port selection."""
    try:
        record = json.loads((DATA_ROOT / ".env-ui-port.json")
                            .read_text(encoding="utf-8"))
        if int(record.get("pid", -1)) == pid:
            port = int(record.get("port", 0))
            return port if 1 <= port <= 65535 else None
    except (OSError, ValueError, TypeError):
        pass
    return None



AUTOMATION_PORT_FILE = DATA_ROOT / ".lan-automation-port"
AUTOMATION_TOKEN_FILE = DATA_ROOT / ".lan-automation-token"


def automation_switches() -> list[str]:
    """Switches that turn on the in-browser automation socket (design doc §32/§40).

    Idempotent: the token is minted once and reused, so a restart keeps the same credential and
    the bridge does not have to be reconfigured.
    """
    token = ""
    if AUTOMATION_TOKEN_FILE.exists():
        token = AUTOMATION_TOKEN_FILE.read_text(encoding="utf-8").strip()
    if not token:
        token = secrets.token_hex(16)
        AUTOMATION_TOKEN_FILE.write_text(token, encoding="utf-8")
    # Each profile owns its transport; a development browser or another
    # installation must not claim the installed product's fixed port.
    port = free_port()
    AUTOMATION_PORT_FILE.write_text(str(port), encoding="utf-8")
    return [f"--lan-automation-port={port}",
            f"--lan-automation-token={token}"]

def report_browser_failure(browser) -> None:
    error = getattr(browser, "startup_error", "") or "Browser failed to start."
    print(f"{error} Log: {browser.log_file}", flush=True)
    atomic_json(DATA_ROOT / ".startup-browser.json", {
        "ok": False, "error": error,
        "exit_code": getattr(browser, "startup_exit_code", None),
        "log": str(browser.log_file), "recorded_at": time.time()})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", default=DEFAULT_CHROME)
    ap.add_argument("--profile", default=DEFAULT_PROFILE)
    ap.add_argument("--windows", default="1400,900")
    ap.add_argument("--no-automation", action="store_true",
                    help="do not open the in-browser automation socket")
    ap.add_argument("--skip-envs", action="store_true",
                    help=argparse.SUPPRESS)  # Legacy compatibility; startup never seeds environments.
    ap.add_argument("--product-startup", action="store_true")
    args = ap.parse_args()

    profile = Path(args.profile).resolve()
    # A custom development profile must be shared by the browser, bridge, and
    # environment services. The module-level defaults are loaded before CLI
    # parsing, so update the shared path values before importing those helpers.
    # This prevents a browser opened with --profile from appearing empty in
    # “我的环境” while the bridge reads a different profile.
    os.environ["BLUEBEAN_PROFILE"] = str(profile)
    os.environ["BLUEBEAN_PROFILE_ROOT"] = str(profile.parent)
    bluebean_paths.PROFILE_DIR = profile
    bluebean_paths.PROFILE_ROOT = profile.parent
    profile.mkdir(parents=True, exist_ok=True)
    # Service helpers must resolve the same native profile before Chrome starts.
    # Without this, a fresh user-data-dir can be mistaken for Profile::GetPath(),
    # leaving initial commands and the account vault one directory too high.
    (profile / "Default").mkdir(parents=True, exist_ok=True)
    DATA_ROOT.mkdir(parents=True, exist_ok=True)

    from env_startup_check import ensure_service
    check_service = ensure_service(profile)
    startup_check_switches = [f"--lan-env-check-port={check_service['port']}"]

    if args.product_startup:
        started = time.monotonic()
        log_path = DATA_ROOT / "logs" / "startup-services.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("ab") as log:
            subprocess.Popen(
                [console_python(), "-B", str(HERE / "_startup_services.py"), "--profile", str(profile)],
                cwd=str(HERE), stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                creationflags=detached_no_window(), startupinfo=hidden_startup_info())
        with startup_lock(DATA_ROOT / ".product-browser-startup.lock", timeout=35):
            existing = running_browser_for(profile)
            browser = EnvBrowser(args.chrome, user_data_dir=profile, window=args.windows,
                cdp_port=(recorded_cdp_port(existing) or 9333) if existing else None,
                extra_argv=[] if existing else startup_check_switches + ([] if args.no_automation else automation_switches()) + ["--lan-product-startup"])
            if not existing and not browser.start(timeout=30):
                report_browser_failure(browser)
                return 2
            repair_dsh_auth_cookies(browser, profile)
            seconds = round(time.monotonic() - started, 3)
            atomic_json(DATA_ROOT / ".startup-browser.json", {
                "ok": True, "pid": existing or browser.chrome_pid, "seconds": seconds,
                "reused": bool(existing), "log": str(browser.log_file), "recorded_at": time.time()})
        print(f"Browser ready in {seconds:.3f}s; assistant initializes in background.", flush=True)
        # Opening the shortcut raises only the product window. No fixture/default
        # environments, global proxy scan or assistant readiness blocks the splash.
        for hwnd, title in windows_of_process(existing or browser.chrome_pid):
            rect = window_rect(hwnd)
            if rect[2] > 400 and rect[3] > 300:
                focus_window(hwnd)
                break
        return 0

    # An environment whose relay died shows "You're offline" even though the machine is online,
    # because its partition proxies to 127.0.0.1:<dead port>. Check before launching.
    try:
        import _ensure_relays
        print("proxy preflight:")
        _ensure_relays.ensure_relays(profile=profile)
    except Exception as exc:                                       # noqa: BLE001
        print(f"  proxy preflight skipped: {type(exc).__name__}: {exc}")

    # The assistant float window talks to lan_bridge.py over files in this profile. Nothing else
    # starts that process, so without this check a reboot leaves the assistant waiting forever.
    try:
        import _ensure_bridge
        print("assistant preflight:")
        bridge_state = _ensure_bridge.ensure_bridge()
        if not bridge_state.get("ok"):
            print("  assistant: bridge is down; the assistant will report an error instead of hanging")
    except Exception as exc:                                       # noqa: BLE001
        print(f"  assistant preflight skipped: {type(exc).__name__}: {exc}")

    # Start the private workbench before Chrome so the first product window can
    # attach the real, current UI instead of briefly showing an empty placeholder.
    try:
        import _dsh_web
        dsh_state = _dsh_web.ensure()
        print(f"  workbench: {'ready' if dsh_state.get('ok') else 'unavailable'}")
    except Exception as exc:                                       # noqa: BLE001
        print(f"  workbench preflight skipped: {type(exc).__name__}: {exc}")

    existing = running_browser_for(profile)
    if existing:
        # The existing-browser path only needs the command client. Avoid pick_port(),
        # which waits for a port that the already-running browser necessarily owns.
        browser = EnvBrowser(args.chrome, user_data_dir=profile,
                             window=args.windows, cdp_port=recorded_cdp_port(existing) or 9333)
    else:
        browser = EnvBrowser(args.chrome, user_data_dir=profile,
                             window=args.windows,
                             extra_argv=startup_check_switches + ([] if args.no_automation else automation_switches()) +
                                        ([] if args.no_automation else ["--lan-product-startup"]))
    ensure_proxies_bound(profile)
    if existing:
        print(f"browser already running for this profile: pid {existing}")
        repair_dsh_auth_cookies(browser, profile)
        print("  reusing it; only the panel request below is sent.")
        payload = browser.cli("panel")
        print("  panel:", payload)
        for hwnd, _title in windows_of_process(existing):
            focus_window(hwnd)
        return 0

    print(f"starting {args.chrome}")
    print(f"  profile: {profile}")
    if not browser.start(timeout=60):
        report_browser_failure(browser)
        return 2
    print(f"  pid: {browser.chrome_pid}")
    repair_dsh_auth_cookies(browser, profile)

    # Only explicit user/API actions may create or activate an environment.
    # Never repopulate an empty profile or infer demo data from environment names.
    print("  panel:", browser.cli("panel"))

    # Bring it to the front so the operator sees it without hunting for it.
    for hwnd, title in windows_of_process(browser.chrome_pid):
        rect = window_rect(hwnd)
        if rect[2] > 400 and rect[3] > 300:
            focus_window(hwnd)
            print(f"  focused window: {title!r} rect={rect}")
            break

    state = browser.state()
    print("\nenvironments:")
    for env in state.get("envs", []):
        mark = "*" if env.get("env_id") == state.get("active") else " "
        print(f"  {mark} {env.get('env_id'):<10} proxy={env.get('proxy') or '-':<8} "
              f"partition={env.get('partition')}")
    print(f"\nwindow left running (pid {browser.chrome_pid}). "
          "Click a row in the side panel to switch, or use env_cli.py.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
