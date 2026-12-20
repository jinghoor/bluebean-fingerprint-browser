"""Isolated Chromium integration checks for the extension control channel."""
import json
import secrets
import socket
import struct
import zlib
from types import SimpleNamespace


def prepare(out):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    token = secrets.token_hex(24)
    (out/'.lan-automation-token').write_text(token)
    (out/'.lan-automation-port').write_text(str(port))
    return [f'--lan-automation-port={port}', f'--lan-automation-token={token}']


def fixture(folder):
    folder.mkdir(exist_ok=True)
    manifest = dict(name='BlueBean Addon Demo', version='1.4.0', manifest_version=3,
                    description='BlueBean isolated local extension',
                    icons={'48': 'avatar.png'}, options_page='settings.html',
                    action={'default_popup': 'popup.html'})
    (folder/'manifest.json').write_text(json.dumps(manifest))
    (folder/'settings.html').write_text('<title>Local settings</title><p>Options ready</p>')
    (folder/'popup.html').write_text('<title>Addon popup</title><p>Popup ready</p>')

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    icon = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 48, 48, 8, 2, 0, 0, 0))
    icon += chunk(b'IDAT', zlib.compress((b'\0' + b'\x3a\x61\xe9' * 48) * 48)) + chunk(b'IEND', b'')
    (folder/'avatar.png').write_bytes(icon)


def verify_tool(t, bridge):
    from http.server import ThreadingHTTPServer
    from pathlib import Path
    import os
    import subprocess
    import threading
    import lan_bridge
    product = Path(lan_bridge.__file__).resolve().parent
    script = Path(__file__).with_name('addon_native_tool.cjs')
    node = product/'dsh/resources/runtime/primary-runtime/dependencies/node/bin/node.exe'
    if not node.is_file():
        node = Path(os.environ['BLUEBEAN_TEST_NODE'])
    folder = t.out/'ToolFixture'
    fixture(folder)
    token = secrets.token_hex(24)
    record = t.out/'.lan-bridge.json'
    marker = t.out/'.test-addon-profile'
    assert not record.exists() and not marker.exists()
    with ThreadingHTTPServer(('127.0.0.1', 0), lan_bridge.make_handler(bridge, token)) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            marker.touch(exist_ok=False)
            record.write_text(json.dumps(dict(port=httpd.server_port, token=token)), encoding='utf8')
            completed = subprocess.run([node, script, product/'lan_plugin/index.js', folder],
                capture_output=True, encoding='utf-8', timeout=75, env=dict(os.environ, BLUEBEAN_DATA=str(t.out)),
                creationflags=subprocess.CREATE_NO_WINDOW)
            assert completed.returncode == 0, completed.stderr[-300:]
            assert 'requests with the actual registered DSH tool' in completed.stdout, completed.stdout
            print(completed.stdout.strip(), flush=True)
        finally:
            httpd.shutdown()
            thread.join(3)
            record.unlink(missing_ok=True)
            marker.unlink(missing_ok=True)


