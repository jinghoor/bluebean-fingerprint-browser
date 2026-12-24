"""Run the installed product on a private Windows desktop via CDP and its API.

Never switches the user's input desktop or sends global keyboard/mouse input.
All browser profiles, model settings and credentials are disposable test data.
"""
from __future__ import annotations
import argparse
import base64
from contextlib import nullcontext
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request
import uuid

import websockets.sync.client

parser = argparse.ArgumentParser()
parser.add_argument("--app", type=Path, required=True)
parser.add_argument("--data", type=Path, required=True)
parser.add_argument("--medium", action="store_true")
parser.add_argument("--environment-window", action="store_true",
                    help="Exercise the independent DSH plugin window on an empty private profile")
parser.add_argument("--addons", action="store_true", help="Exercise linked Skill, MCP and browser management on the guest desktop")
parser.add_argument("--theme-sync", action="store_true",
                    help="Follow the signed-out DSH appearance through native changes and restart")
parser.add_argument("--resource-libraries", action="store_true",
                    help="Also test standalone accounts, proxies and reuse prompts in that guest window")
parser.add_argument("--check-startup", action="store_true",
                    help="Check warm assistant rendering and login-store stability")
parser.add_argument("--first-use", action="store_true",
                    help="Hold DSH startup until the offline welcome page and rail are usable")
parser.add_argument("--dismiss", action="store_true",
                    help="Close optional account setup without opening the key editor")
parser.add_argument("--hide-while-loading", action="store_true",
                    help="Hide the slow first-run panel before DSH starts and reopen it from the toolbar")
parser.add_argument("--leave-services", action="store_true",
                    help="Keep only this disposable home's services for an in-place upgrade test")
args = parser.parse_args()
if args.theme_sync:
    args.dismiss = True
if args.addons:
    args.resource_libraries = True
if args.resource_libraries:
    args.environment_window = True
if args.dismiss or args.hide_while_loading or args.environment_window:
    args.first_use = True
if args.first_use:
    args.check_startup = True
app, data = args.app.resolve(), args.data.resolve()
if args.first_use and data.exists() and any(data.iterdir()):
    parser.error("First-use validation requires a new, empty test home")
data.mkdir(parents=True, exist_ok=True)
os.environ.update(BLUEBEAN_DATA=str(data), BLUEBEAN_HOME=str(app),
                  BLUEBEAN_PROFILE=str(data / "BrowserProfile"))
sys.path.insert(0, str(app))
import env_cli
from _runtime_state import process_identity, startup_lock

user = c.WinDLL("user32", use_last_error=True)
kernel = c.WinDLL("kernel32", use_last_error=True)
class STARTUPINFO(c.Structure):
    _fields_ = [("cb",w.DWORD),("lpReserved",w.LPWSTR),("lpDesktop",w.LPWSTR),
        ("lpTitle",w.LPWSTR),("dwX",w.DWORD),("dwY",w.DWORD),
        ("dwXSize",w.DWORD),("dwYSize",w.DWORD),("dwXCountChars",w.DWORD),
        ("dwYCountChars",w.DWORD),("dwFillAttribute",w.DWORD),("dwFlags",w.DWORD),
        ("wShowWindow",w.WORD),("cbReserved2",w.WORD),("lpReserved2",c.c_void_p),
        ("hStdInput",w.HANDLE),("hStdOutput",w.HANDLE),("hStdError",w.HANDLE)]
class PROCESSINFO(c.Structure):
    _fields_ = [("hProcess",w.HANDLE),("hThread",w.HANDLE),
               ("dwProcessId",w.DWORD),("dwThreadId",w.DWORD)]
kernel.CreateProcessW.argtypes = [w.LPCWSTR,w.LPWSTR,c.c_void_p,c.c_void_p,w.BOOL,
    w.DWORD,c.c_void_p,w.LPCWSTR,c.POINTER(STARTUPINFO),c.POINTER(PROCESSINFO)]
kernel.CloseHandle.argtypes = [w.HANDLE]
kernel.GetCurrentProcess.restype = w.HANDLE
kernel.ResumeThread.argtypes = [w.HANDLE]
user.CreateDesktopW.argtypes = [w.LPCWSTR, w.LPCWSTR, c.c_void_p, w.DWORD, w.DWORD, c.c_void_p]
user.CreateDesktopW.restype = w.HANDLE
user.CloseDesktop.argtypes = [w.HANDLE]
user.OpenInputDesktop.argtypes = [w.DWORD, w.BOOL, w.DWORD]
user.OpenInputDesktop.restype = w.HANDLE
user.GetUserObjectInformationW.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.POINTER(w.DWORD)]
user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
user.GetWindowRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
user.IsWindowVisible.argtypes = [w.HWND]
user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
CALLBACK = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
user.EnumDesktopWindows.argtypes = [w.HANDLE, CALLBACK, w.LPARAM]


def input_desktop():
    handle = user.OpenInputDesktop(0, False, 1)
    if not handle:
        if c.get_last_error()==5:
            return None
        raise c.WinError(c.get_last_error())
    try:
        name = c.create_unicode_buffer(256)
        length = w.DWORD()
        assert user.GetUserObjectInformationW(handle, 2, name, c.sizeof(name), c.byref(length))
        return name.value
    finally:
        user.CloseDesktop(handle)


def wait_for(callback, timeout=60):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            last = callback()
            if last:
                return last
        except (OSError, ValueError, KeyError, TimeoutError):
            pass
        time.sleep(0.1)
    raise TimeoutError(str(last)[:250])


def read(name):
    return json.loads((data / name).read_text(encoding="utf-8"))


def rpc(url, method, params=None):
    with websockets.sync.client.connect(url, open_timeout=5, max_size=16 * 1024 * 1024) as ws:
        ws.send(json.dumps({"id": 1, "method": method, "params": params or {}}))
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            reply = json.loads(ws.recv(timeout=10))
            if reply.get("id") == 1:
                if "error" in reply:
                    raise RuntimeError(str(reply["error"]))
                return reply.get("result", {})
    raise TimeoutError(method)


def evaluate(target, expression):
    r = rpc(target["webSocketDebuggerUrl"], "Runtime.evaluate", {
        "expression": expression, "returnByValue": True, "awaitPromise": True})
    if "exceptionDetails" in r:
        raise RuntimeError(str(r["exceptionDetails"]))
    return r.get("result", {}).get("value")


def wait_dialog_button(target, label):
    # Account setup can take several seconds to switch screens on a large
    # profile. Wait for the actual enabled button, never retry a click.
    expression = """[...document.querySelectorAll(
        ':is([role=dialog],dialog[open],[aria-modal=true]) button'
    )].find(e => !e.disabled && e.textContent.trim() === %s &&
        e.getClientRects().length && getComputedStyle(e).visibility === 'visible')""" % json.dumps(label)
    wait_for(lambda: evaluate(target, "!!" + expression), 30)
    return expression


