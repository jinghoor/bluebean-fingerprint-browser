"""Windows native TikTok menu regression. Run directly with BLUEBEAN_TEST_CHROME.

Uses a new private desktop/profile. Browser-wide Fetch supplies local fixtures
for every navigation, including new tabs. External host resolution is disabled.
Use --baseline with the old DLL to reproduce the cancelled menu.
Use --grid for a full pass over 84 adjacent posters and video previews.
Use --win32 to send native right-button messages instead of CDP input.
Use --download to exercise the native save action and its failure paths.
"""
from __future__ import annotations

import base64
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

if __name__ != "__main__":
    import unittest
    raise unittest.SkipTest("invoke the native test directly on Windows")

from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(os.environ.get("BLUEBEAN_TEST_SOURCE", ROOT)).resolve()
CHROME = Path(os.environ["BLUEBEAN_TEST_CHROME"]).resolve(strict=True)
TOKEN = uuid.uuid4().hex[:12]
OUT = Path(os.environ.get("BLUEBEAN_TEST_OUT", ROOT / ".work")) / ("menu-" + TOKEN)
PROFILE = OUT / "Profile"
(PROFILE / "Default").mkdir(parents=True)
os.environ.update(BLUEBEAN_HOME=str(SOURCE), BLUEBEAN_DATA=str(OUT), BLUEBEAN_PROFILE_ROOT=str(OUT),
                  BLUEBEAN_PROFILE=str(PROFILE), DSH_HOME=str(OUT / "DSH"), LAN_PRODUCT_HOME=str(OUT))
sys.path[:0] = [str(SOURCE), str(ROOT)]
import env_cli
from _browser_launch import compatible_browser_argv
from _env_driver import Cdp, post_click

ENV = "menu-test"
HOST = "https://www.tiktok.com"
BASELINE = "--baseline" in sys.argv
DOWNLOAD = "--download" in sys.argv
if DOWNLOAD:
    from tiktok_download_fixture import DownloadFixture

    download = DownloadFixture(OUT, HOST)
    # Use the real download manager, with a destination isolated from the
    # user's Downloads folder. Do not override permission checks through CDP.
    prefs = {"download": {"default_directory": str(download.folder.resolve()),
                          "prompt_for_download": False, "directory_upgrade": True}}
    (PROFILE / "Default/Preferences").write_text(json.dumps(prefs), encoding="utf-8")
REPORT = {"passed": False, "baseline": BASELINE, "win32": "--win32" in sys.argv, "checks": []}
(PROFILE / "Default/envs.json").write_text(json.dumps({
    "active": ENV, "envs": [{"env_id": ENV, "proxy": "direct", "start_url": "about:blank"}]
}), encoding="utf-8")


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
kernel.GetExitCodeProcess.argtypes = [w.HANDLE, c.POINTER(w.DWORD)]
CALLBACK = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
user.EnumDesktopWindows.argtypes = [w.HANDLE, CALLBACK, w.LPARAM]
user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
user.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
user.IsWindowVisible.argtypes = [w.HWND]
user.GetWindowRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user.SetProcessDPIAware()
si, pi = SI(), PI()
desktop_name = "BlueBeanMenu_" + TOKEN
si.cb = c.sizeof(si)
si.lpDesktop = "WinSta0\\" + desktop_name
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def wait(predicate, timeout=12):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            result = predicate()
            if result:
                return result
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(.05)
    raise TimeoutError("test condition not reached")


def check(condition, name):
    assert condition, name
    REPORT["checks"].append(name)
    print("OK", name, flush=True)


def command(name, **kwargs):
    reply = env_cli.send(PROFILE / "Default", {"command": name, **kwargs}, 8)
    assert reply.get("ok") or (name == "list" and reply.get("envs")), reply
    return reply


def targets():
    with opener.open(f"http://127.0.0.1:{port}/json/list", timeout=2) as response:
        return {row["id"]: row for row in json.load(response) if row["type"] == "page"}


def serve(ws):
    html = Path(__file__).with_name("tiktok_menu_fixture.html").read_bytes()
    body = base64.b64encode(html).decode("ascii")
    for n, raw in enumerate(ws, 2):
        msg = json.loads(raw)
        if msg.get("method") == "Fetch.requestPaused":
            if DOWNLOAD and download.intercept(ws, n, msg["params"]):
                continue
            ws.send(json.dumps({"id": n, "method": "Fetch.fulfillRequest", "params": {
                "requestId": msg["params"]["requestId"], "responseCode": 200,
                "responseHeaders": [{"name": "Content-Type", "value": "text/html; charset=utf-8"}],
                "body": body if msg["params"]["resourceType"] == "Document" else ""}}))


