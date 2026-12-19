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


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = fixture if self.path == '/overlay' else b'<html><body style="background:#c7f5dc">Browsing page</body></html>'
        self.send_response(200)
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


def verify_preview_routing(page, panel):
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

    def click(x, y):
        host_x, host_y, _, _ = measure(geometry(), 'host')
        x, y = round((host_x + x) * scale), round((host_y + y) * scale)
        packed = (x & 0xffff) | ((y & 0xffff) << 16)
        for message, flags in ((0x0200, 0), (0x0201, 1), (0x0202, 0)):
            assert user.PostMessageW(hwnd, message, flags, packed)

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
    command(command='overlay', on=True, url=base + '/overlay')
    panel = wait(lambda: next((t for t in targets() if t.get('url') == base + '/overlay'), None))
    wait(lambda: evaluate(panel, "!!document.querySelector('.GAkraW_root')"))
    initial = wait(lambda: (g if 'collapsed=1' in (g := geometry()) and 'bootstrap=0' in g else None))
    assert measure(initial, 'native_clip')[2] == 280, initial
    report['checks'].append('first_mount_is_sidebar_only')
    evaluate(panel, "(()=>{const d=document.createElement('div');d.id='permission-dialog-fixture';d.textContent='确认启用完全权限？ 我已了解风险，并愿意继续';Object.assign(d.style,{position:'fixed',left:'40%',top:'40%',width:'420px',height:'180px',zIndex:'2147483647',background:'white',color:'black',display:'block'});document.body.append(d);return true})()")
    modal = wait(lambda: (g if 'modal=1' in (g := geometry()) else None))
    assert measure(modal, 'native_clip')[2] > 280, modal
    evaluate(panel, "document.getElementById('permission-dialog-fixture').remove();true")
    wait(lambda: 'modal=0' in geometry())
    report['checks'].append('permission_dialog_keeps_full_dsh_surface_interactive')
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
    report['passed'] = True
finally:
    (OUT / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'report': str(OUT / 'report.json'), **report}, ensure_ascii=True), flush=True)
    if pi.hProcess:
        kernel.TerminateProcess(pi.hProcess, 0)
        kernel.WaitForSingleObject(pi.hProcess, 10000)
        kernel.CloseHandle(pi.hProcess)
    server.shutdown()
    server.server_close()
    user.CloseDesktop(desktop)
