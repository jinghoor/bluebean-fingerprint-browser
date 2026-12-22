"""Exercise the native Agent cursor and window lifecycle in the real browser.

Use a disposable private Windows desktop. Set BLUEBEAN_TEST_CHROME to the
compiled browser. BLUEBEAN_TEST_SWITCH_CYCLES=N switches between two saved
cursors during layout changes. BLUEBEAN_TEST_WINDOW_CYCLES=N runs only the
window regression N times. The full test also covers closing a temporary window and continuing
Agent work in the original one. BLUEBEAN_TEST_BRIDGE_SAMPLES=N instead
exercises the DSH plugin, local HTTP server and browser together. Set
BLUEBEAN_TEST_NODE to the bundled Node executable for that test. In the full
test, BLUEBEAN_TEST_PREVIEW_CYCLES repeats scrolls after page-initiated resets.
"""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(os.environ.get("BLUEBEAN_TEST_OUT", ROOT / ".work" / "cursor-native")) / (
    "native-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6])
PROFILE = OUT / "Profile"
(PROFILE / "Default").mkdir(parents=True)
SAMPLES = int(os.environ.get("BLUEBEAN_TEST_BRIDGE_SAMPLES", "0"))
SOURCE = Path(os.environ.get("BLUEBEAN_TEST_SOURCE", ROOT)).resolve()
if SAMPLES or SOURCE != ROOT:
    os.environ.update(BLUEBEAN_HOME=str(SOURCE), BLUEBEAN_DATA=str(OUT),
                      BLUEBEAN_PROFILE_ROOT=str(OUT), BLUEBEAN_PROFILE=str(PROFILE),
                      DSH_HOME=str(OUT / "DSH"))
sys.path[:0] = [str(SOURCE), str(ROOT)]
import env_cli
from browser_backend import BrowserBackend
from _browser_launch import compatible_browser_argv
from _env_driver import Cdp


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = b"""<!doctype html><title>Cursor fixture</title>
<style>body { min-height: 1900px; } form { position: fixed; top: 60px; left: 36px; }</style>
<form><button type="button" id="target" onclick="this.dataset.clicked='yes'">Test click</button>
<input id="field" aria-label="Test input"></form>"""
        if SAMPLES:
            body = (ROOT / "verify/browser_tasks_fixture.html").read_bytes()
            body += b"<script>reset('form')</script>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
threading.Thread(target=server.serve_forever, daemon=True).start()
workbench_url = f"http://127.0.0.1:{server.server_port}/"
(OUT / ".dsh-web.json").write_text(json.dumps({"url": workbench_url}), encoding="utf-8")
(PROFILE / "Default" / "envs.json").write_text(
    json.dumps({"active": "cursor-env", "envs": [{
        "env_id": "cursor-env", "display_name": "Cursor fixture",
        "proxy": "direct", "start_url": workbench_url,
        "homepage": workbench_url,
    }]}), encoding="utf-8")


class SI(c.Structure):
    _fields_ = [
        ("cb", w.DWORD), ("lpReserved", w.LPWSTR), ("lpDesktop", w.LPWSTR),
        ("lpTitle", w.LPWSTR), ("dwX", w.DWORD), ("dwY", w.DWORD),
        ("dwXSize", w.DWORD), ("dwYSize", w.DWORD), ("dwXCountChars", w.DWORD),
        ("dwYCountChars", w.DWORD), ("dwFillAttribute", w.DWORD),
        ("dwFlags", w.DWORD), ("wShowWindow", w.WORD), ("cbReserved2", w.WORD),
        ("lpReserved2", c.c_void_p), ("hStdInput", w.HANDLE),
        ("hStdOutput", w.HANDLE), ("hStdError", w.HANDLE),
    ]


class PI(c.Structure):
    _fields_ = [("hProcess", w.HANDLE), ("hThread", w.HANDLE),
                ("dwProcessId", w.DWORD), ("dwThreadId", w.DWORD)]


user = c.WinDLL("user32", use_last_error=True)
kernel = c.WinDLL("kernel32", use_last_error=True)
user.CreateDesktopW.argtypes = [w.LPCWSTR, w.LPCWSTR, c.c_void_p, w.DWORD, w.DWORD, c.c_void_p]
user.CreateDesktopW.restype = w.HANDLE
user.CloseDesktop.argtypes = [w.HANDLE]
kernel.CreateProcessW.argtypes = [w.LPCWSTR, w.LPWSTR, c.c_void_p, c.c_void_p, w.BOOL,
                                  w.DWORD, c.c_void_p, w.LPCWSTR, c.POINTER(SI), c.POINTER(PI)]
kernel.CloseHandle.argtypes = [w.HANDLE]
kernel.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


chrome = Path(os.environ.get("BLUEBEAN_TEST_CHROME", r"E:\chromium\src\out\Release-pgo\chrome.exe"))
cdp_port = free_port()
automation_port = free_port()
automation_token = "cursor-test-" + uuid.uuid4().hex
desktop_name = "BlueBeanCursorTest_" + uuid.uuid4().hex[:10]
desktop = user.CreateDesktopW(desktop_name, None, None, 0, 0x1FF, None)
assert desktop, c.WinError(c.get_last_error())
argv = [str(chrome), f"--user-data-dir={PROFILE}", f"--remote-debugging-port={cdp_port}",
        f"--lan-automation-port={automation_port}", f"--lan-automation-token={automation_token}",
        "--no-first-run", "--no-default-browser-check", "--window-size=1100,760",
        "--disable-background-networking", "--disable-component-update",
        "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows",
        "--disable-features=CalculateNativeWinOcclusion", "--enable-logging",
        f"--log-file={OUT / 'chrome.log'}", "about:blank"]
argv = compatible_browser_argv(argv)
environment = dict(os.environ, LAN_PRODUCT_HOME=str(OUT), BLUEBEAN_DATA=str(OUT))
block = c.create_unicode_buffer("\0".join(f"{k}={v}" for k, v in sorted(environment.items())) + "\0\0")
si, pi = SI(), PI()
si.cb = c.sizeof(si)
si.lpDesktop = "WinSta0\\" + desktop_name


def wait(predicate, timeout=20):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            last = predicate()
            if last:
                return last
        except (OSError, ValueError, json.JSONDecodeError):
            pass
        time.sleep(0.08)
    raise TimeoutError(last)


def command(payload):
    reply = env_cli.send(PROFILE / "Default", payload, 8)
    assert reply.get("ok"), reply
    return reply


def send_cursor(action, x, y, env_id="cursor-env"):
    payload = json.dumps({"token": automation_token, "env": env_id, "ops": [],
                          "cursor": {"x": x, "y": y, "action": action}}).encode() + b"\n"
    with socket.create_connection(("127.0.0.1", automation_port), timeout=4) as conn:
        conn.sendall(payload)
        data = b""
        while not data.endswith(b"\n"):
            chunk = conn.recv(4096)
            if not chunk:
                break
            data += chunk
    return json.loads(data.decode())


def close_browser():
    # Exercise normal BrowserView destruction, not TerminateProcess. Only
    # address windows of this test process on its private desktop.
    callback_type = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    user.EnumDesktopWindows.argtypes = [w.HANDLE, callback_type, w.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    user.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
    user.IsWindowVisible.argtypes = [w.HWND]
    user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    kernel.GetExitCodeProcess.argtypes = [w.HANDLE, c.POINTER(w.DWORD)]
    windows = []

    @callback_type
    def collect(hwnd, _):
        owner, name = w.DWORD(), c.create_unicode_buffer(120)
        user.GetWindowThreadProcessId(hwnd, c.byref(owner))
        user.GetClassNameW(hwnd, name, len(name))
        if (owner.value == pi.dwProcessId and user.IsWindowVisible(hwnd)
                and name.value == "Chrome_WidgetWin_1"):
            windows.append(hwnd)
        return True

    assert user.EnumDesktopWindows(desktop, collect, 0) and windows, "no browser window"
    before = set(PROFILE.rglob("*.dmp"))
    report["pre_shutdown_dumps"] = len(before)
    for hwnd in windows:
        assert user.PostMessageW(hwnd, 0x0010, 0, 0), c.WinError(c.get_last_error())
    assert kernel.WaitForSingleObject(pi.hProcess, 30000) == 0, "shutdown timed out"
    code = w.DWORD()
    assert kernel.GetExitCodeProcess(pi.hProcess, c.byref(code))
    report["exit_code"] = hex(code.value)
    report["shutdown_dumps"] = len(set(PROFILE.rglob("*.dmp")) - before)
    assert code.value == 0 and report["shutdown_dumps"] == 0, report
    report["checks"].append("clean_browser_shutdown")


def exercise_cursor_switches(primary, cycles):
    """Restore two saved cursor positions as the browser relayouts the active tab."""
    assert 0 < cycles <= 200
    command({"command": "create", "env_id": "switch-env", "proxy": "direct",
             "start_url": workbench_url + "?other"})
    assert send_cursor("move", 250, 180).get("ok")
    command({"command": "activate", "env_id": "switch-env"})
    assert send_cursor("move", 490, 300, "switch-env").get("ok")
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with direct.open(f"http://127.0.0.1:{cdp_port}/json/version", timeout=5) as response:
        endpoint = json.load(response)["webSocketDebuggerUrl"]
    with Cdp(endpoint) as browser:
        def other_target():
            targets = browser.send("Target.getTargets")["result"]["targetInfos"]
            return next((tab["targetId"] for tab in targets
                         if tab["type"] == "page" and tab["url"] == workbench_url + "?other"), None)

        secondary = wait(other_target)
        assert secondary != primary
        window_id = browser.send("Browser.getWindowForTarget", {"targetId": primary})["result"]["windowId"]
        report["switch_cycles"] = 0
        for i in range(cycles):
            # Change bounds and sidebar reservations while the two tabs trade
            # the same ContentsWebView. Neither original tab may be replaced.
            mode = "rail" if i % 2 else "expand"
            command({"command": "overlay", "mode": mode, "on": True})
            size = {"width": 1100 + (i % 3) * 60, "height": 760 + (i % 4) * 25}
            assert "result" in browser.send("Browser.setWindowBounds", {"windowId": window_id, "bounds": size})
            for env_id in ("cursor-env", "switch-env"):
                assert command({"command": "activate", "env_id": env_id})["active"] == env_id
            report["switch_cycles"] += 1
        assert command({"command": "activate", "env_id": "cursor-env"})["active"] == "cursor-env"
        assert browser.send("Browser.getWindowForTarget", {"targetId": primary})["result"]["windowId"] == window_id
        assert other_target() == secondary
    assert send_cursor("move", 210, 140).get("ok")
    assert not list(PROFILE.rglob("*.dmp")), "unexpected Crashpad dump during cursor restore"
    report["checks"].append("restore_cursor_across_environment_layout_changes")


def exercise_window_lifecycle(primary, cycles):
    """Close the last observed strip, then insert tabs from the Agent and UI."""
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with direct.open(f"http://127.0.0.1:{cdp_port}/json/version", timeout=5) as response:
        endpoint = json.load(response)["webSocketDebuggerUrl"]
    with Cdp(endpoint) as browser:
        def call(method, **params):
            reply = browser.send(method, params, timeout=5)
            assert "result" in reply, (method, reply)
            return reply["result"]

        def window(target):
            return call("Browser.getWindowForTarget", targetId=target)["windowId"]

        def close(target):
            assert call("Target.closeTarget", targetId=target)["success"]
            wait(lambda: all(t["targetId"] != target for t in
                             call("Target.getTargets")["targetInfos"]), timeout=5)

        def open_and_close_window():
            child = call("Target.createTarget", url="about:blank", newWindow=True)["targetId"]
            child_window = window(child)
            assert child_window != original
            close(child)
            # The target can disappear before its window and strip are destroyed.
            def destroyed():
                reply = browser.send("Browser.getWindowBounds", {"windowId": child_window})
                return reply.get("error", {}).get("message") == "Browser window not found"

            wait(destroyed, timeout=5)
            report["windows_closed"] += 1

        original = window(primary)
        report["window_cycles"] = report["windows_closed"] = 0
        for i in range(cycles):
            open_and_close_window()
            if i % 2:
                open_and_close_window()
            added = command({"command": "newtab", "env_id": "cursor-env",
                             "url": workbench_url, "background": True})["target_id"]
            assert window(added) == window(primary) == original
            close(added)
            assert window(primary) == original
            report["window_cycles"] += 1
        assert not list(PROFILE.rglob("*.dmp")), "unexpected Crashpad report"
        assert send_cursor("move", 260, 180).get("ok"), "agent stopped responding"
        report["checks"].append("reopen_window_and_agent_tab_after_strip_destruction")


report = {"passed": False, "checks": [], "scope": "private desktop, disposable profile"}
try:
    assert kernel.CreateProcessW(
        str(chrome), c.create_unicode_buffer(subprocess.list2cmdline(argv)), None, None,
        False, 0x400 | 0x200, block, str(chrome.parent), c.byref(si), c.byref(pi)
    ), c.WinError(c.get_last_error())
    kernel.CloseHandle(pi.hThread)
    wait(lambda: (PROFILE / "Default" / "envs.json").exists())
    selected = command({"command": "newtab", "env_id": "cursor-env", "url": workbench_url})["target_id"]
    command({"command": "panel"})
    wait(lambda: "layer=1" in command({"command": "overlay", "query": True}).get("geometry", ""))
    report["checks"].append("native_overlay_mounted")
    switches = int(os.environ.get("BLUEBEAN_TEST_SWITCH_CYCLES", "0"))
    if switches:
        exercise_cursor_switches(selected, switches)
        close_browser()
        report["passed"] = True
        sys.exit(0)
    cycles = int(os.environ.get("BLUEBEAN_TEST_WINDOW_CYCLES", "0"))
    if cycles > 0:
        exercise_window_lifecycle(selected, cycles)
        close_browser()
        report["passed"] = True
        sys.exit(0)
    scenario = os.environ.get("BLUEBEAN_TEST_CLOSE")
    if scenario:
        assert scenario in ("unused", "moving", "idle", "hidden")
        report["scenario"] = scenario
        if scenario in ("moving", "idle"):
            assert send_cursor("move", 120, 120)["cursor_ms"] >= 100
            assert send_cursor("click", 820, 520)["cursor_ms"] >= 170
            if scenario == "idle":
                time.sleep(2)
        if scenario == "hidden":
            command({"command": "overlay", "on": False})
        close_browser()
        report["passed"] = True
        sys.exit(0)
    first_motion = send_cursor("move", 120, 120)
    long_motion = send_cursor("move", 820, 520)
    assert first_motion.get("cursor_ms", 0) >= 100, first_motion
    assert long_motion.get("cursor_ms", 0) >= 170, long_motion
    report["checks"].append("distance_based_accelerated_arc_duration")
    for action, x, y in (("move", 180, 220), ("click", 260, 340), ("type", 330, 410), ("scroll", 420, 500)):
        reply = send_cursor(action, x, y)
        assert reply.get("ok"), reply
        assert reply.get("cursor_ms", 0) >= 80, reply
    report["checks"].append("move_click_type_scroll_accepted_by_native_socket")
    log = (OUT / "chrome.log").read_text(encoding="utf-8", errors="replace")
    for action in ("move", "click", "type", "scroll"):
        assert f"ENVCURSOR: env=cursor-env action={action}" in log, action
    report["checks"].append("native_compositor_traces_all_actions")
    background = command({"command": "newtab", "env_id": "cursor-env",
                          "url": workbench_url + "?background", "background": True})["target_id"]
    backend = BrowserBackend(cdp_port)
    backend.KERNEL_PORT_FILE = OUT / "automation-port"
    backend.KERNEL_TOKEN_FILE = OUT / "automation-token"
    backend.KERNEL_PORT_FILE.write_text(str(automation_port), encoding="utf-8")
    backend.KERNEL_TOKEN_FILE.write_text(automation_token, encoding="utf-8")
    if SAMPLES:
        from verify.browser_plugin_roundtrip import run
        run(backend, selected, background, OUT, SOURCE, SAMPLES, report)
        close_browser()
        report["passed"] = True
        sys.exit(0)

    # Use the real discovery/cache logic with the disposable browser profile.
    import browser_backend
    browser_backend.PROFILE = PROFILE

    cursor_durations = []
    send_native_task = backend.kernel_task

    def record_cursor_reply(*args, **kwargs):
        reply = send_native_task(*args, **kwargs)
        if kwargs.get("cursor"):
            cursor_durations.append(reply.get("cursor_ms", 0))
        return reply

    backend.kernel_task = record_cursor_reply

    def traces():
        log = (OUT / "chrome.log").read_text(encoding="utf-8", errors="replace")
        return [line for line in log.splitlines() if "ENVCURSOR:" in line]

    def click_fixture():
        observed = backend.observe("cursor-env")["elements"]
        button = next(item for item in observed if item["name"] == "Test click")
        assert backend.act("cursor-env", button["id"]).get("action") == "click"
        tab = backend._cdp("cursor-env")
        assert tab.evaluate("document.querySelector('#target').dataset.clicked") == "yes"
        return tab, observed

    before = len(traces())
    with backend.background_page("cursor-test", "cursor-env", background, lambda: None):
        assert backend.require_background_input("cursor-env", background)["selected"] is False
        wait(lambda: backend._cdp("cursor-env").evaluate("!!document.querySelector('#target')"))
        click_fixture()
    assert len(traces()) == before and not cursor_durations, "the hidden sibling drew a cursor"
    report["checks"].append("background_sibling_clicks_without_a_cursor")

    with backend.background_page("cursor-test", "cursor-env", selected, lambda: None):
        assert backend.require_background_input("cursor-env", selected)["selected"] is True
        tab, observed = click_fixture()
        field = next(item for item in observed if item["name"] == "Test input")
        assert backend.type_text("cursor-env", field["id"], "fixture").get("typed") == "fixture"
        assert tab.evaluate("document.querySelector('#field').value") == "fixture"
        tab.evaluate("""(() => {
          window.scrollSamples = [];
          addEventListener('scroll', () => scrollSamples.push(scrollY), {passive:true});
        })()""")
        scrolled = backend.scroll("cursor-env", delta_y=320, x=280, y=340)
        assert scrolled.get("ok"), scrolled.get("render_settled")
        positions = tab.evaluate("scrollSamples")
        assert len(set(positions)) >= 3 and abs(positions[-1] - 320) <= 2, positions
        assert abs(scrolled["render_settled"]["scroll_y"] - positions[-1]) <= 1
        report["visible_scroll_samples"] = len(set(positions))
    assert [line.split(" action=", 1)[1].split()[0] for line in traces()[before:]] == ["click", "type", "scroll"]
    assert len(cursor_durations) == 3 and all(duration >= 80 for duration in cursor_durations), cursor_durations
    report["selected_cursor_durations_ms"] = cursor_durations
    report["checks"].append("selected_pinned_tab_click_type_and_scroll_start_native_animation")
    with backend.background_page("cursor-test", "cursor-env", background, lambda: None):
        tab = backend._cdp("cursor-env")
        tab.evaluate("""(() => {
          const pane = document.createElement('div');
          pane.id = 'pane';
          pane.style.cssText = 'position:fixed;left:30px;top:160px;width:300px;height:160px;overflow:auto';
          pane.innerHTML = '<div style="height:1000px"></div>';
          document.body.append(pane);
          let pending;
          pane.addEventListener('scroll', () => {
            clearTimeout(pending);
            pending = setTimeout(() => {
              const button = document.createElement('button');
              button.textContent = 'Rendered after scroll';
              button.style.cssText = 'position:absolute;top:260px;left:10px';
              button.onclick = () => { button.dataset.clicked = 'yes'; };
              pane.firstElementChild.style.position = 'relative';
              pane.firstElementChild.replaceChildren(button);
            }, 55);
          }, {passive:true});
        })()""")
        result = backend.scroll("cursor-env", delta_y=260, x=100, y=210)
        assert result.get("ok"), result.get("render_settled")
        assert tab.evaluate("[scrollY,document.querySelector('#pane').scrollTop]") == [0, 260]
        control = next(item for item in result["observation"]["elements"]
                       if item["name"] == "Rendered after scroll")
        assert control['in_viewport'], control
        assert backend.act("cursor-env", control["id"]).get("action") == "click"
        assert tab.evaluate("document.querySelector('#pane button').dataset.clicked") == "yes"
    report["checks"].append("nested_background_scroll_observes_and_clicks_the_new_row")
    with backend.background_page("cursor-test", "cursor-env", background, lambda: None):
        tab = backend._cdp("cursor-env")
        tab.evaluate("scrollTo(0, 0)")
        result = backend.scroll("cursor-env", delta_y=640, x=450, y=350)
        assert result.get("ok"), result.get("render_settled")
        assert abs(tab.evaluate("scrollY") - 640) <= 2, result
        assert abs(result["render_settled"]["scroll_y"] - 640) <= 2
    report["checks"].append("background_top_level_scroll_updates_page_position")

    def preview_geometry():
        return command({"command": "overlay", "query": True}).get("geometry", "")

    def preview_frames(geometry):
        return int(geometry.split(" preview_frames=", 1)[1].split()[0])

    activity_file = PROFILE / "Default" / "agent-page-activity.json"
    activity_file.write_text(json.dumps({"pages": {background: "running"},
                                        "recent": [background]}), encoding="utf-8")

    def visible_preview():
        geometry = preview_geometry()
        return geometry if "preview_visible=1" in geometry and "preview_frame=1" in geometry else None

    initial = wait(visible_preview, timeout=8)
    first_frame = preview_frames(initial)
    with backend.background_page("cursor-test", "cursor-env", background, lambda: None):
        tab = backend._cdp("cursor-env")
        # Static content need not produce duplicate frames. Animate a painted
        # marker so this test measures capture while the source is changing.
        tab.evaluate("""(() => {
          const marker = document.createElement('div');
          marker.style.cssText = 'position:fixed;top:280px;left:20px;width:130px;height:50px;background:#465cc9';
          document.body.append(marker);
          marker.animate([{transform:'translateX(0)'},{transform:'translateX(230px)'}],
                         {duration:900, iterations:2});
        })()""")
        started = time.monotonic()

        def refreshed_preview():
            count = preview_frames(preview_geometry())
            return count if count >= first_frame + 3 else None

        frame_count = wait(refreshed_preview, timeout=2)
        elapsed_ms = round((time.monotonic() - started) * 1000)
        report["preview_refresh"] = {"frames": frame_count - first_frame, "elapsed_ms": elapsed_ms}
        assert elapsed_ms < 1150, report["preview_refresh"]
        # A click can reset the offset before the compositor has painted it.
        # Do not insert sleeps or frame waits between the reset and scroll.
        tab.evaluate("document.querySelector('#target').onclick = () => scrollTo(0, 0); void 0")
        count = int(os.environ.get("BLUEBEAN_TEST_PREVIEW_CYCLES", "4"))
        assert count > 0
        report["preview_scroll"] = []
        for index in range(count):
            if index % 2:
                controls = backend.observe("cursor-env")["elements"]
                button = next(item for item in controls if item["name"] == "Test click")
                with backend.step_context():
                    action = backend.act("cursor-env", button["id"])
                assert action.get("action") == "click", action
            else:
                tab.evaluate("scrollTo(0, 0)")
            assert tab.evaluate("scrollY") == 0
            start = time.monotonic()
            with backend.step_context():
                result = backend.scroll("cursor-env", delta_y=640, x=450, y=350)
            settled = result.get("render_settled", {})
            row = {"trigger": "click" if index % 2 else "script",
                   "elapsed_ms": round(1000 * (time.monotonic() - start)),
                   "actual": tab.evaluate("scrollY"), "reported": settled.get("scroll_y")}
            report["preview_scroll"].append(row)
            assert result.get("ok"), result.get("error_code") or settled
            assert abs(row["actual"] - 640) <= 2 and abs(row["reported"] - 640) <= 2, row
        wait(lambda: preview_frames(preview_geometry()) > frame_count, timeout=2)
    activity_file.unlink()
    wait(lambda: "preview_visible=0" in preview_geometry(), timeout=4)
    report["checks"].append("background_preview_refreshes_while_scrolling_and_hides_when_idle")
    exercise_window_lifecycle(selected, 2)
    close_browser()
    report["passed"] = True
finally:
    if not report["passed"] and pi.hProcess:
        report["crash_dumps"] = len(list(PROFILE.rglob("*.dmp")))
        if kernel.WaitForSingleObject(pi.hProcess, 0) == 0:
            kernel.GetExitCodeProcess.argtypes = [w.HANDLE, c.POINTER(w.DWORD)]
            exit_code = w.DWORD()
            if kernel.GetExitCodeProcess(pi.hProcess, c.byref(exit_code)):
                report["exit_code"] = hex(exit_code.value)
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"report": str(OUT / "report.json"), **report}, ensure_ascii=True), flush=True)
    if pi.hProcess:
        if kernel.WaitForSingleObject(pi.hProcess, 0) == 258:
            kernel.TerminateProcess(pi.hProcess, 1)
            kernel.WaitForSingleObject(pi.hProcess, 10000)
        kernel.CloseHandle(pi.hProcess)
    server.shutdown()
    server.server_close()
    user.CloseDesktop(desktop)