def windows():
    found = {}

    @CALLBACK
    def collect(hwnd, unused):
        owner, name, rect = w.DWORD(), c.create_unicode_buffer(100), w.RECT()
        user.GetWindowThreadProcessId(hwnd, c.byref(owner))
        if owner.value == pi.dwProcessId and user.IsWindowVisible(hwnd):
            user.GetClassNameW(hwnd, name, len(name))
            user.GetWindowRect(hwnd, c.byref(rect))
            width, height = rect.right - rect.left, rect.bottom - rect.top
            if name.value.startswith("Chrome_WidgetWin") and width > 120 and height > 50:
                found[hwnd] = (width, height)
        return True

    assert user.EnumDesktopWindows(desktop, collect, 0)
    return found


def windows_right_click(page, x, y):
    """Use the actual client-area mouse messages on the private desktop."""
    active = windows()
    main = max(active, key=lambda hwnd: active[hwnd][0] * active[hwnd][1])

    def post(code, state, cx, cy):
        owner = w.DWORD()
        user.GetWindowThreadProcessId(main, c.byref(owner))
        assert owner.value == pi.dwProcessId and main in windows()
        assert 0 < cx < active[main][0] and 0 < cy < active[main][1]
        assert user.PostMessageW(main, code, state, (round(cy) << 16) | round(cx))
        time.sleep(.05)

    # Measure the toolbar offset using a mouse move inside the page. Keep
    # input and the physical cursor on the user's desktop untouched.
    page.evaluate("""if (!window.trackMove) {
      window.trackMove = e => window.lastMove = [e.clientX, e.clientY];
      addEventListener('mousemove', window.trackMove, true);
    }
    window.lastMove = null;""")
    post(0x0200, 0, 347, 318)
    px, py = wait(lambda: page.evaluate("window.lastMove"), 3)
    cx, cy = x + 347 - px, y + 318 - py
    post(0x0200, 0, cx, cy)
    post(0x0204, 2, cx, cy)
    post(0x0205, 0, cx, cy)


def gesture(page, node, button="right"):
    x, y = page.evaluate("""(async () => {
      const el = document.getElementById(%s);
      el.scrollIntoView({block:'center', behavior:'instant'});
      // Give the compositor time to use the same scroll offset as the DOM.
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      const r = el.getBoundingClientRect(), x = r.x+r.width/2, y = r.y+r.height/2;
      if (document.elementFromPoint(x,y) !== el) throw Error('fixture covered');
      return [x,y];
    })()""" % json.dumps(node), await_promise=True)
    position = page.evaluate("[scrollX,scrollY]")
    if button == "right" and "--win32" in sys.argv:
        windows_right_click(page, x, y)
        return position
    for phase, mask in [("mouseMoved", 0), ("mousePressed", {"left": 1, "right": 2, "middle": 4}[button]),
                        ("mouseReleased", 0)]:
        reply = page.send("Input.dispatchMouseEvent", dict(type=phase, x=x, y=y, buttons=mask,
                          button="none" if phase == "mouseMoved" else button, clickCount=int(phase != "mouseMoved")))
        assert "result" in reply, reply
    return position


def context(page, node, link=None, *, ordinary=False, case=None):
    print("Gesture", node, link, flush=True)
    before = windows()
    main = max(before, key=lambda hwnd: before[hwnd][0] * before[hwnd][1])
    pages = set(targets())
    page.evaluate("window.events=[]")
    position = gesture(page, node)
    should_show = ordinary or (link is not None and not BASELINE)
    if should_show:
        wait(lambda: windows().keys() - before.keys(), 3)
    else:
        wait(lambda: page.evaluate("events.length"), 3)
    time.sleep(.25)
    extra = windows().keys() - before.keys()
    assert len(extra) == int(should_show), (extra, before, windows())
    assert page.evaluate("events") == ([] if should_show and not ordinary else [True])
    assert set(targets()) == pages
    if should_show:
        if link:
            post_click(next(iter(extra)), 72, 24)
        else:
            for code in (0x100, 0x101):
                assert user.PostMessageW(main, code, 0x1B, 0)
        wait(lambda: not (windows().keys() - before.keys()), 3)
    if link and should_show:
        # EnvManager::AdoptTabs may replace the provisional WebContents.
        # Wait for the one surviving, environment-owned tab. A provisional
        # DevTools target can disappear before it commits the post URL.
        observed = set()

        def adopted_tab():
            live = targets()
            added = live.keys() - pages
            observed.update(added)
            if len(added) != 1 or not pages.issubset(live):
                return None
            child = next(iter(added))
            if live[child]["url"] != link:
                return None
            env = next(row for row in command("list")["envs"] if row["env_id"] == ENV)
            tabs = {tab["target_id"]: tab for tab in env["tabs"]}
            if child not in tabs or tabs[child]["partition_default"]:
                return None
            return child, env, tabs

        try:
            child, env, tabs = wait(adopted_tab, 5)
        except TimeoutError as exc:
            actual = [t["url"] for key, t in targets().items() if key not in pages]
            raise AssertionError(f"{node}: expected {link}, surviving tabs {actual}") from exc
        if len(observed) > 1:
            print("Provisional target replaced", node, flush=True)
        assert tabs[parent]["selected"] and not tabs[child]["selected"]
        assert tabs[parent]["partition"] == tabs[child]["partition"] == env["partition"]
        assert not tabs[child]["partition_default"] and tabs[child]["url"] == link
        with Cdp(targets()[child]["webSocketDebuggerUrl"]) as new:
            wait(lambda: new.evaluate("window.ready === true"))
            assert new.evaluate("navigator.userAgent") == page.evaluate("navigator.userAgent")
        assert browser.send("Target.closeTarget", {"targetId": child})["result"]["success"]
        wait(lambda: set(targets()) == pages)
    action = "link" if link and should_show else "dismiss" if should_show else "preserved"
    check(page.evaluate("[location.href,scrollX,scrollY]") == [current, *position] and set(targets()) == pages,
          f"{case or node} {action}")


