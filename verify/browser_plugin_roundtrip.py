"""Local DSH tool to real Chromium, invoked by test_cursor_native.py on Windows."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import statistics
import subprocess
import threading
import time

from browser_backend import BrowserCdp, LOOPBACK_HTTP
import lan_bridge

ENV = 'cursor-env'
TEXT = 'BlueBean 综合测试 2026'


def run(backend, selected, background, out, source, samples, report):
    assert lan_bridge.DATA_ROOT == out and lan_bridge.PROFILE_DIR == out / 'Profile'
    bridge = lan_bridge.Bridge()
    bridge.backend = backend
    bridge.browser_scopes.set('fixture-chat', [ENV], {ENV})
    state = backend.live_state(max_age=0)
    fast = getattr(backend, 'tab_status_port', None) is not None
    baseline = not hasattr(backend, 'tab_status_port')
    if not baseline:
        assert fast == (state.get('tab_status_version') == 1)
    report['tab_status'] = fast
    assert backend._owned_background_tab(ENV, selected)['selected'] is True
    assert backend._owned_background_tab(ENV, background)['selected'] is False
    assert backend._owned_background_tab('other-env', background) is None
    report['checks'].append('fresh_native_ownership')
    if fast:
        def status(i):
            tab = (background, selected, 'closed')[i % 3]
            result = backend._owned_background_tab(ENV, tab)
            assert (result and result['selected']) is (False, True, None)[i % 3]
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(status, range(120)))
        assert backend.tab_status_port is not None
        invalid = backend._kernel_request(
            {'env': ENV, 'tab_status': background, 'ops': []},
            timeout=2, expected_port=backend.tab_status_port)
        assert invalid['ok'] is False
        report['checks'].extend(['concurrent_exact_status', 'reject_mixed_request'])

    timing = {'list': [], 'ownership': []}

    def trace(fn, key):
        def measured(*args, **kwargs):
            start = time.perf_counter()
            result = fn(*args, **kwargs)
            timing[key].append(1000 * (time.perf_counter() - start))
            return result
        return measured

    backend.live_state = trace(backend.live_state, 'list')
    backend._owned_background_tab = trace(backend._owned_background_tab, 'ownership')
    token = secrets.token_urlsafe(32)
    server = ThreadingHTTPServer(('127.0.0.1', 0), lan_bridge.make_handler(bridge, token))
    entry = out / '.lan-bridge.json'
    entry.write_text(json.dumps({'port': server.server_port, 'token': token}), encoding='utf8')
    threading.Thread(target=server.serve_forever, daemon=True).start()
    clients = {}
    try:
        for page in backend.targets():
            if page['id'] in (selected, background):
                clients[page['id']] = BrowserCdp(page['webSocketDebuggerUrl'])
        assert len(clients) == 2

        def invoke(mode):
            cmd = [os.environ.get('BLUEBEAN_TEST_NODE', 'node'),
                   Path(__file__).with_suffix('.cjs'), source / 'lan_plugin/index.js',
                   selected, background, mode]
            proc = subprocess.run(cmd, capture_output=True, timeout=120,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
            if proc.returncode:
                raise AssertionError(proc.stderr.decode(errors='replace')[-1200:])
            return json.loads(proc.stdout)

        measurements = []
        for i in range(samples + 1):
            clients[background].evaluate("reset('form')")
            timing = {'list': [], 'ownership': []}
            row = invoke('baseline' if baseline else 'background')
            assert clients[background].evaluate('eventsSeen') == [[TEXT, True, True]]
            assert clients[selected].evaluate('eventsSeen') == []
            row.update(lists=len(timing['list']), ownership=len(timing['ownership']),
                       ownership_ms=round(sum(timing['ownership']), 2))
            if fast:
                assert not timing['list'], 'fast checks unexpectedly fell back to the file channel'
            assert row['ownership'] >= 5
            if i:
                measurements.append(row)
        report['form'] = {key: round(statistics.median(row[key] for row in measurements), 2)
                          for key in measurements[0]}
        report['form']['samples_ms'] = [round(row['ms'], 2) for row in measurements]
        report['checks'].append('plugin_http_native_single_submit')
        if not baseline:
            assert TEXT not in lan_bridge.AUDIT_FILE.read_text(encoding='utf8')
            report['checks'].append('audit_redacts_input')
            report['checks'].extend(invoke('checks')['checks'])
            assert clients[selected].evaluate('eventsSeen') == []
            assert clients[background].evaluate('eventsSeen') == [[TEXT, True, True]]
            clients[background].evaluate("reset('form')")
            report['named_ms'] = round(invoke('named')['ms'], 2)
            assert clients[background].evaluate('eventsSeen') == [[TEXT, True, True]]
            report['checks'].append('named_target_single_tool_call')
            report['selected_ms'] = round(invoke('selected')['ms'], 2)
            assert clients[selected].evaluate('eventsSeen') == [[TEXT, True, True]]
            report['checks'].append('selected_form_with_cursor')
            assert not bridge.page_activity('fixture-chat')
        if fast:
            def confirm(tab, selected_state):
                until = time.monotonic() + 4
                while time.monotonic() < until:
                    current = backend._owned_background_tab(ENV, tab)
                    if (current and current['selected']) is selected_state:
                        return
                    time.sleep(.025)
                raise AssertionError('native tab status did not follow activation/closure')

            with LOOPBACK_HTTP.open(f'http://127.0.0.1:{backend.port()}/json/version', timeout=4) as reply:
                endpoint = json.load(reply)['webSocketDebuggerUrl']
            with BrowserCdp(endpoint) as browser:
                browser.send('Target.activateTarget', {'targetId': background})
                confirm(background, True)
                confirm(selected, False)
                browser.send('Target.activateTarget', {'targetId': selected})
                confirm(background, False)
                clients.pop(background).close()
                assert browser.send('Target.closeTarget', {'targetId': background})['result']['success']
                confirm(background, None)
                confirm(selected, True)
            report['checks'].append('native_activation_and_close')
    finally:
        server.shutdown()
        server.server_close()
        entry.unlink(missing_ok=True)
        bridge.backend.close_sessions()
        for client in clients.values():
            client.close()
