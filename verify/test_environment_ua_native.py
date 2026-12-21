"""Windows native UA integration. Run directly with BLUEBEAN_TEST_CHROME set.

Use only local HTTP fixtures and a unique private desktop and disposable profile.
No existing account, profile, relay, browser process or DSH service is involved.
"""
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

if __name__ != '__main__':
    import unittest
    raise unittest.SkipTest('invoke the native test directly on Windows')

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import env_cli
from _env_driver import Cdp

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

token = uuid.uuid4().hex[:12]
out = Path(os.environ.get('BLUEBEAN_TEST_OUT', ROOT / '.work')) / ('environment-ua-' + token)
profile = out / 'Profile'
definitions = profile / 'Default/envs.json'
public_mapping = definitions.with_name('env-accounts-v2.dpapi.json')
definitions.parent.mkdir(parents=True)
chrome = Path(os.environ['BLUEBEAN_TEST_CHROME']).resolve(strict=True)
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
report = {'passed': False, 'checks': []}
requests = {}
desktop_name = 'BlueBeanUA_' + token
desktop = user.CreateDesktopW(desktop_name, None, None, 0, 0x1ff, None)
assert desktop, c.WinError(c.get_last_error())


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        agent = self.headers.get('User-Agent', '')
        requests.setdefault(self.path, []).append(agent)
        content_type = 'text/javascript'
        if self.path.startswith('/dedicated.js'):
            body = 'postMessage(navigator.userAgent)'
        elif self.path.startswith('/shared.js'):
            body = 'onconnect = e => e.ports[0].postMessage(navigator.userAgent)'
        elif self.path.startswith('/service.js'):
            body = '''self.oninstall = () => self.skipWaiting();
self.onmessage = e => e.ports[0].postMessage(navigator.userAgent);'''
        elif self.path.startswith('/echo'):
            content_type = 'text/plain'
            body = agent
        elif self.path.startswith('/redirect'):
            self.send_response(302)
            self.send_header('Location', self.path.replace('/redirect', '/destination'))
            self.end_headers()
            return
        else:
            content_type = 'text/html; charset=utf-8'
            body = '<!doctype html><title>Local UA check</title><body>Test<script>window.sent=' + json.dumps(agent) + '</script>'
        encoded = body.encode()
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(encoded)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(encoded)


server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{server.server_port}'
script = r"""(async () => {
  const run = location.pathname.slice(1);
  const frame = document.createElement('iframe');
  const frameReady = new Promise(resolve => frame.onload = () => resolve(frame.contentWindow.navigator.userAgent));
  frame.src = '/frame?' + run; document.body.append(frame);
  const worker = new Promise((resolve,reject) => {
    const w = new Worker('/dedicated.js?' + run);
    w.onmessage = e => {resolve(e.data); w.terminate()}; w.onerror = reject;
  });
  const shared = new Promise((resolve,reject) => {
    const w = new SharedWorker('/shared.js?' + run);
    w.port.onmessage = e => {resolve(e.data); w.port.close()}; w.onerror = reject;
  });
  const service = (async () => {
    const reg = await navigator.serviceWorker.register('/service.js?' + run, {scope:'/sample-' + run + '/'});
    const w = reg.installing || reg.waiting || reg.active;
    if(w.state !== 'activated')await new Promise(resolve => {
      w.addEventListener('statechange',()=>{if(w.state==='activated')resolve()});
    });
    const channel = new MessageChannel();
    const value = new Promise(resolve=>channel.port1.onmessage=e=>resolve(e.data));
    w.postMessage('',[channel.port2]);
    const result=await value; await reg.unregister();return result;
  })();
  const echo = await (await fetch('/echo?' + run)).text();
  return {document:window.sent,page:navigator.userAgent,iframe:await frameReady,
    fetch:echo,worker:await worker,shared:await shared,service:await service};
})()"""