def exercise_search_grid(page):
    """Optionally open every card of a long, scrolling search result grid."""
    href = HOST + "/@grid/video/"
    count = 84
    size = page.evaluate("""(() => {
      const card = document.querySelector('[data-e2e=search_top-item]');
      const batch = document.createDocumentFragment();
      for (let i=0; i<%d; ++i) {
        const row=card.cloneNode(true), media=row.querySelector('img');
        row.querySelector('a').href = '/@grid/video/' + (7200000000000000000n + BigInt(i));
        const id='grid-' + i;
        media.id=id;
        if (i %% 2) media.outerHTML='<video muted id="' + id + '"></video>';
        batch.append(row);
      }
      document.body.append(batch);
      return document.querySelectorAll('[id^=grid-]').length;
    })()""" % count)
    check(size == count, "generated long scrolling grid")
    for index in range(count):
        context(page, f"grid-{index}", href + str(7200000000000000000 + index))


def run(page):
    global current
    current = HOST + "/search?fixture"
    wait(lambda: page.evaluate("window.ready && location.href === " + json.dumps(current)))
    check(page.evaluate("document.title") == "Local video grid", "offline fixture")
    if DOWNLOAD:
        def dismiss(main):
            for code in (0x100, 0x101):
                assert user.PostMessageW(main, code, 0x1B, 0)

        download.exercise(page, gesture, post_click, wait, windows, targets, check, dismiss)
        return
    if "--grid" in sys.argv:
        exercise_search_grid(page)
    for node, path in [("search", "/@one/video/7100000000000000001?from=grid#post"),
                       ("hover", "/@two/video/7100000000000000002/"),
                       ("profile", "/@one/photo/7100000000000000003"),
                       ("plainPlayer", "/@unknown/video/701"),
                       ("bareFeed", "/share/video/7100000000000000008/"),
                       ("share", "/share/video/7100000000000000009/"),
                       ("overlay", "/@two/video/7100000000000000004"),
                       ("feed", "/share/video/7100000000000000005/"),
                       ("hero", "/share/video/7100000000000000006/")]:
        context(page, node, HOST + path)
    context(page, "search", "")
    for node in ("ordinary", "action", "input", "edit", "ambiguous", "conflict", "empty", "standalone", "frame",
                 "textLink", "slider", "like", "author", "badId", "tooLarge", "reusing"):
        context(page, node)
    page.evaluate("document.getElementById('xgwrapper-2-7100000000000000002').id='xgwrapper-2-7100000000000000001'")
    context(page, "reusing", HOST + "/@one/video/7100000000000000001")
    page.evaluate("""(() => {
      const cover = document.getElementById('modal'), under = document.getElementById('underCover');
      cover.hidden=false;
      Object.assign(cover.style, {display:'block', top:under.getBoundingClientRect().top + scrollY + 'px',
                                 left:under.getBoundingClientRect().left+'px', zIndex:'5'});
    })()""")
    context(page, "modal")
    page.evaluate("document.getElementById('modal').remove()")
    context(page, "underCover", HOST + "/@one/video/7100000000000000001")
    for button in ("left", "middle"):
        gesture(page, "search", button)
    check(page.evaluate("clicks") == [0, 1], "left and middle passed to the page")
    context(page, "normal", ordinary=True)
    rejected = {
        "unrelated host": "https://tiktok.com.invalid/@one/video/7100000000000000001",
        "non-default link port": "https://www.tiktok.com:444/@one/video/7100000000000000001",
        "extra path": HOST + "/@one/video/7100000000000000001/other",
        "invalid ID": HOST + "/@one/video/710000000000000000x",
        "userinfo": "https://name@www.tiktok.com/@one/video/7100000000000000001",
        "script URL": "javascript:void(0)",
        "insecure link": "http://www.tiktok.com/@one/video/7100000000000000001",
    }
    for case, url in rejected.items():
        page.evaluate("document.querySelector('a').href = " + json.dumps(url))
        context(page, "search", case=case)
    page.evaluate("""document.querySelector('a').outerHTML =
        '<a href="/@new/video/7100000000000000007"><video id="dynamic"></video></a>'""")
    context(page, "dynamic", HOST + "/@new/video/7100000000000000007")
    allowed = ("https://m.tiktok.com", "https://tiktok.com")
    for origin in ("https://www.tiktok.com.invalid", "https://www.tiktok.com:444", *allowed):
        current = origin + "/@one"
        assert not page.send("Page.navigate", {"url": current})["result"].get("errorText")
        wait(lambda: page.evaluate("window.ready && location.href === " + json.dumps(current)))
        page.evaluate("document.querySelector('a').href = " + json.dumps(HOST + "/@one/video/7100000000000000001"))
        expected = HOST + "/@one/video/7100000000000000001" if origin in allowed else None
        context(page, "search", expected, case=origin)