def click_control(target, expression):
    """Dispatch one browser input at the hit-tested center of the control."""
    point = wait_for(lambda: evaluate(target, """(() => {
        const e = (%s);
        if (!e || e.disabled) return;
        const r = e.getBoundingClientRect();
        const x = r.x + r.width / 2, y = r.y + r.height / 2;
        if (!r.width || !r.height || !e.contains(document.elementFromPoint(x,y))) return;
        return {x,y};
    })()""" % expression), 12)
    for kind in ("mousePressed", "mouseReleased"):
        rpc(target["webSocketDebuggerUrl"], "Input.dispatchMouseEvent",
            dict(point, type=kind, button="left", clickCount=1))


def screenshot(target, filename):
    png = rpc(target["webSocketDebuggerUrl"], "Page.captureScreenshot", {"format":"png"})
    (data / filename).write_bytes(base64.b64decode(png["data"]))


def verify_environment_workspace(panel):
    """Production DSH plugin, real managed tabs and a fresh private profile."""
    def geometry():
        return command({"command": "overlay", "query": True})["geometry"]

    def measure(state, name):
        match = re.search(name + r"=(-?\d+),(-?\d+) (\d+)x(\d+)", state)
        assert match, state
        return tuple(map(int, match.groups()))

    def manage(action, **params):
        reply = api("/v1/lan/manage/" + action, params)
        assert reply["ok"], action
        return reply

    def open_window():
        click_control(panel, "document.querySelector('nav button[aria-label=\"我的环境\"]')")
        child = wait_for(lambda: next((t for t in targets() if t.get("url") == "about:blank" and
                                       "我的环境" in t.get("title", "")), None), 10)
        wait_for(lambda: evaluate(child, "!!document.querySelector('.bw-window[data-window=true]')"), 10)
        state = geometry()
        x, _, width, _ = measure(state, "workspace")
        left, _, owner_width, _ = measure(state, "owner")
        assert abs(2*x + width - 2*left - owner_width) <= 2, state
        assert measure(state, "page") == original_page
        assert measure(state, "native_clip") == original_clip
        assert evaluate(panel, "location.href") == original_url
        assert not evaluate(panel, "!!document.querySelector('.lan-manager')")
        return child

    def wait_ui(expression):
        return wait_for(lambda: evaluate(view, expression), 12)

    def click(css):
        expression = "document.querySelector(" + json.dumps(css) + ")"
        wait_ui("!!" + expression)
        evaluate(view, expression + ".scrollIntoView({block:'nearest'})")
        click_control(view, expression)

    def enter(css, text):
        click(css)
        rpc(view["webSocketDebuggerUrl"], "Input.insertText", {"text": text})

    def button(text, selector="button"):
        expression = ("[...document.querySelectorAll(" + json.dumps(selector) + ")].find(e => !e.disabled && "
                      "e.getClientRects().length && e.textContent.trim() === " + json.dumps(text) + ")")
        wait_ui("!!" + expression)
        evaluate(view, "(" + expression + ").scrollIntoView({block:'nearest'})")
        click_control(view, expression)

    def dismiss():
        click('button[aria-label="关闭我的环境"]')
        wait_for(lambda: "workspace=closed" in geometry(), 10)

    def suggested_name():
        code = wait_ui("document.querySelector('form [name=display_name]')?.value")
        assert re.fullmatch(r"[A-Z](?=.*[0-9])[A-Z0-9]{7}", code)
        assert evaluate(view, "document.querySelector('form [data-env-id]').dataset.envId") == code
        return code

    def tabs():
        return {e["env_id"]: [t["target_id"] for t in e["tabs"]]
                for e in command({"command": "list"})["envs"]}

    assert not manage("list")["envs"]
    command({"command": "overlay", "on": True, "mode": "rail"})
    initial = wait_for(lambda: (state if "collapsed=1" in (state := geometry()) else None), 8)
    original_page, original_clip = measure(initial, "page"), measure(initial, "native_clip")
    original_url = evaluate(panel, "location.href")
    view = open_window()
    wait_ui("!!document.querySelector('.bw-empty')")
    report["checks"]["independent_guest_environment_window"] = True
    click('button[aria-label="新建分组"]')
    enter(".bw-dialog input", "项目")
    button("创建分组")
    click('button[aria-label="管理分组 · 项目"]')
    button("新建二级分组")
    enter(".bw-dialog input", "测试")
    button("创建分组")
    wait_ui("!!document.querySelector('[aria-label=\"项目 / 测试\"]')")
    layout = manage("list")["environment_layout"]
    child_group = next(k for k, v in layout["group_parents"].items() if v == "项目")
    click(".bw-head-actions .lm-primary")
    wait_ui("document.querySelector('[name=group]')?.textContent==='项目 / 测试'")
    draft_id = suggested_name()
    enter("input[name=display_name]", "未保存的测试草稿")
    evaluate(view, "window.moveTo(18,42)")
    assert open_window()["id"] == view["id"]
    assert evaluate(view, "document.querySelector('[name=display_name]').value") == "未保存的测试草稿"
    assert not evaluate(view, "!!document.querySelector('select,dialog,input[type=file]')")
    screenshot(view, "workspace-editor.png")
    dismiss()
    view = open_window()
    button("继续编辑")
    wait_ui("document.querySelector('[name=display_name]')?.value==='未保存的测试草稿'")
    assert evaluate(view, "document.querySelector('form [data-env-id]').dataset.envId") == draft_id
    click('button[aria-label="返回上一级"]')
    button("放弃草稿")
    button("放弃")
    wait_ui("!document.querySelector('.bw-dialog,.bw-saved-draft')")
    report["checks"]["workspace_groups_recenter_and_encrypted_draft"] = True
    dismiss()

    # These are the only disposable definitions this test owns.
    ids = ["workspace-test-one", "workspace-test-two"]
    for n, name in enumerate(ids):
        manage("save", env_id=name, display_name="临时工作区 " + str(n+1),
               group=child_group, proxy="direct", create_only=True)
        assert command({"command": "activate", "env_id": name})["ok"]
    original = tabs()
    assert set(original) == set(ids) and all(original.values())
    view = open_window()
    wait_ui("document.querySelectorAll('.bw-power').length === 2")
    click('button[aria-label="项目"]')
    wait_ui("document.querySelectorAll('.bw-line[data-env]').length===2")
    screenshot(view, "workspace-list.png")
    click('[data-env="workspace-test-one"] .bw-power')
    wait_ui("!!document.querySelector('.bw-confirm-text')")
    screenshot(view, "workspace-confirm.png")
    button("取消")
    wait_ui("!document.querySelector('.bw-dialog')")
    assert tabs() == original
    click('[data-env="workspace-test-one"] .bw-power')
    button("确认关闭")
    wait_ui("document.querySelectorAll('.bw-power').length===1 && !!document.querySelector('main[aria-busy=false]')")
    assert tabs() == {ids[0]: [], ids[1]: original[ids[1]]}
    click('[data-env="workspace-test-one"] .bw-open')
    wait_for(lambda: "workspace=closed" in geometry(), 12)
    assert tabs()[ids[0]] and set(tabs()[ids[0]]).isdisjoint(original[ids[0]])
    view = open_window()
    wait_ui("document.querySelectorAll('.bw-power').length === 2")
    click('input[aria-label="选择本页"]')
    button("关闭所选运行环境 (2)")
    button("确认关闭")
    wait_ui("!document.querySelector('.bw-power,.bw-dialog') && !!document.querySelector('main[aria-busy=false]')")
    status = command({"command": "runtime"})
    assert not status["active"] and not status["running_envs"]
    assert tabs() == {name: [] for name in ids}
    dismiss()
    report["checks"]["workspace_close_cancel_reopen_and_batch_release"] = True
    # Return the isolated home to the empty list expected by the startup tests.
    for env in manage("list")["envs"]:
        assert env["env_id"] in ids
        manage("remove", env_id=env["env_id"], revision=env["revision"])
    assert not manage("list")["envs"]

    view = open_window()
    wait_ui("!!document.querySelector('.bw-empty')")
    click(".bw-head-actions .lm-primary")
    codes = []
    for copy in (False, True):
        if copy:
            click('button[aria-label="更多环境操作"]')
            button("复制配置")
        codes.append(suggested_name())
        assert len(manage("list")["envs"]) == len(codes) - 1
        button("保存环境", "form button")
        wait_ui("!document.querySelector('form[data-editor-section]') && !!document.querySelector('main[aria-busy=false]')")
    rows = manage("list")["envs"]
    assert len({r["fingerprint_seed"] for r in rows}) == len(set(codes)) == 2
    assert {(r["env_id"], r["display_name"]) for r in rows} == {(code, code) for code in codes}
    report["checks"]["random_environment_names_for_create_and_copy"] = True
    click('button[aria-label="返回上一级"]')
    click('button[aria-label="批量新建 / 导入"]')
    wait_ui("document.querySelector('.lm-import-page input[name=prefix]')?.value===''")
    assert evaluate(view, "document.querySelector('.lm-import-page input[name=start]').disabled")
    button("预览并检查")
    wait_ui("document.querySelectorAll('.lm-import-row strong').length===5")
    names = evaluate(view, "Array.from(document.querySelectorAll('.lm-import-row strong'), e=>e.textContent)")
    assert len(set(names + codes)) == 7 and all(re.fullmatch(r"[A-Z](?=.*[0-9])[A-Z0-9]{7}", s) for s in names)
    assert len(manage("list")["envs"]) == 2
    button("确认导入")
    wait_ui("document.querySelectorAll('.lm-import-row[data-status=success]').length===5")
    rows = manage("list")["envs"]
    assert {(r["env_id"], r["display_name"]) for r in rows} == {(code, code) for code in codes + names}
    report["checks"]["batch_names_match_preview"] = True
    dismiss()
    for env in rows:
        manage("remove", env_id=env["env_id"], revision=env["revision"])
    assert not manage("list")["envs"]
    if not args.resource_libraries:
        return

    def library(kind):
        click("#lm-tab-" + kind)
        wait_ui("!!document.querySelector('.bl-table')")

    def ready():
        wait_ui("!!document.querySelector('main[aria-busy=false]') && !document.querySelector('.bw-dialog,.bw-pop')")

    def choose_existing(section, label, review=False):
        button(section, "form button")
        button("从" + label + "库选择", "form button")
        button("选择", ".bw-dialog article button")
        if review:
            wait_ui("document.querySelector('.bl-review')?.innerText.includes('样例一')")
            if label == "账号":
                screenshot(view, "workspace-reuse.png")
                button("取消", ".bw-dialog:has(.bl-review) button")
                wait_ui("!document.querySelector('.bl-review')")
                assert len(manage("list")["envs"]) == 1
                button("选择", ".bw-dialog article button")
            button("继续添加", ".bw-dialog:has(.bl-review) button")
        ready()

    view = open_window()
    library("accounts")
    button("添加账号", ".lm-header-actions button")
    click('.bl-edit button[name="account.platform_id"]')
    button("邮箱及其他 · Google", ".bw-pop button")
    enter('.bl-edit [name="account.login"]', "shop@example.test")
    button("保存账号", ".bw-dialog button")
    ready()
    library("proxy")
    button("添加代理", ".lm-header-actions button")
    enter('[name="proxy.name"]', "临时线路")
    enter('[name="proxy.host"]', "127.0.0.1")
    enter('[name="proxy.port"]', "19820")
    button("保存代理", ".bw-dialog button")
    ready()
    catalog = manage("resources")
    assert not manage("list")["envs"] and all(
        len(catalog[k]) == 1 and not catalog[k][0]["bindings"] for k in ("accounts", "proxies"))
    report["checks"]["guest_creates_standalone_account_and_proxy"] = True

    for index, label in enumerate(("样例一", "样例二")):
        click("#lm-tab-envs")
        click(".bw-head-actions .lm-primary")
        enter("input[name=display_name]", label)
        choose_existing("平台账号", "账号", index > 0)
        choose_existing("网络代理", "代理", index > 0)
        button("保存环境", "form button")
        wait_ui("!document.querySelector('form[data-editor-section]')")
        ready()
    rows = manage("list")["envs"]
    assert {e["display_name"] for e in rows} == {"样例一", "样例二"}
    assert len(rows) == 2 and all(e["account_count"] == 1 and e["proxy"] == "http://127.0.0.1:19820" for e in rows)
    assert len({e["user_agent"] for e in command({"command": "list"})["envs"]}) == 2
    bound = manage("resources")
    for kind in ("accounts", "proxies"):
        assert len(bound[kind]) == 1
        assert {b["env_id"] for b in bound[kind][0]["bindings"]} == {e["env_id"] for e in rows}
    report["checks"]["reuse_cancel_confirm_and_distinct_environment_agents"] = True
    library("accounts")
    button("管理绑定", ".bl-row button")
    wait_ui("document.querySelectorAll('.bl-bind-dialog .bl-option').length === 2")
    button("解绑", ".bl-bind-dialog .bl-option button")
    button("确认解绑", ".bw-dialog:has(.bw-confirm-text) button")
    wait_ui("!document.querySelector('.bw-confirm-text') && !!document.querySelector('main[aria-busy=false]')")
    assert len(manage("resources")["accounts"][0]["bindings"]) == 1
    assert not evaluate(view, "!!document.querySelector('select,dialog,input[type=file]')")
    report["checks"]["unlink_one_binding_without_deleting_shared_account"] = True
    for event in ("keyDown", "keyUp"):
        rpc(view["webSocketDebuggerUrl"], "Input.dispatchKeyEvent",
            {"type": event, "key": "Escape", "code": "Escape"})
    ready()
    if args.addons:
        from types import SimpleNamespace
        import addon_desktop_fixture
        addon_desktop_fixture.verify(SimpleNamespace(
            view=view, panel=panel, data=data, api=api, wait_ui=wait_ui, click=click, button=button, enter=enter,
            wait_for=wait_for,
            targets=targets, checks=report['checks'], screenshot=screenshot, evaluate=evaluate, rpc=rpc))
    dismiss()
    for env in rows:
        manage("remove", env_id=env["env_id"], revision=env["revision"])
    assert not manage("list")["envs"]