def run(t):
    from browser_backend import BrowserBackend
    from environment_addons import AddonBroker

    def passed(check):
        t.checks[check] = True
        print('ok', check, flush=True)

    backend = BrowserBackend.__new__(BrowserBackend)
    assert backend.KERNEL_PORT_FILE.parent == t.out
    scopes = SimpleNamespace(get=lambda session: {'env_ids': ['alpha', 'beta'] if session == 'allowed' else []})
    broker = AddonBroker(SimpleNamespace(backend=backend, browser_scopes=scopes,
                                         _session_environment=lambda session, env: env), t.out)
    def send(action, *, expected=True, **kw):
        reply = broker.dispatch(dict(op='browser', action=action, **kw))
        assert reply['ok'] == expected, (action, reply)
        return reply

    def page_at(url):
        return next((v for v in t.targets() if v['url'] == url), None)

    t.activate('alpha')
    state = send('list')
    assert state['can_developer'] and state['can_install'] and len(state['envs']) >= 2
    send('manager')
    page = t.wait(lambda: page_at('chrome://extensions/'))
    def ui(code):
        return t.evaluate(page, """(() => {
          const root = document.querySelector('extensions-manager')?.shadowRoot;
          const dev = root?.querySelector('extensions-toolbar')?.shadowRoot?.querySelector('#devMode');
          const cards = root?.querySelector('extensions-item-list')?.shadowRoot?.querySelectorAll('extensions-item');
          const item = [...(cards || [])].find(i=>i.data?.name==='BlueBean Addon Demo');
          const card = item?.shadowRoot;
          const scope = card?.querySelector('.bluebean-scope');
          const toggle = card?.querySelector('#enableToggle');
          const dlg = document.getElementById('bluebean-scope-dialog');
          """ + code + "})()")

    t.wait(lambda: ui("return !!dev"))
    if state['developer']:
        send('developer', enabled=False, previous=True)
    t.wait(lambda: ui('return !dev.checked'))
    folder = t.out/'BrowserTest'
    fixture(folder)
    args = dict(kind='browser', path=str(folder))
    def install():
        preview = broker.dispatch(dict(op='prepare-install', **args))
        assert preview['ok'], preview
        return broker.dispatch(dict(op='install', revision=preview['revision'], **args))
    assert install()['error_code'] == 'developer_mode_required'
    send('developer', enabled=True, previous=False)
    t.wait(lambda: ui('return dev.checked'))
    ui('dev.click()')
    t.wait(lambda: not send('list')['developer'])
    assert send('developer', enabled=False, previous=True, expected=False)['error_code'] == 'stale'
    ui('dev.click()')
    t.wait(lambda: send('list')['developer'])
    passed('developer_mode_two_way_and_rejects_stale_change')
    result = install()
    assert result['ok'], result
    item_id = result['id']
    def item():
        return next((r for r in send('list')['items'] if r['id'] == item_id), None)
    before = item()
    assert before['enabled'] and before['options'] and before['popup'] and before['has_icon']
    assert before['version'] == '1.4.0' and before['env_ids'] is None
    t.wait(lambda: ui('return !!toggle && !!scope'))
    assert send('icon', id=item_id, updated=before['updated'])['icon'].startswith('data:image/png;base64,')
    assert install()['error_code'] == 'already_installed'
    passed('approved_unpacked_install_avatar_and_duplicate_protection')
    send('disable', id=item_id, previous=before)
    t.wait(lambda: ui('return toggle && !toggle.checked'))
    assert not item()['enabled']
    assert send('uninstall', id=item_id, previous=before, expected=False)['error_code'] == 'stale'
    ui('toggle.click()')
    t.wait(lambda: item()['enabled'])
    passed('toggle_both_directions_and_stale_uninstall')
    send('scope', id=item_id, previous=item(), env_ids=['alpha'])
    t.wait(lambda: ui("return scope && scope.textContent!=='全部环境'"))
    ui('scope.click()')
    t.wait(lambda: ui('return !!dlg?.open'))
    assert ui("""return dlg.querySelector('input[value="alpha"]').checked""")
    ui("dlg.querySelector('.options button:first-child').click();dlg.querySelector('.save').click()")
    t.wait(lambda: item()['env_ids'] is None)
    send('scope', id=item_id, previous=item(), env_ids=['not-real'], expected=False)
    assert item()['env_ids'] is None
    send('scope', id=item_id, previous=item(), env_ids=['alpha'])
    passed('range_sync_both_directions_and_invalid_selection')
    send('details', id=item_id)
    t.wait(lambda: page_at('chrome://extensions/?id=' + item_id))
    send('options', id=item_id)
    settings = t.wait(lambda: page_at('chrome-extension://' + item_id + '/settings.html'))
    t.wait(lambda: t.evaluate(settings, 'document.body?.textContent.includes("Options ready")'))
    passed('native_details_and_options_open_without_redirect')
    for env in ['beta', 'alpha']:
        t.activate(env)
        url = t.home.rsplit('/', 1)[0] + '/fixture/popup-' + env
        assert t.command({'command': 'newtab', 'env_id': env, 'url': url}).get('ok')
        target = t.wait(lambda: page_at(url))
        t.wait(lambda: t.evaluate(target, 'document.readyState==="complete"'))
        valid = dict(id=item_id, env_id=env)
        assert send('popup', session_id='denied', expected=False, **valid)['error_code'] == 'DENIED'
        if env == 'beta':
            assert send('popup', session_id='allowed', expected=False, **valid)['error_code'] == 'active_environment_required'
        else:
            send('popup', session_id='allowed', **valid)
    passed('toolbar_popup_checks_session_and_actual_active_environment')
    send('disable', id=item_id, previous=item())
    t.restart()
    assert not item()['enabled'] and item()['env_ids'] == ['alpha'] and send('list')['developer']
    send('enable', id=item_id, previous=item())
    assert item()['enabled']
    send('uninstall', id=item_id, previous=item())
    assert item() is None
    send('developer', enabled=False, previous=True)
    t.restart()
    assert item() is None and not send('list')['developer']
    passed('restart_preserves_state_and_uninstall')
    verify_tool(t, broker.bridge)
    passed('real_dsh_tool_to_browser_with_fixture_confirmations')