def wait(fn, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = fn()
            if value:
                return value
        except (OSError, KeyError, ValueError):
            pass
        time.sleep(.08)
    raise TimeoutError('local browser condition was not met')


def command(**payload):
    result = env_cli.send(profile / 'Default', payload, 8)
    assert result.get('ok') or (payload['command'] == 'list' and 'envs' in result), result.get('error')
    return result


def verify(condition, name):
    assert condition, name
    report['checks'].append(name)
    print('OK', name, flush=True)


def evaluate(page, expr):
    with Cdp(page['webSocketDebuggerUrl']) as conn:
        result = conn.send('Runtime.evaluate', {'expression': expr, 'returnByValue': True,
                          'userGesture': True, 'awaitPromise': True}, timeout=15)['result']
        if result.get('exceptionDetails'):
            raise AssertionError(result['exceptionDetails'].get('text'))
        return result['result'].get('value')


def run(iteration, previous=None):
    si, pi = SI(), PI()
    si.cb = c.sizeof(si)
    si.lpDesktop = 'WinSta0\\' + desktop_name
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, LAN_PRODUCT_HOME=str(out), BLUEBEAN_DATA=str(out),
               BLUEBEAN_PROFILE=str(profile), BLUEBEAN_PROFILE_ROOT=str(out))
    block = c.create_unicode_buffer('\0'.join(f'{k}={v}' for k, v in sorted(env.items())) + '\0\0')
    argv = [str(chrome), f'--user-data-dir={profile}', f'--remote-debugging-port={port}',
            '--no-first-run', '--no-default-browser-check', '--disable-background-networking',
            '--disable-component-update', '--disable-features=CalculateNativeWinOcclusion',
            base + '/default' + str(iteration)]
    assert kernel.CreateProcessW(str(chrome), c.create_unicode_buffer(subprocess.list2cmdline(argv)), None, None,
        False, 0x400 | 0x200, block, str(chrome.parent), c.byref(si), c.byref(pi)), c.WinError(c.get_last_error())
    kernel.CloseHandle(pi.hThread)

    def targets(route='/json/list'):
        with opener.open(f'http://127.0.0.1:{port}' + route, timeout=2) as response:
            return json.load(response)

    def page_at(path):
        page = wait(lambda: next((t for t in targets() if t.get('url') == base + path and t['type'] == 'page'), None))
        if path.startswith('/default'):
            with Cdp(page['webSocketDebuggerUrl']) as connection:
                result = connection.send('Page.navigate', {'url': base + path})['result']
                assert not result.get('errorText'), result
        try:
            wait(lambda: evaluate(page, '!!window.sent'), 8)
        except TimeoutError:
            print('Local route status', path, path in requests, evaluate(page,
                  '[location.pathname, document.readyState, document.title.slice(0,64), typeof window.sent]'))
            raise
        return page

    def rows():
        return {r['env_id']: r for r in command(command='list')['envs']}

    try:
        wait(targets)
        if not iteration:
            default = page_at('/default0')
            native_agent = evaluate(default, 'navigator.userAgent')
            verify(' BlueBean/' not in native_agent, 'default partition unchanged')
            verify('Windows NT ' in native_agent and
                   re.search(r' Chrome/\d+(?:\.\d+){3} Safari/537\.36$', native_agent) and
                   ' Version/' not in native_agent,
                   'Windows Chromium supplies the Chrome UA including its compatibility suffix')
            report['native_agent'] = native_agent
            migrated = rows()
            agents = [e['user_agent'] for key, e in migrated.items() if not key.startswith('acct-')]
            verify(len(agents) == len(set(agents)) == 120 and
                   all(re.search(r' BlueBean/[A-F0-9]{32}$', v) for v in agents),
                   '120 legacy environments including duplicate and malformed tokens')
            verify(all(agent.startswith(native_agent + ' BlueBean/') for agent in agents),
                   'all migrated Windows environments use the same Chrome family')
            verify(json.loads(definitions.read_text('utf8'))['preserve'] == 'fixture',
                   'migration retains unknown fields')
            verify(migrated['acct-legacy'].get('ua_parent') == 'legacy-0' and
                   migrated['acct-legacy']['user_agent'] == migrated['legacy-0']['user_agent'],
                   'legacy account partition knows its parent before the bridge starts')
            command(command='activate', env_id='acct-legacy')
            child = page_at('/initial-account')
            verify(evaluate(child, '[window.sent,navigator.userAgent]') == [agents[0]] * 2,
                   'legacy first account request and document use parent UA')
        else:
            verify('legacy-93' not in rows(), 'removed environment stays removed across restart')
            command(command='create', env_id='legacy-93', proxy='direct', display_name='已恢复')
            verify(rows()['legacy-93']['user_agent'] == previous['legacy-93'],
                   'restore uses the existing partition identity')
        for env in ('blue-one', 'blue-two', 'acct-local'):
            command(command='create', env_id=env, display_name='示例' + str(iteration), proxy='direct',
                    fingerprint_seed='intentionally-shared-seed', start_url=base + '/' + env + str(iteration),
                    **({'ua_parent': 'blue-one'} if env == 'acct-local' else {}))
        identity = {env: row['user_agent'] for env, row in rows().items()}
        verify(all(agent.startswith(report['native_agent'] + ' BlueBean/') for agent in identity.values()),
               'new and restored profiles retain the native Chrome UA prefix')
        verify(identity['blue-one'] != identity['blue-two'] and identity['blue-one'] == identity['acct-local'],
               'separate environments, same UA for account child')
        if iteration:
            verify(previous == identity, 'stable across browser restart and rename')
        for env in ('blue-one', 'blue-two', 'acct-local'):
            command(command='activate', env_id=env)
            path = '/' + env + str(iteration)
            if iteration and not any(t['url'] == base + path for t in targets()):
                command(command='newtab', env_id=env, url=base + path)
            page = page_at(path)
            values = evaluate(page, script)
            for file in ('dedicated.js', 'shared.js', 'service.js', 'frame'):
                values[file + ' request'] = requests.get('/' + file + '?' + path[1:], [''])[-1]
            failed = [k for k, v in values.items() if v != identity[env]]
            verify(not failed, 'HTTP, page, fetch, frames and workers ' + env + ' ' + str(iteration) + ' ' + repr(failed))
            if env == 'blue-one':
                command(command='newtab', env_id=env, url=base + '/redirect' + str(iteration))
                extra = page_at('/destination' + str(iteration))
                verify(evaluate(extra, '[window.sent,navigator.userAgent]') == [identity[env]] * 2 and
                       requests['/redirect' + str(iteration)][-1] == identity[env], 'new tab and redirect')
                popup = '/popup-' + str(iteration)
                evaluate(extra, 'void window.open(' + json.dumps(base + popup) + ', "_blank")')
                opened = page_at(popup)
                verify(evaluate(opened, '[window.sent,navigator.userAgent]') == [identity[env]] * 2,
                       'popup inherits environment UA')
                evaluate(opened, 'location.href="/after-' + str(iteration) + '"')
                next_page = page_at('/after-' + str(iteration))
                evaluate(next_page, 'history.back()')
                back = page_at(popup)
                verify(evaluate(back, '[window.sent,navigator.userAgent]') == [identity[env]] * 2,
                       'back navigation retains environment UA')
        if not iteration:
            command(command='delete', env_id='legacy-93')
            verify('legacy-93' not in rows(), 'removal while partition data is retained')
        return identity
    finally:
        try:
            with Cdp(targets('/json/version')['webSocketDebuggerUrl']) as conn:
                conn.send('Browser.close', timeout=3)
        except Exception:
            pass
        if kernel.WaitForSingleObject(pi.hProcess, 12500) != 0:
            kernel.TerminateProcess(pi.hProcess, 0)
            kernel.WaitForSingleObject(pi.hProcess, 5000)
            report['forced_shutdown'] = True
        kernel.CloseHandle(pi.hProcess)


try:
    sample = json.dumps({'version': 2, 'entries': {'legacy-0': {'accounts': [
        {'summary': {'session_env_id': 'acct-legacy'}, 'encrypted': 'test-only'}]}}})
    public_mapping.write_bytes(sample.encode())
    definitions.write_text(json.dumps({'envs': [
        {'env_id': 'legacy-' + str(i), 'proxy': 'direct',
         'ua_token': 'A' * 32 if i < 3 else '\r\ninvalid' if i == 4 else ''} for i in range(120)] +
        [{'env_id': 'acct-legacy', 'proxy': 'direct', 'start_url': base + '/initial-account'}],
        'active': '', 'start_without_environment': True, 'preserve': 'fixture'}), encoding='utf-8')
    agents = run(0)
    run(1, agents)
    verify(public_mapping.read_bytes() == sample.encode(), 'no writes to the account vault')
    verify(not report.get('forced_shutdown'), 'clean shutdown twice')
    report['passed'] = True
finally:
    server.shutdown()
    server.server_close()
    user.CloseDesktop(desktop)
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(out / 'report.json', flush=True)