def verify_welcome(started):
    url = (app / "assets/welcome.html").as_uri()
    page = wait_for(lambda: next((t for t in targets() if t.get("url") == url), None), 14)
    wait_for(lambda: evaluate(page, """document.readyState === 'complete' &&
        !!document.querySelector('h1') && document.images[0]?.naturalWidth > 0"""), 6)
    report["welcome_seconds"] = round(time.monotonic() - started, 3)
    report["checks"]["welcome_before_dsh"] = not (data / ".dsh-web.json").exists()
    wait_for(lambda: not any(w["class"] == "TkTopLevel" and w["visible"] for w in windows(0)), 4)
    report["checks"]["splash_closed_before_dsh"] = True
    geometry = command({"command":"overlay","query":True})["geometry"]
    report["welcome_geometry"] = geometry
    report["checks"]["pending_on_empty_profile"] = all(part in geometry for part in
        ("loading=1", "layer=1", "reserved=280", "native_clip=0,0 1x1", "card=0,0 280x"))
    screenshot(page, "welcome.png")
    click_control(page, "document.querySelector('summary')")
    wait_for(lambda: evaluate(page, "!!document.querySelector('details[open]')"), 5)
    report["checks"]["offline_guide_interactive"] = True
    click_control(page, "document.querySelector('summary')")
    report["checks"]["no_external_welcome_resources"] = evaluate(page, """
        performance.getEntriesByType('resource').every(e=>e.name.startsWith('file:'))""")
    assert all(report["checks"].values()), "Welcome page did not render before DSH"


