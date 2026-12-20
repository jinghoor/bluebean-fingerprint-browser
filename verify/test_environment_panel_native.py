"""Verify the production click handler against the real native clip, on a private desktop."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import env_cli
from _env_driver import Cdp

OUT = ROOT / '.work/environment-panel-visibility' / ('native-' + time.strftime('%Y%m%d-%H%M%S'))
PROFILE = OUT / 'Profile'
(PROFILE / 'Default').mkdir(parents=True)
source = (ROOT / 'lan_seats/lib/client.js').read_text(encoding='utf-8')
handler = source[source.index('    function installOverlayHost(ctx) {'):source.index('    function apply(ctx) {')]
fixture = ('''<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0}.shell{display:flex;height:100vh}.mP3x-q_sidebarCol{width:280px;flex-shrink:0;background:#eff4ff}
.mP3x-q_centerCol{flex:1;background:#fff;padding:20px}button{display:block;margin:12px;padding:12px}
</style></head><body><div class="shell"><aside class="mP3x-q_sidebarCol"><div class="GAkraW_root">
<nav><button aria-label="我的环境"><span>我的环境</span></button></nav>
<button class="lan-env-sidebar-toggle">切换列表</button><button class="lan-env-sidebar-env">测试环境</button>
<button class="lan-env-sidebar-account">测试账号</button><button id="conversation">测试会话</button>
</div></aside><main class="mP3x-q_centerCol">管理页面</main></div><script>'''
           + handler + '\ninstallOverlayHost({effect: effect => effect()});</script></body></html>').encode('utf-8')


release_home = threading.Event()
requests = []
home_mode = 'slow'


class Fixture(BaseHTTPRequestHandler):
    def handle(self):
        try:
            super().handle()
        except (ConnectionResetError, BrokenPipeError):
            pass  # Disposing the browser also closes idle HTTP connections.

    def log_message(self, *args):
        pass

    def do_GET(self):
        global home_mode
        status = 200
        if self.path == '/?token=fixture':
            requests.append('launch')
            if home_mode == 'sign-in':
                home_mode = 'ready'
                self.send_response(303)
                self.send_header('Location', './')
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                return
            if home_mode == 'slow':
                release_home.wait(30)
            status = 401 if home_mode == 'denied' else 200
            body = fixture
        elif self.path == '/':
            requests.append('home')
            if home_mode == 'slow':
                release_home.wait(30)
            status = {'denied': 401, 'sign-in': 401, 'busy': 503}.get(home_mode, 200)
            body = fixture if status == 200 else b'<!doctype html><p>Not ready</p>'
        else:
            body = fixture if self.path in ('/overlay', '/deferred') else b'<html><body style="background:#c7f5dc">Browsing page</body></html>'
        self.send_response(status)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


server = ThreadingHTTPServer(('127.0.0.1', 0), Fixture)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{server.server_port}'
user, kernel = c.WinDLL('user32', use_last_error=True), c.WinDLL('kernel32', use_last_error=True)


class SI(c.Structure):
    _fields_ = [('cb', w.DWORD), ('lpReserved', w.LPWSTR), ('lpDesktop', w.LPWSTR), ('lpTitle', w.LPWSTR),
                ('dwX', w.DWORD), ('dwY', w.DWORD), ('dwXSize', w.DWORD), ('dwYSize', w.DWORD),
                ('dwXCountChars', w.DWORD), ('dwYCountChars', w.DWORD), ('dwFillAttribute', w.DWORD),
                ('dwFlags', w.DWORD), ('wShowWindow', w.WORD), ('cbReserved2', w.WORD),
                ('lpReserved2', c.c_void_p), ('hStdInput', w.HANDLE), ('hStdOutput', w.HANDLE), ('hStdError', w.HANDLE)]


class PI(c.Structure):
    _fields_ = [('hProcess', w.HANDLE), ('hThread', w.HANDLE), ('dwProcessId', w.DWORD), ('dwThreadId', w.DWORD)]


user.CreateDesktopW.argtypes = [w.LPCWSTR, w.LPCWSTR, c.c_void_p, w.DWORD, w.DWORD, c.c_void_p]
user.CreateDesktopW.restype = w.HANDLE
user.CloseDesktop.argtypes = [w.HANDLE]
kernel.CreateProcessW.argtypes = [w.LPCWSTR, w.LPWSTR, c.c_void_p, c.c_void_p, w.BOOL, w.DWORD, c.c_void_p,
                                 w.LPCWSTR, c.POINTER(SI), c.POINTER(PI)]
kernel.CloseHandle.argtypes = [w.HANDLE]
kernel.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
desktop_name = 'BlueBeanPanelTest_' + uuid.uuid4().hex[:10]
desktop = user.CreateDesktopW(desktop_name, None, None, 0, 0x1ff, None)
assert desktop, c.WinError(c.get_last_error())
with socket.socket() as sock:
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
chrome = Path(os.environ.get('BLUEBEAN_TEST_CHROME', str(Path(ROOT.anchor) / 'chromium/src/out/Release-pgo/chrome.exe')))
argv = [str(chrome), f'--user-data-dir={PROFILE}', f'--remote-debugging-port={port}', '--no-first-run',
        '--no-default-browser-check', '--window-size=1500,950', '--disable-background-networking',
        '--disable-component-update', '--disable-features=CalculateNativeWinOcclusion', base + '/page']
environment = dict(os.environ, LAN_PRODUCT_HOME=str(OUT), BLUEBEAN_DATA=str(OUT))
block = c.create_unicode_buffer('\0'.join(f'{k}={v}' for k, v in sorted(environment.items())) + '\0\0')
si, pi = SI(), PI()
si.cb = c.sizeof(si)
si.lpDesktop = 'WinSta0\\' + desktop_name
report = {'checks': [], 'passed': False, 'scope': 'private desktop, disposable profile, production click handler and real native host'}
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def wait(fn, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = fn()
            if value:
                return value
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(.05)
    raise TimeoutError('condition not reached')


def command(**payload):
    reply = env_cli.send(PROFILE / 'Default', payload, 5)
    assert reply.get('ok'), reply
    return reply


def targets():
    with opener.open(f'http://127.0.0.1:{port}/json/list', timeout=2) as response:
        return json.load(response)


def evaluate(target, expression):
    with Cdp(target['webSocketDebuggerUrl']) as connection:
        reply = connection.send('Runtime.evaluate', {'expression': expression, 'returnByValue': True})['result']
        assert not reply.get('exceptionDetails'), reply
        return reply.get('result', {}).get('value')


def geometry():
    return command(command='overlay', query=True)['geometry']


def measure(text, key):
    match = re.search(key + r'=(-?\d+),(-?\d+) (\d+)x(\d+)', text)
    assert match, text
    return tuple(map(int, match.groups()))


def native_clicker():
    # Use the private desktop HWND so input goes through the native targeter.
    callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    user.EnumDesktopWindows.argtypes = [w.HANDLE, callback, w.LPARAM]
    user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    user.GetDpiForWindow.argtypes = [w.HWND]
    user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    user.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, c.c_int]

    def window():
        windows = []

        @callback
        def collect(hwnd, _):
            pid = w.DWORD()
            name = c.create_unicode_buffer(64)
            user.GetWindowThreadProcessId(hwnd, c.byref(pid))
            user.GetClassNameW(hwnd, name, len(name))
            if pid.value == pi.dwProcessId and name.value == 'Chrome_WidgetWin_1':
                windows.append(hwnd)
            return True

        user.EnumDesktopWindows(desktop, collect, 0)
        return windows[0] if windows else None

    hwnd = wait(window)
    scale = user.GetDpiForWindow(hwnd) / 96

    def click(x, y):
        host_x, host_y, _, _ = measure(geometry(), 'host')
        x, y = round((host_x + x) * scale), round((host_y + y) * scale)
        packed = (x & 0xffff) | ((y & 0xffff) << 16)
        for message, flags in ((0x0200, 0), (0x0201, 1), (0x0202, 0)):
            assert user.PostMessageW(hwnd, message, flags, packed)

    return click


def verify_startup(page):
    global home_mode
    launch = base + '/?token=fixture'
    click = native_clicker()
    with Cdp(page['webSocketDebuggerUrl']) as connection:
        navigation = connection.send('Page.navigate', {'url': base + '/page'})['result']
        assert not navigation.get('errorText'), navigation
    wait(lambda: evaluate(page, '[location.href, document.readyState]') == [base + '/page', 'complete'])
    evaluate(page, 'window.hits=0; document.onclick=()=>{hits++}; true')
    command(command='overlay', mode='attach', url=launch)
    wait(lambda: requests)
    pending = geometry()
    report['loading_geometry'] = pending
    assert requests == ['home'], requests
    assert 'loading=1' in pending and 'reserved=280' in pending, pending
    assert measure(pending, 'host')[2] == 280, pending
    assert measure(pending, 'webview')[2] >= 1024, pending
    assert measure(pending, 'native_clip')[2] <= 280, pending
    click(460, 65)
    wait(lambda: evaluate(page, 'hits') == 1)
    assert 'layer=1' in geometry()
    if os.environ.get('BLUEBEAN_TEST_SLOW_STARTUP'):
        pending = wait(lambda: (g if 'slow_load=1' in (g := geometry()) else None), 20)
        assert 'load_failed=0' in pending and measure(pending, 'host')[2] == 280
        assert requests == ['home']
        click(460, 65)
        wait(lambda: evaluate(page, 'hits') == 2)
        evaluate(page, 'window.hits=1')
        report['checks'].append('slow_load_keeps_page_usable_and_never_retries_unprompted')
    release_home.set()
    ready = wait(lambda: (g if 'bootstrap=0' in (g := geometry()) else None))
    assert 'loading=0' in ready and 'slow_load=0' in ready
    assert requests == ['home'], requests
    report['checks'].append('pending_home_keeps_browsing_page_clickable_without_relogin')
    state_file = PROFILE / 'Default/lan-layer-state.json'
    before = state_file.stat().st_mtime_ns
    for i in range(3):
        click(450, 65)
        wait(lambda: evaluate(page, 'hits') == i + 2)
    assert state_file.stat().st_mtime_ns == before
    report['checks'].append('already_collapsed_page_clicks_never_rewrite_state')
    command(command='overlay', mode='attach', url=base + '/standalone')
    wait(lambda: 'loading=0' in geometry())
    report['checks'].append('plain_painted_page_visible_without_seat_plugin')
    command(command='overlay', mode='attach', url=base + '/overlay')
    wait(lambda: 'bootstrap=0' in geometry())
    for mode in ('sign-in', 'busy', 'denied'):
        command(command='overlay', mode='attach', url=base + '/overlay')
        wait(lambda: 'bootstrap=0' in geometry())
        home_mode = mode
        requests.clear()
        command(command='overlay', on=False)
        command(command='overlay', mode='attach', url=launch)
        assert 'layer=0' in geometry(), 'attaching must respect a hidden host'
        command(command='overlay', on=True)
        if mode == 'sign-in':
            wait(lambda: 'bootstrap=0' in geometry())
            assert requests == ['home', 'launch', 'home'], requests
        else:
            failed = wait(lambda: (g if 'load_failed=1' in (g := geometry()) else None))
            assert measure(failed, 'host')[2] == 280
            assert requests == (['home'] if mode == 'busy' else ['home', 'launch']), requests
            home_mode = 'ready'
            click(64, 115)
            wait(lambda: 'bootstrap=0' in geometry())
            assert requests[-1] == 'home'
        report['checks'].append('bounded_startup_and_manual_retry_' + mode)


def verify_guest_prompts(page):
    # Simulate an origin that has already declined the optional account offer.
    # Never use a real profile, login service or authorization page here.
    key = 'lan-dsh-setup-deferred-v1'
    evaluate(page, f"localStorage.setItem('{key}', '1'); true")
    offer = """(title => {
      const dialog = document.createElement('section');
      dialog.setAttribute('role', 'dialog');
      dialog.innerHTML = '<h2></h2><button aria-label="关闭"></button>' +
        '<button>添加 API Key</button><button>登录</button>';
      dialog.querySelector('h2').textContent = title;
      dialog.querySelector('button').onclick = () => {
        window.closedCount = (window.closedCount || 0) + 1;
        dialog.remove();
      };
      document.body.append(dialog);
      return true;
    })"""
    def load(path):
        command(command='overlay', mode='attach', url=base + path)
        panel = wait(lambda: next((t for t in targets() if t.get('url') == base+path), None))
        wait(lambda: evaluate(panel, "!!document.querySelector('.GAkraW_root')"))
        wait(lambda: 'loading=0' in geometry())
        return panel

    panel = load('/deferred')
    evaluate(panel, offer + "('开始使用')")
    wait(lambda: evaluate(panel, 'window.closedCount === 1'))
    assert 'modal=0' in geometry()
    evaluate(panel, offer + "('开始使用')")
    wait(lambda: 'modal=1' in geometry())
    assert evaluate(panel, 'window.closedCount === 1')
    report['checks'].append('optional_account_offer_skipped_only_once')
    for index, title in enumerate(('预览版说明', '等待登录', '登录失败', '确认启用完全权限', '开始使用')):
        panel = load('/overlay' if index % 2 == 0 else '/deferred')
        if title == '开始使用':
            native_clicker()(36, 21)
        evaluate(panel, offer + '(' + json.dumps(title) + ')')
        wait(lambda: 'modal=1' in geometry())
        assert not evaluate(panel, 'window.closedCount'), title
        assert measure(geometry(), 'native_clip')[2] > 280
    report['checks'].append('manual_sign_in_and_required_prompts_untouched')
    evaluate(page, f"localStorage.removeItem('{key}'); true")
    load('/deferred')
    command(command='overlay', mode='rail')


def verify_workspace(panel):
    """Exercise the real host, on a DSH-shaped local page with no account."""
    import websockets.sync.client

    def user_script(expression):
        with Cdp(panel['webSocketDebuggerUrl']) as connection:
            result = connection.send('Runtime.evaluate', {'expression': expression, 'userGesture': True,
                                                         'returnByValue': True})['result']
        assert not result.get('exceptionDetails'), result
        return result.get('result', {}).get('value')

    def tabs():
        snapshot = env_cli.send(PROFILE / 'Default', {'command': 'list'}, 5)
        return {e['env_id']: [tab['target_id'] for tab in e['tabs']] for e in snapshot['envs']}

    def close(ids, targets):
        return command(command='close-environments', env_ids=ids, target_ids=targets)

    def site_page(env):
        # The target may already show a pending URL while its initial empty
        # document still has an opaque origin. Wait for the real document.
        url = base + '/tab-' + env
        target = wait(lambda: next((t for t in targets() if t.get('url') == url), None))
        wait(lambda: evaluate(target, '[location.href, document.readyState]') == [url, 'complete'])
        return target

    def centered():
        state = geometry()
        x, y, width, height = measure(state, 'workspace')
        left, top, owner_width, owner_height = measure(state, 'owner')
        assert abs(x*2 + width - left*2 - owner_width) <= 2, state
        assert 500 <= width <= owner_width and 360 <= height <= owner_height, state
        return x, y, width, height

    command(command='overlay', on=True, mode='rail')
    initial = wait(lambda: (state if 'collapsed=1' in (state := geometry()) else None))
    assert 'workspace=closed' in initial
    entry = """(() => {
        window.manager = window.open('about:blank', 'BlueBeanEnvironmentWorkspace',
                                    'popup=yes,width=1160,height=760');
        if (!manager || manager.closed) return false;
        manager.document.title = 'Workspace fixture';
        manager.document.body.textContent = 'Same origin';
        return manager.opener === window;
    })()"""
    for cycle in range(6):
        assert user_script(entry)
        position = centered()
        assert measure(geometry(), 'page') == measure(initial, 'page')
        assert measure(geometry(), 'native_clip') == measure(initial, 'native_clip')
        if cycle == 0:
            user_script("manager.moveTo(30,40);true")
            user_script("""console.info('LAN_OVERLAY_UI:{"action":"workspace-enlarge"}');true""")
            assert measure(geometry(), 'workspace')[2] >= position[2]
            user_script("""console.info('LAN_OVERLAY_UI:{"action":"workspace-center"}');true""")
            assert centered() == position
        user_script("manager.close();true")
        wait(lambda: 'workspace=closed' in geometry())
    report['checks'].append('workspace_center_enlarge_and_close_without_reflow')

    # All targets are local fixtures. Never use a real profile, account or proxy.
    for env in ('test-a', 'test-b', 'acct-test'):
        command(command='create', env_id=env, display_name=env, proxy='direct', start_url=base + '/tab-' + env)
        command(command='activate', env_id=env)
        target = site_page(env)
        assert evaluate(target, "localStorage.getItem('workspace-fixture')") is None
        evaluate(target, "localStorage.setItem('workspace-fixture', " + json.dumps(env) + ")")
        if env == 'test-b':
            survivor = target
    report['checks'].append('workspace_same_site_storage_isolated_by_environment')
    command(command='newtab', env_id='test-a', url=base + '/extra')
    original = tabs()
    assert len(original['test-a']) == 2
    bad = env_cli.send(PROFILE / 'Default', {'command': 'close-environments',
                       'env_ids': ['test-a'], 'target_ids': original['test-a'][:1]}, 5)
    assert bad.get('error') == 'environment_tabs_changed' and tabs() == original
    released = original['test-a'] + original['acct-test']
    close(['test-a', 'acct-test'], released)
    wait(lambda: tabs() == {'test-a': [], 'test-b': original['test-b'], 'acct-test': []})
    wait(lambda: set(released).isdisjoint(t['id'] for t in targets()))
    assert evaluate(survivor, "localStorage.getItem('workspace-fixture')") == 'test-b'
    report['checks'].append('closed_targets_gone_survivor_interactive')
    assert command(command='runtime')['active'] == 'test-b'
    close(['test-b'], original['test-b'])
    wait(lambda: not command(command='runtime')['running_envs'])
    assert not command(command='runtime')['active']
    assert json.loads((PROFILE / 'Default/envs.json').read_text(encoding='utf-8'))['start_without_environment']
    command(command='activate', env_id='test-a')
    reopened = tabs()['test-a']
    assert reopened and set(reopened).isdisjoint(original['test-a'])
    report['checks'].append('close_exact_tabs_across_sessions_and_reopen')

    # Confirm twice, cancelling the first prompt. On the second attempt the
    # final page disappears asynchronously after it temporarily regained focus.
    tab = site_page('test-a')
    assert tab['id'] in reopened
    assert evaluate(tab, "localStorage.getItem('workspace-fixture')") == 'test-a'
    report['checks'].append('reopen_preserves_persistent_site_storage')
    with websockets.sync.client.connect(tab['webSocketDebuggerUrl'], open_timeout=5) as socket:
        def send(index, method, **params):
            socket.send(json.dumps({'id': index, 'method': method, 'params': params}))

        def receive(**expected):
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                message = json.loads(socket.recv(timeout=5))
                if all(message.get(k) == v for k, v in expected.items()):
                    assert 'error' not in message, message
                    return message
            raise TimeoutError(str(expected))

        send(1, 'Page.enable')
        receive(id=1)
        send(2, 'Runtime.evaluate', userGesture=True, returnByValue=True, expression="""
            window.onbeforeunload = e => {e.preventDefault();e.returnValue=true};
            navigator.userActivation.hasBeenActive""")
        assert receive(id=2)['result']['result']['value']
        assert close(['test-a'], reopened)['pending']
        assert receive(method='Page.javascriptDialogOpening')['params']['type'] == 'beforeunload'
        send(3, 'Page.handleJavaScriptDialog', accept=False)
        receive(id=3)
        wait(lambda: command(command='runtime')['active'] == 'test-a')
        assert tabs()['test-a'] == reopened
        assert close(['test-a'], reopened)['pending']
        assert receive(method='Page.javascriptDialogOpening')['params']['type'] == 'beforeunload'
        send(4, 'Page.handleJavaScriptDialog', accept=True)
        wait(lambda: not tabs()['test-a'])
        assert not command(command='runtime')['active']
        assert json.loads((PROFILE / 'Default/envs.json').read_text(encoding='utf-8'))['start_without_environment']
    report['checks'].append('beforeunload_cancel_preserves_tab_accept_clears_active')


def verify_preview_routing(page, panel):
    click = native_clicker()
    css = source.split('lan-conversation-dock-style', 1)[1].split('`', 2)[1]
    css += '#preview:not([data-sidebar-right-open]) {display: none}'
    watcher = source[source.index('    function watchConversationDockRegions()'):source.index('    function installConversationDockToggle(ctx)')]
    evaluate(page, 'window.hits=0; document.onclick=()=>{hits++}; true')
    evaluate(panel, """(() => {
      const frame = document.querySelector('.shell');
      frame.classList.add('mP3x-q_frame');
      frame.style.setProperty('--lan-sidebar-width', '280px');
      frame.style.setProperty('--lan-conversation-preferred', '420px');
      document.querySelector('.mP3x-q_sidebarCol').style.width = '280px';
      const holder = frame.appendChild(document.createElement('aside'));
      holder.setAttribute('data-rightbar-col', '');
      holder.innerHTML = `<div id=preview data-sidebar-right-panel=fullscreen style='position:absolute;inset:0;width:100vw'>
        <button id=file-control style='width:90%;height:90%'>File preview</button></div>`;
      window.previewHits = 0;
      document.querySelector('#file-control').onclick = () => previewHits++;
      const style = document.createElement('style');
      style.textContent = """ + json.dumps(css) + """;
      document.head.append(style);
      document.documentElement.dataset.lanConversationDocked = 'true';
    })();
    """ + watcher + 'watchConversationDockRegions(); true')

    for mode in ('left', 'right'):
        evaluate(panel, """(() => {
          const mode = """ + json.dumps(mode) + """;
          document.documentElement.dataset.lanConversationDockMode = mode;
          document.querySelector('#preview').setAttribute('data-sidebar-right-open', '');
          console.info('LAN_OVERLAY_UI:' + JSON.stringify({action:'dock', shell_ready:true,
            sidebar_width:280, conversation_width:420, fixed_right:mode==='right', docked_left:mode==='left'}));
          return true;
        })()""")
        expected = f'fixed_right={int(mode == "right")}'
        wait(lambda: expected in (g := geometry()) and 'collapsed=0' in g)
        time.sleep(.3)
        x = evaluate(panel, """(() => {const r = document.querySelector('#file-control').getBoundingClientRect();
            return Math.round(r.left + r.width / 2);})()""")
        browser_before = evaluate(page, 'hits')
        preview_before = evaluate(panel, 'previewHits')
        click(x, 50)
        wait(lambda: evaluate(panel, 'previewHits') == preview_before + 1)
        assert evaluate(page, 'hits') == browser_before
        evaluate(panel, """document.querySelector('#preview').removeAttribute('data-sidebar-right-open'); true""")
        time.sleep(.3)
        click(350 if mode == 'right' else x, 50)
        wait(lambda: evaluate(page, 'hits') == browser_before + 1)
        report['checks'].append(f'{mode}_dock_preview_receives_native_click')


try:
    assert kernel.CreateProcessW(str(chrome), c.create_unicode_buffer(subprocess.list2cmdline(argv)), None, None,
        False, 0x400 | 0x200, block, str(chrome.parent), c.byref(si), c.byref(pi)), c.WinError(c.get_last_error())
    kernel.CloseHandle(pi.hThread)
    wait(targets)
    page = wait(lambda: next((t for t in targets() if t.get('url') == base + '/page'), None))
    verify_startup(page)
    verify_guest_prompts(page)
    command(command='overlay', on=True, url=base + '/overlay')
    panel = wait(lambda: next((t for t in targets() if t.get('url') == base + '/overlay'), None))
    wait(lambda: evaluate(panel, "!!document.querySelector('.GAkraW_root')"))
    initial = wait(lambda: (g if 'collapsed=1' in (g := geometry()) and 'bootstrap=0' in g else None))
    assert measure(initial, 'native_clip')[2] == 280, initial
    report['checks'].append('first_mount_is_sidebar_only')
    evaluate(panel, """(() => {
        const main = document.querySelector('main');
        const getter = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'innerText').get;
        window.bodyReads = 0;
        Object.defineProperty(document.body, 'innerText', {configurable: true, get() {
          bodyReads++;
          return getter.call(this);
        }});
        main.textContent = '聊天中讨论 full access 和确认启用完全权限';
        const row = main.appendChild(document.createElement('article'));
        let count = 0;
        function stream() {
          row.append('This is a reply '.repeat(1000));
          if (++count < 24) requestAnimationFrame(stream);
          else window.streamFinished = true;
        }
        requestAnimationFrame(stream);
        return true;
    })()""")
    wait(lambda: evaluate(panel, 'window.streamFinished'))
    assert evaluate(panel, 'window.bodyReads') == 0
    evaluate(panel, "delete document.body.innerText; true")
    assert 'modal=0' in geometry()
    report['checks'].append('ordinary_chat_text_never_triggers_permission_modal')
    evaluate(panel, "(()=>{const d=document.createElement('div');d.id='permission-dialog-fixture';d.textContent='确认启用完全权限？ 我已了解风险，并愿意继续';Object.assign(d.style,{position:'fixed',left:'40%',top:'40%',width:'420px',height:'180px',zIndex:'2147483647',background:'white',color:'black',display:'block'});document.body.append(d);return true})()")
    modal = wait(lambda: (g if 'modal=1' in (g := geometry()) else None))
    assert measure(modal, 'native_clip')[2] > 280, modal
    evaluate(panel, "document.getElementById('permission-dialog-fixture').remove();true")
    wait(lambda: 'modal=0' in geometry())
    report['checks'].append('permission_dialog_keeps_full_dsh_surface_interactive')
    evaluate(panel, """(()=>{const d=document.createElement('div'); d.setAttribute('role','alertdialog');
        d.id='alert-modal'; d.textContent='Confirmation'; document.body.append(d); return true})()""")
    wait(lambda: 'modal=1' in geometry())
    command(command='overlay', on=False)
    evaluate(panel, """console.info('LAN_OVERLAY_UI:{"action":"dock","conversation_width":360}');true""")
    hidden = wait(lambda: (g if 'docked_right=1' in (g := geometry()) else None))
    assert 'layer=0' in hidden and 'modal=1' in hidden, hidden
    evaluate(panel, """console.info('LAN_OVERLAY_UI:{"action":"undock"}');true""")
    hidden = wait(lambda: (g if 'docked_right=0' in (g := geometry()) else None))
    assert 'layer=0' in hidden and 'modal=1' in hidden, hidden
    command(command='overlay', on=True)
    evaluate(panel, "document.getElementById('alert-modal').remove();true")
    wait(lambda: 'modal=0' in geometry())
    command(command='overlay', mode='rail')
    report['checks'].append('layout_only_updates_preserve_hidden_host_and_open_modal')
    original_page = measure(geometry(), 'page')
    for cycle in range(8):
        command(command='overlay', mode='rail')
        wait(lambda: 'collapsed=1' in geometry())
        # Use the nested icon/text target, as real sidebar clicks do.
        assert evaluate(panel, "(()=>{const b=document.querySelector('nav button span');b.click();return true})()")
        expanded = wait(lambda: (g if 'collapsed=0' in (g := geometry()) else None))
        assert measure(expanded, 'native_clip')[2] > 280, expanded
        assert measure(expanded, 'page') == original_page, expanded
    report['checks'].append('eight_reopens_reveal_native_clip_without_page_reflow')
    command(command='overlay', mode='rail')
    for selector in ('.lan-env-sidebar-toggle', '.lan-env-sidebar-env', '.lan-env-sidebar-account'):
        evaluate(panel, 'document.querySelector(' + json.dumps(selector) + ').click()')
        assert 'collapsed=1' in geometry(), selector
    report['checks'].append('mode_environment_account_switches_leave_clip_collapsed')
    # Compact rail: ensure the same handler measures the actual sidebar width.
    evaluate(panel, "document.querySelector('.mP3x-q_sidebarCol').style.width='56px'")
    wait(lambda: measure(geometry(), 'native_clip')[2] == 56)
    evaluate(panel, "document.querySelector('nav button').click()")
    expanded = wait(lambda: (g if 'collapsed=0' in (g := geometry()) else None))
    assert measure(expanded, 'native_clip')[2] > 280
    assert 'reserved=56' in expanded, expanded
    report['checks'].append('compact_rail_reopens_with_only_56_pixels_reserved')
    # The first CDP target URL can be pending during browser startup.
    fixture_url = base + '/page'
    with Cdp(page['webSocketDebuggerUrl']) as connection:
        navigation = connection.send('Page.navigate', {'url': fixture_url})['result']
        assert not navigation.get('errorText'), navigation
    wait(lambda: evaluate(page, '[location.href, document.readyState]') == [fixture_url, 'complete'])
    verify_preview_routing(page, panel)
    verify_workspace(panel)
    report['passed'] = True
finally:
    release_home.set()
    (OUT / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'report': str(OUT / 'report.json'), **report}, ensure_ascii=True), flush=True)
    if pi.hProcess:
        kernel.TerminateProcess(pi.hProcess, 0)
        kernel.WaitForSingleObject(pi.hProcess, 10000)
        kernel.CloseHandle(pi.hProcess)
    server.shutdown()
    server.server_close()
    user.CloseDesktop(desktop)