argv = compatible_browser_argv([
    str(CHROME), f"--user-data-dir={PROFILE}", "--remote-debugging-port=0", "--no-first-run",
    "--disable-background-networking", "--disable-component-update", "--no-default-browser-check",
    "--disable-features=CalculateNativeWinOcclusion", "--force-device-scale-factor=1",
    "--window-size=1200,850", "--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND",
    *(["--lang=zh-CN"] if DOWNLOAD else []), "about:blank"])
block = c.create_unicode_buffer("\0".join(f"{k}={v}" for k, v in sorted(os.environ.items())) + "\0\0")
desktop = user.CreateDesktopW(desktop_name, None, None, 0, 0x1FF, None)
assert desktop, c.WinError(c.get_last_error())
endpoint = None
try:
    assert kernel.CreateProcessW(str(CHROME), c.create_unicode_buffer(subprocess.list2cmdline(argv)), None, None,
        False, 0x400 | 0x200, block, str(CHROME.parent), c.byref(si), c.byref(pi)), c.WinError(c.get_last_error())
    kernel.CloseHandle(pi.hThread)
    port, suffix = wait(lambda: (PROFILE / "DevToolsActivePort").read_text().splitlines())
    endpoint = f"ws://127.0.0.1:{port}{suffix}"
    wait(targets)
    with connect(endpoint, close_timeout=2) as fetch, Cdp(endpoint) as browser:
        fetch.send(json.dumps({"id": 1, "method": "Fetch.enable"}))
        assert "result" in json.loads(fetch.recv(timeout=5))
        worker = threading.Thread(target=serve, args=(fetch,), daemon=True)
        worker.start()
        parent = command("newtab", env_id=ENV, url=HOST + "/search?fixture")["target_id"]
        with Cdp(wait(lambda: targets().get(parent))["webSocketDebuggerUrl"]) as tab:
            run(tab)
    worker.join(3)
    assert not worker.is_alive()
    REPORT["passed"] = True
finally:
    if pi.hProcess:
        try:
            if endpoint:
                with Cdp(endpoint) as br:
                    br.send("Browser.close", timeout=3)
        except Exception:
            pass
        if kernel.WaitForSingleObject(pi.hProcess, 15000) != 0:
            REPORT["forced_shutdown"] = True
            kernel.TerminateProcess(pi.hProcess, 1)
            kernel.WaitForSingleObject(pi.hProcess, 5000)
        code = w.DWORD()
        assert kernel.GetExitCodeProcess(pi.hProcess, c.byref(code))
        REPORT["exit_code"] = hex(code.value)
        kernel.CloseHandle(pi.hProcess)
    user.CloseDesktop(desktop)
    REPORT["browser_crash_dumps"] = len(list(OUT.rglob("*.dmp")))
    clean = REPORT.get("exit_code") == "0x0" and not REPORT["browser_crash_dumps"] and not REPORT.get("forced_shutdown")
    REPORT["passed"] &= clean
    (OUT / "report.json").write_text(json.dumps(REPORT, indent=2), encoding="utf-8")
    print(OUT / "report.json", flush=True)
    assert clean, "unclean shutdown"