def hide_pending_panel(pid):
    from _env_driver import post_click
    window = wait_for(lambda: next((x for x in windows(pid) if x["visible"]
        and x["class"] == "Chrome_WidgetWin_1" and x["rect"][2]-x["rect"][0] > 500), None), 8)
    geometry = wait_for(lambda: (g if "slow_load=1" in
        (g := command({"command":"overlay","query":True})["geometry"]) else None), 22)
    assert "loading=1" in geometry and "load_failed=0" in geometry
    assert not (data / ".dsh-web.json").exists()
    host = re.search(r"host=(-?\d+),(-?\d+) (\d+)x(\d+)", geometry)
    assert host and int(host[3]) == 280
    user.GetDpiForWindow.argtypes = [w.HWND]
    scale = user.GetDpiForWindow(window["hwnd"]) / 96
    # Exercise the native slow-start button while there is no URL to retry.
    post_click(window["hwnd"], round((int(host[1])+72)*scale), round((int(host[2])+116)*scale))
    wait_for(lambda: command({"command":"overlay","query":True})["visible"] is False, 5)
    report["checks"]["slow_pending_panel_hidden_by_user"] = True


def close_product(pid):
    # The displayed page can be discarded by Chromium under memory pressure.
    # Use the browser endpoint so a renderer swap cannot lose Browser.close.
    port = read(".env-ui-port.json")["port"]
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            f"http://127.0.0.1:{port}/json/version", timeout=3) as response:
        endpoint = json.load(response)["webSocketDebuggerUrl"]
    start = time.monotonic()
    try:
        rpc(endpoint, "Browser.close")
    except (OSError, websockets.exceptions.ConnectionClosed):
        pass
    wait_for(lambda: not process_identity(pid).get("alive"), 15)
    return round(time.monotonic() - start, 3)


def command(payload):
    return env_cli.send(env_cli.resolve_profile_dir(data / "BrowserProfile"), payload, 8)


def api(path, payload=None):
    bridge = read(".lan-bridge.json")
    request = urllib.request.Request(f"http://127.0.0.1:{bridge['port']}"+path,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={"Authorization":"Bearer "+bridge["token"],"Content-Type":"application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=15) as response:
        return json.load(response)


def launch_product():
    info = STARTUPINFO()
    info.cb = c.sizeof(info)
    info.lpDesktop = "WinSta0\\" + desktop_name
    process = PROCESSINFO()
    block = c.create_unicode_buffer("\0".join(k+"="+v for k,v in sorted(env.items()))+"\0\0")
    if args.medium:
        from windows_security import process_integrity
    if args.medium and process_integrity(os.getpid()) != 0x2000:
        api32 = c.WinDLL("advapi32", use_last_error=True)
        class SIDATTR(c.Structure):
            _fields_ = [("sid",c.c_void_p),("attributes",w.DWORD)]
        api32.OpenProcessToken.argtypes = [w.HANDLE,w.DWORD,c.POINTER(w.HANDLE)]
        api32.ConvertStringSidToSidW.argtypes = [w.LPCWSTR,c.POINTER(c.c_void_p)]
        api32.CreateRestrictedToken.argtypes = [w.HANDLE,w.DWORD,w.DWORD,c.POINTER(SIDATTR),w.DWORD,c.c_void_p,w.DWORD,c.c_void_p,c.POINTER(w.HANDLE)]
        api32.SetTokenInformation.argtypes = [w.HANDLE,c.c_int,c.c_void_p,w.DWORD]
        api32.GetTokenInformation.argtypes = [w.HANDLE,c.c_int,c.c_void_p,w.DWORD,c.POINTER(w.DWORD)]
        api32.ConvertSidToStringSidW.argtypes = [c.c_void_p,c.POINTER(w.LPWSTR)]
        api32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [w.LPCWSTR,w.DWORD,c.POINTER(c.c_void_p),c.c_void_p]
        api32.GetSecurityDescriptorDacl.argtypes = [c.c_void_p,c.POINTER(w.BOOL),c.POINTER(c.c_void_p),c.POINTER(w.BOOL)]
        api32.SetKernelObjectSecurity.argtypes = [w.HANDLE,w.DWORD,c.c_void_p]
        api32.CreateProcessWithTokenW.argtypes = [w.HANDLE,w.DWORD,w.LPCWSTR,w.LPWSTR,w.DWORD,c.c_void_p,w.LPCWSTR,c.POINTER(STARTUPINFO),c.POINTER(PROCESSINFO)]
        source,filtered=w.HANDLE(),w.HANDLE()
        admin,medium=c.c_void_p(),c.c_void_p()
        descriptor,user_sid_text=c.c_void_p(),w.LPWSTR()
        def checked(result):
            if not result: raise c.WinError(c.get_last_error())
        try:
            checked(api32.OpenProcessToken(kernel.GetCurrentProcess(),0xF01FF,c.byref(source)))
            checked(api32.ConvertStringSidToSidW("S-1-5-32-544",c.byref(admin)))
            disabled=SIDATTR(admin,0)
            checked(api32.CreateRestrictedToken(source,1,1,c.byref(disabled),0,None,0,None,c.byref(filtered)))
            # The built-in Administrator's owner/default ACL may contain only
            # Administrators and SYSTEM. A filtered token must own/access its
            # own pipes, child processes and tokens like an ordinary user.
            required=w.DWORD()
            api32.GetTokenInformation(filtered,1,None,0,c.byref(required))
            token_user=c.create_string_buffer(required.value)
            checked(api32.GetTokenInformation(filtered,1,token_user,len(token_user),c.byref(required)))
            user_sid=c.c_void_p.from_buffer(token_user)
            checked(api32.SetTokenInformation(filtered,4,c.byref(user_sid),c.sizeof(user_sid)))
            checked(api32.ConvertSidToStringSidW(user_sid,c.byref(user_sid_text)))
            checked(api32.ConvertStringSecurityDescriptorToSecurityDescriptorW("D:(A;;GA;;;"+user_sid_text.value+")(A;;GA;;;SY)",1,c.byref(descriptor),None))
            present,defaulted=w.BOOL(),w.BOOL()
            acl=c.c_void_p()
            checked(api32.GetSecurityDescriptorDacl(descriptor,c.byref(present),c.byref(acl),c.byref(defaulted)))
            checked(api32.SetTokenInformation(filtered,6,c.byref(acl),c.sizeof(acl)))
            checked(api32.SetKernelObjectSecurity(filtered,4,descriptor))
            checked(api32.ConvertStringSidToSidW("S-1-16-8192",c.byref(medium)))
            label=SIDATTR(medium,0x20)
            checked(api32.SetTokenInformation(filtered,25,c.byref(label),c.sizeof(label)+12))
            checked(api32.CreateProcessWithTokenW(filtered,0,str(app/"BlueBean.exe"),None,
                subprocess.CREATE_NO_WINDOW|0x404,block,str(app),c.byref(info),c.byref(process)))
            assert process_integrity(process.dwProcessId)==0x2000
            kernel.ResumeThread(process.hThread)
        finally:
            for handle in (filtered,source):
                if handle: kernel.CloseHandle(handle)
            kernel.LocalFree.argtypes=[c.c_void_p]
            for sid in (admin,medium,descriptor,c.cast(user_sid_text,c.c_void_p)):
                if sid: kernel.LocalFree(sid)
    else:
        # A normal desktop process already runs at medium integrity. It does
        # not hold the privilege to start another user's token.
        assert kernel.CreateProcessW(str(app/"BlueBean.exe"),None,None,None,False,
            subprocess.CREATE_NO_WINDOW|0x400,block,str(app),c.byref(info),c.byref(process)), c.WinError(c.get_last_error())
        if args.medium:
            assert process_integrity(process.dwProcessId) == 0x2000
    kernel.CloseHandle(process.hThread)
    kernel.CloseHandle(process.hProcess)


def targets():
    port = read(".env-ui-port.json")["port"]
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            f"http://127.0.0.1:{port}/json/list", timeout=2) as response:
        return json.load(response)


def windows(pid, surface=None):
    rows = []
    @CALLBACK
    def visit(hwnd, _):
        owner = w.DWORD()
        user.GetWindowThreadProcessId(hwnd, c.byref(owner))
        if not pid or owner.value == pid:
            rect = w.RECT()
            user.GetWindowRect(hwnd, c.byref(rect))
            title = c.create_unicode_buffer(512)
            user.GetWindowTextW(hwnd, title, len(title))
            window_class = c.create_unicode_buffer(256)
            user.GetClassNameW(hwnd, window_class, len(window_class))
            rows.append({"hwnd": hwnd, "pid": owner.value, "title": title.value,
                         "class": window_class.value,
                         "rect": [rect.left, rect.top, rect.right, rect.bottom],
                         "visible": bool(user.IsWindowVisible(hwnd))})
        return True
    c.set_last_error(0)
    ok = user.EnumDesktopWindows(surface or desktop, visit, 0)
    if not ok and c.get_last_error():
        raise c.WinError(c.get_last_error())
    return rows


before = input_desktop()
desktop_name = "BlueBeanAcceptance_" + uuid.uuid4().hex[:10]
desktop = user.CreateDesktopW(desktop_name, None, None, 0, 0x1FF, None)
assert desktop, c.WinError(c.get_last_error())
env = dict(os.environ)
for name in ("DEEPSEEK_API_KEY", "PYTHONHOME", "PYTHONPATH", "DSH_HOME", "LAN_BRIDGE_TOKEN", "LAN_BRIDGE_URL"):
    env.pop(name, None)
report = {"input_desktop_before": before, "medium_token":args.medium,"checks": {}}
template_before = (app/"lan_seats/lib/client.js").read_bytes()
addon_templates = {name: (app / 'lan_plugin' / name).read_bytes()
                   for name in ('index.js', 'addons.js')} if args.addons else {}
browser_pid = 0
try:
    started = time.monotonic()
    with (startup_lock(data / ".dsh-startup.lock", timeout=2) if args.first_use else nullcontext()):
        launch_product()
        browser = wait_for(lambda: read(".startup-browser.json"), 35)
        browser_pid = browser["pid"]
        tested_browser_pids = [browser_pid]
        if args.medium:
            from windows_security import process_integrity
            report["checks"]["browser_medium_integrity"] = process_integrity(browser_pid) == 0x2000
        if args.first_use:
            verify_welcome(started)
            if args.hide_while_loading:
                hide_pending_panel(browser_pid)
            report["released_dsh_seconds"] = round(time.monotonic() - started, 3)
    report["private_windows"] = windows(0)
    report["checks"]["no_console_windows"] = not any(x["visible"] and x["class"]=="ConsoleWindowClass" for x in report["private_windows"])
    user.OpenDesktopW.argtypes = [w.LPCWSTR, w.DWORD, w.BOOL, w.DWORD]
    user.OpenDesktopW.restype = w.HANDLE
    default_surface = user.OpenDesktopW("Default", 0, False, 0x41)
    if default_surface:
        report["browser_windows_on_default"] = windows(browser_pid, default_surface)
        user.CloseDesktop(default_surface)
    assert report.get("browser_windows_on_default") == [], "Test leaked onto the input desktop"
    visible = wait_for(lambda: next((x for x in windows(browser_pid) if x["visible"] and x["rect"][2]-x["rect"][0]>500), None), 10)
    report["browser_ready_seconds"] = browser["seconds"]
    report["native_window_seconds"] = round(time.monotonic() - started, 3)
    report["checks"]["native_window_on_private_desktop"] = True
    ready = wait_for(lambda: (s if (s := read(".startup-services.json"))["status"] == "ready" else None), 110)
    report["assistant_ready_seconds"] = ready["seconds"]
    clean_state = command({"command": "list"})
    report["checks"]["fresh_user_has_no_development_environments"] = clean_state.get("ok") is not False and clean_state.get("envs") == []
    assert report["checks"]["fresh_user_has_no_development_environments"], 'Fresh install unexpectedly contains environments'
    report["checks"]["first_run_marker_created"] = wait_for(
        lambda: (data / ".first-run-runtime-ready-v1.json").is_file(), 3)
    dsh = read(".dsh-web.json")
    port_prefix = "http://127.0.0.1:" + str(dsh["port"])
    target = wait_for(lambda: next((t for t in targets() if t.get("url") == port_prefix + "/"), None), 25)
    if args.hide_while_loading:
        from _env_driver import post_click
        wait_for(lambda: evaluate(target, "document.readyState === 'complete'"), 20)
        time.sleep(1)
        assert command({"command":"overlay","query":True})["visible"] is False
        report["checks"]["late_attachment_respects_user_hide"] = True
        post_click(visible["hwnd"],32,77)
        wait_for(lambda: command({"command":"overlay","query":True})["visible"] is True, 5)
        report["checks"]["toolbar_recovers_first_setup_after_hide"] = True
    # Verify automatic attachment. Explicitly opening the assistant here
    # without a prior hide would mask a missing first-run panel on empty profiles.
    wait_for(lambda: evaluate(target, "!!document.querySelector('[role=dialog],dialog[open],[aria-modal=true]')"), 30)
    report["first_run_dialog_seconds"] = round(time.monotonic() - started, 3)
    screenshot(target, "first-run.png")
    snapshot = evaluate(target, "JSON.stringify({text:document.body.innerText.slice(0,2400),buttons:[...document.querySelectorAll('button')].map(e=>({text:e.innerText,aria:e.getAttribute('aria-label')})).slice(-35),dialogs:[...document.querySelectorAll('[role=dialog],dialog[open],[aria-modal=true]')].map(e=>({text:e.innerText.slice(0,600),width:e.getBoundingClientRect().width})),shell:!!document.querySelector('.GAkraW_root'),sidebar:!!document.querySelector('.mP3x-q_sidebarCol'),inputs:[...document.querySelectorAll('input')].map(e=>({type:e.type,placeholder:e.placeholder}))})")
    report["first_run_dom"] = json.loads(snapshot)
    # Inspect without collapsing: a rail request intentionally hides an open
    # modal, so subsequent input would otherwise target a hidden WebContents.
    geometry = wait_for(lambda: (g if "modal=1" in
        (g := command({"command": "overlay", "query": True})).get("geometry", "") else None), 10)
    report["first_run_geometry"] = geometry
    report["checks"]["first_run_attach"] = geometry.get("ok", False)
    report["checks"]["onboarding_full_width"] = (
        geometry.get("visible") and "modal=1" in geometry["geometry"] and
        "native_clip=0,0 1024x" in geometry["geometry"])
    # Exercise the real first-use sequence, without any actual credentials.
    click_control(target, wait_dialog_button(target, "继续"))
    add_key = wait_dialog_button(target, "添加 API Key")
    wait_dialog_button(target, "登录")
    report["account_dom"] = evaluate(target,"({text:document.body.innerText.slice(-3500),buttons:[...document.querySelectorAll('button')].map(e=>({text:e.textContent,aria:e.getAttribute('aria-label')})).slice(-25),inputs:[...document.querySelectorAll('input')].map(e=>({type:e.type,placeholder:e.placeholder}))})")
    report["account_geometry"] = command({"command":"overlay","query":True})
    screenshot(target, "account.png")
    if args.first_use:
        report["checks"]["unsigned_login_and_api_key_available"] = (
            "modal=1" in report["account_geometry"]["geometry"] and
            "native_clip=0,0 1024x" in report["account_geometry"]["geometry"] and
            evaluate(target, """['登录','添加 API Key'].every(label => {
                const b = [...document.querySelectorAll('[role=dialog] button')].find(e=>e.textContent.trim()===label);
                if (!b || b.disabled) return false;
                const r=b.getBoundingClientRect();
                return b.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))
            })"""))
    if args.dismiss:
        click_control(target, """document.querySelector('[role=dialog] button[aria-label="关闭"]')""")
    else:
        click_control(target, add_key)
        wait_for(lambda: evaluate(target, "!!document.querySelector('input[type=password]')"), 15)
        skip = wait_dialog_button(target, "稍后配置")
        report["api_key_dom"] = evaluate(target,"({text:document.body.innerText.slice(-3000),inputs:[...document.querySelectorAll('input')].map(e=>({type:e.type,placeholder:e.placeholder,rect:(()=>{let r=e.getBoundingClientRect();return [r.x,r.y,r.width,r.height]})()})),buttons:[...document.querySelectorAll('[role=dialog] button')].map(e=>({text:e.textContent,aria:e.getAttribute('aria-label')}))})")
        report["api_key_geometry"] = command({"command":"overlay","query":True})
        screenshot(target, "api-key.png")
        report["checks"]["api_key_input_reachable"] = evaluate(target,"(()=>{const e=document.querySelector('input[type=password]');if(!e)return false;const r=e.getBoundingClientRect();e.focus();return r.x>=0&&r.right<=innerWidth&&r.bottom<=innerHeight&&document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)===e})()")
        rpc(target["webSocketDebuggerUrl"],"Input.insertText",{"text":"acceptance-only-not-a-real-key"})
        report["checks"]["api_key_input_editable"] = evaluate(target,"document.querySelector('input[type=password]')?.value==='acceptance-only-not-a-real-key'")
        # Clear through real editing events. A DOM value assignment leaves React's
        # credential draft dirty and correctly triggers an unsaved-changes dialog.
        for event in (
            {"type":"rawKeyDown","key":"a","code":"KeyA","windowsVirtualKeyCode":65,"modifiers":2},
            {"type":"keyUp","key":"a","code":"KeyA","windowsVirtualKeyCode":65,"modifiers":2},
            {"type":"rawKeyDown","key":"Backspace","code":"Backspace","windowsVirtualKeyCode":8},
            {"type":"keyUp","key":"Backspace","code":"Backspace","windowsVirtualKeyCode":8},
        ):
            rpc(target["webSocketDebuggerUrl"],"Input.dispatchKeyEvent",event)
        report["checks"]["temporary_key_cleared_without_saving"] = evaluate(target,"document.querySelector('input[type=password]')?.value===''")
        click_control(target, skip)
    wait_for(lambda: "modal=0" in command({"command":"overlay","query":True}).get("geometry",""), 15)
    report["after_skip_dialogs"] = evaluate(target,"[...document.querySelectorAll('[role=dialog],dialog[open],[aria-modal=true]')].map(e=>({text:e.textContent.slice(0,1200),width:e.getBoundingClientRect().width,height:e.getBoundingClientRect().height,buttons:[...e.querySelectorAll('button')].map(b=>({text:b.textContent,disabled:b.disabled}))}))")
    report["after_skip_geometry"] = command({"command":"overlay","query":True})
    if args.first_use:
        report["checks"]["deferral_recorded_without_login"] = evaluate(target,
            """localStorage.getItem('lan-dsh-setup-deferred-v1') === '1'""")
    if args.dismiss:
        # Closing the account dialog must leave a useful product even when
        # the user exits without ever creating an environment.
        before_empty = (data / "DSH" / ".credentials.yaml").stat()
        if args.theme_sync:
            import theme_desktop_fixture
            theme_desktop_fixture.verify(sys.modules[__name__], target)
        report["empty_shutdown_seconds"] = close_product(browser_pid)
        empty_start = time.time()
        launch_product()
        empty = wait_for(lambda: (s if (s := read(".startup-browser.json")).get(
            "recorded_at", 0) > empty_start else None), 30)
        browser_pid = empty["pid"]
        tested_browser_pids.append(browser_pid)
        target = wait_for(lambda: next((t for t in targets() if t.get("url") == port_prefix + "/"), None), 25)
        wait_for(lambda: evaluate(target, "!!document.querySelector('[aria-label=账号菜单]')"), 20)
        wait_for(lambda: "loading=0" in command({"command":"overlay","query":True}).get("geometry",""), 15)
        time.sleep(2)
        empty_panel = command({"command":"overlay","query":True})
        if args.theme_sync:
            theme_desktop_fixture.verify_restart(sys.modules[__name__], target)
        report["checks"]["guest_reopen_without_envs"] = (
            "native_clip=0,0 280x" in empty_panel["geometry"] and "modal=0" in empty_panel["geometry"]
            and empty_panel["visible"] and command({"command":"list"}).get("envs") == []
            and any(t.get("url") == (app / "assets/welcome.html").as_uri() for t in targets()))
        after_empty = (data / "DSH" / ".credentials.yaml").stat()
        report["checks"]["empty_reopen_no_login_write"] = (
            (after_empty.st_size, after_empty.st_mtime_ns) ==
            (before_empty.st_size, before_empty.st_mtime_ns))
        visible = wait_for(lambda: next((x for x in windows(browser_pid) if x["visible"]
            and x["class"] == "Chrome_WidgetWin_1" and x["rect"][2]-x["rect"][0]>500), None), 8)
    report["checks"]["normal_sidebar_restored_after_onboarding"] = "native_clip=0,0 280x" in command({"command":"overlay","mode":"rail"})["geometry"]
    report["overlay_cycles"] = []
    for cycle in range(8):
        hidden = command({"command":"overlay","on":False})
        wait_for(lambda: not read("BrowserProfile/Default/lan-layer-state.json").get("visible"), 3)
        restored = command({"command":"overlay","on":True})
        wait_for(lambda: read("BrowserProfile/Default/lan-layer-state.json").get("visible"), 3)
        report["overlay_cycles"].append({"hidden":hidden.get("visible") is False,"restored":restored.get("visible") is True})
    report["checks"]["overlay_hide_restore_8_cycles"] = all(x["hidden"] and x["restored"] for x in report["overlay_cycles"])
    from _env_driver import post_click
    report["native_toolbar_cycles"] = []
    for cycle in range(8):
        post_click(visible["hwnd"],32,77)
        wait_for(lambda: not read("BrowserProfile/Default/lan-layer-state.json").get("visible"), 3)
        post_click(visible["hwnd"],32,77)
        wait_for(lambda: read("BrowserProfile/Default/lan-layer-state.json").get("visible"), 3)
        report["native_toolbar_cycles"].append(True)
    report["checks"]["native_toolbar_8_cycles"] = len(report["native_toolbar_cycles"])==8
    report["environment_list"] = api("/v1/lan/manage/list",{})
    report["checks"]["environment_api"] = bool(report["environment_list"].get("ok"))
    report["checks"]["environment_api_starts_empty"] = report["environment_list"].get("envs") == []
    assert report["checks"]["environment_api_starts_empty"], 'Management API unexpectedly seeded environments'
    if args.environment_window:
        target = wait_for(lambda: next((t for t in targets() if t.get("url") == port_prefix + "/"), None), 15)
        verify_environment_workspace(target)
    created = api("/v1/lan/manage/save",{"env_id":"acceptance-001","display_name":"Acceptance environment","proxy":"direct","create_only":True})
    report["environment_save"] = created
    report["checks"]["environment_save_api"] = bool(created.get("ok"))
    selected = command({"command":"activate","env_id":"acceptance-001"})
    report["checks"]["environment_activate"] = bool(selected.get("ok"))
    from browser_backend import BrowserBackend
    backend = BrowserBackend()
    report["kernel_state_paths"] = [str(backend.KERNEL_PORT_FILE),str(backend.KERNEL_TOKEN_FILE)]
    try:
        time.sleep(0.5)
        report["kernel_observe"] = backend.kernel_task("acceptance-001",[{"observe":True}],timeout=5)
        report["checks"]["automation_transport"] = bool(report["kernel_observe"].get("ok"))
    except Exception as exc:
        report["kernel_error"] = repr(exc)
        report["kernel_error_browser_identity"] = process_identity(browser_pid)
        report["kernel_error_targets"] = [{k:t.get(k) for k in ("url","type","id")} for t in targets()]
        report["checks"]["automation_transport"] = False
    # Preserve the actual first completion marker and service identities across
    # a shortcut reuse and a browser restart.
    marker = (data/".first-run-runtime-ready-v1.json").read_bytes()
    service_before = {name:read(name) for name in (".dsh-web.json",".lan-bridge.json")}
    if args.check_startup:
        # Only metadata from this disposable profile. No cookie inspection.
        ledger = data / "DSH" / ".credentials.yaml"
        login_before = ledger.stat()
    automation_before = (data/".lan-automation-port").read_text()
    launched_at = time.time()
    launch_product()
    reused = wait_for(lambda: (s if (s:=read(".startup-browser.json")).get("recorded_at",0)>launched_at else None), 15)
    report["checks"]["shortcut_reuses_browser_and_port"] = reused.get("reused") and reused["pid"]==browser_pid and (data/".lan-automation-port").read_text()==automation_before
    if args.check_startup:
        # The browser can be reused before the helper has attached. Finish
        # this launch before measuring the next shortcut independently.
        wait_for(lambda: (s if (s := read(".startup-services.json")).get("started_at", 0) >= launched_at
                          and s["status"] == "ready" else None), 30)
    report["first_shutdown_seconds"] = close_product(browser_pid)
    launched_at = time.time()
    warm_started = time.monotonic()
    launch_product()
    warm = wait_for(lambda: (s if (s:=read(".startup-browser.json")).get("recorded_at",0)>launched_at else None), 20)
    browser_pid=warm["pid"]
    tested_browser_pids.append(browser_pid)
    report["warm_browser_seconds"] = warm["seconds"]
    # A shortcut-reuse helper may already own initialization when the next
    # browser starts. Its completion (rather than its spawn) must be newer.
    wait_for(lambda: (s if (s:=read(".startup-services.json")).get("started_at",0)+s.get("seconds",0)>=launched_at and s["status"]=="ready" else None), 30)
    report["checks"]["warm_service_reuse"] = all(read(name)["pid"]==state["pid"] for name,state in service_before.items())
    if args.check_startup:
        warm_target = wait_for(lambda: next((t for t in targets()
                                             if t.get("url") == port_prefix + "/"), None), 20)
        wait_for(lambda: evaluate(warm_target, """!!document.querySelector(
            '.GAkraW_root, [role=dialog], [aria-modal=true], dialog[open]')"""), 20)
        report["warm_assistant_dom_seconds"] = round(time.monotonic() - warm_started, 3)
        geometry = wait_for(lambda: (g if "loading=0" in
            (g := command({"command":"overlay","query":True}).get("geometry", "")) else None), 15)
        if args.first_use:
            # The account step can mount after the initial shell, especially
            # with a cold model selector. Check again after it has settled.
            time.sleep(2)
            geometry = command({"command":"overlay","query":True})["geometry"]
        report["warm_assistant_geometry"] = geometry
        report["warm_dialogs"] = evaluate(warm_target, """[...document.querySelectorAll(
            '[role=dialog], [aria-modal=true], dialog[open]')].map(d=>({
              title:d.querySelector('h1,h2,h3,[role=heading]')?.textContent?.trim()?.slice(0,40),
              buttons:[...d.querySelectorAll('button')].map(b=>(b.innerText || b.ariaLabel || '').trim().slice(0,28))
            }))""")
        screenshot(warm_target, "warm.png")
        if args.addons:
            # Query the reconnected service from the signed-out workbench.
            # A cached or recreated inventory must agree with the removal and
            # recovery operations performed before the browser restarted.
            inventory = evaluate(warm_target, """(async () => {
                const response = await fetch('/bluebean/addons', {
                    method: 'POST', credentials: 'same-origin', cache: 'no-store',
                    headers: {'Content-Type': 'application/json', 'X-BlueBean-Addons': '1'},
                    body: JSON.stringify({op:'list'})
                })
                const result = await response.json()
                if (!response.ok || !result.ok || !result.connected) return {connected:false}
                const active = result.items.filter(x=>x.kind==='skill' && x.name==='design-assistant')
                return {connected:true, developer:result.developer,
                    recovered:active.length===1 && active[0].enabled && !active[0].related.length,
                    removed:!result.items.some(x=>['design_tools','BlueBean Addon Demo'].includes(x.name))}
            })()""")
            report["checks"]["addon_catalog_reconnects_after_restart"] = (
                inventory == dict(connected=True, developer=False, recovered=True, removed=True))
        if args.first_use:
            report["checks"]["no_repeated_optional_setup"] = (
                not report["warm_dialogs"] and "modal=0" in geometry and
                "native_clip=0,0 280x" in geometry)
            report["checks"]["welcome_only_without_environments"] = not any(
                t.get("url") == (app / "assets/welcome.html").as_uri() for t in targets())
            if report["checks"]["no_repeated_optional_setup"]:
                # Check that skipping setup kept the signed-out user in
                # control. Do not start a real provider authorization.
                click_control(warm_target, """document.querySelector('[aria-label="账号菜单"]')""")
                wait_for(lambda: evaluate(warm_target, """[...document.querySelectorAll('[role=menuitem]')]
                    .some(b=>b.textContent.trim()==='登录' && !b.disabled &&
                     b.getClientRects().length > 0)"""), 8)
                report["checks"]["manual_login_still_available"] = True
                for kind in ("rawKeyDown", "keyUp"):
                    rpc(warm_target["webSocketDebuggerUrl"], "Input.dispatchKeyEvent",
                        {"type":kind, "key":"Escape", "code":"Escape", "windowsVirtualKeyCode":27})
        report["checks"]["warm_assistant_rendered"] = (
            "layer=1" in geometry and "load_failed=0" in geometry and
            ("modal=1" in geometry or "bootstrap=0" in geometry))
        login_after = ledger.stat()
        report["checks"]["warm_login_store_unchanged"] = (
            login_before.st_size == login_after.st_size and
            login_before.st_mtime_ns == login_after.st_mtime_ns)
    report["checks"]["first_run_completed_once"] = (data/".first-run-runtime-ready-v1.json").read_bytes()==marker
    notice_log = (data/"logs/shortcut-launch.log").read_text(encoding="utf-8")
    report["checks"]["first_run_notice_only_once"] = (
        notice_log.count("startup notice: first-run-runtime-preparation") == 1 and
        notice_log.count("startup notice: normal-startup") == (3 if args.dismiss else 2))
    report["checks"]["saved_environment_survives_restart"] = any(e.get("env_id")=="acceptance-001" for e in api("/v1/lan/manage/list",{}).get("envs",[]))
    report["checks"]["restart_adds_no_demo_environments"] = {
        e.get("env_id") for e in api("/v1/lan/manage/list",{}).get("envs",[])
    } == {"acceptance-001"}
    # Graceful shutdown must also be safe with an attached assistant.
    report["final_shutdown_seconds"] = close_product(browser_pid)
    import struct
    crashes = []
    for dump in (data/"BrowserProfile/Crashpad/reports").glob("*.dmp"):
        blob = dump.read_bytes()
        count, directory = struct.unpack_from("<II",blob,8)
        streams = {struct.unpack_from("<I",blob,directory+i*12)[0]:struct.unpack_from("<I",blob,directory+i*12+8)[0] for i in range(count)}
        pid = struct.unpack_from("<I",blob,streams[15]+8)[0] if 15 in streams else None
        if pid in tested_browser_pids:
            crashes.append(dump.name)
    report["browser_crash_dumps"] = crashes
    report["checks"]["no_browser_crash_on_activation_or_exit"] = not crashes
    report["checks"]["plugin_template_immutable"] = (app/"lan_seats/lib/client.js").read_bytes()==template_before
    if args.addons:
        installed = data / 'DSH' / 'profiles' / 'web' / 'node_modules' / 'lan-browser'
        report["checks"]["addon_modules_immutable"] = all(
            (app / 'lan_plugin' / name).read_bytes() == content for name, content in addon_templates.items())
        report["checks"]["addon_modules_synced"] = all(
            (installed / name).read_text(encoding='utf8') == content.decode('utf8').replace('\r\n', '\n')
            for name, content in addon_templates.items())
    report["input_desktop_after"] = input_desktop()
    report["input_desktop_observation_available"] = before is not None and report["input_desktop_after"] is not None
    if report["input_desktop_observation_available"]:
        report["checks"]["user_desktop_unchanged"] = report["input_desktop_after"] == before
    report["passed"] = all(report["checks"].values())
    print(json.dumps({k:report[k] for k in ("browser_ready_seconds","assistant_ready_seconds","checks","passed")}, ensure_ascii=True), flush=True)
    assert report["passed"], "Acceptance checks failed; see product-test.json"
finally:
    (data / "product-test.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    # Only the disposable browser and services recorded in this test home.
    pids = [browser_pid]
    for name in (() if args.leave_services else (".dsh-web.json", ".lan-bridge.json", ".startup-services.json", "BrowserProfile/.env-check-service.json")):
        try:
            pids.append(int(read(name).get("pid") or 0))
        except (OSError, ValueError):
            pass
    for pid in set(pids):
        identity = process_identity(pid)
        if pid and identity.get("alive") and Path(identity.get("image","")).is_relative_to(app):
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    user.CloseDesktop(desktop)
