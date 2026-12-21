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

    catalog_ready = state.get('tab_catalog_version') == 1 and hasattr(backend, 'tab_catalog')
    report['native_catalog'] = catalog_ready
    if catalog_ready:
        for query in ([], [ENV, ENV], [ENV, ''], [ENV] * 33, 'invalid'):
            assert not backend._kernel_request(
                {'tab_catalog': query}, timeout=2, expected_port=backend.tab_status_port)['ok']
        reply = backend._kernel_request(
            {'tab_catalog': [ENV], 'ops': []}, timeout=2, expected_port=backend.tab_status_port)
        assert reply['ok'] is False
        scoped = backend.tab_catalog(['not-open', ENV])
        assert scoped['not-open'] == [] and set(scoped) == {ENV, 'not-open'}
        report['checks'].append('bounded_read_only_native_catalog')
        burst = int(os.environ.get('BLUEBEAN_TEST_STATUS_BURST', '0'))
        if burst:
            assert 1 <= burst <= 4000
            latencies = []
            started = time.perf_counter()
            for i in range(burst):
                before = time.perf_counter()
                if i % 7:
                    status(i)
                else:
                    rows = backend.tab_catalog([ENV])[ENV]
                    assert [t['target_id'] for t in rows if t['selected']] == [selected]
                    assert any(t['target_id'] == background for t in rows)
                latencies.append(1000 * (time.perf_counter() - before))
            assert backend.tab_status_port and time.monotonic() >= backend._catalog_retry_after
            report['status_burst'] = {'requests': burst, 'seconds': round(time.perf_counter()-started, 3),
                                      'median_ms': round(statistics.median(latencies), 3),
                                      'max_ms': round(max(latencies), 3)}
            report['checks'].append('sustained_ownership_and_selection')

    def check_pages(active, closed=False):
        owner, tabs = bridge._session_pages('fixture-chat', [ENV])[ENV]
        assert owner == ENV
        current = {t['target_id']: t['selected'] for t in tabs}
        assert current[active] and sum(current.values()) == 1
        assert (background in current) != closed
        assert selected in current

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
            # One process runs the warmup and all repetitions. Legacy bridges
            # send every grid cell separately, which can take minutes in total.
            deadline = 120
            if mode.startswith('cells_'):
                deadline = max(deadline, 30 * (1 + cells))
            proc = subprocess.run(cmd, capture_output=True, timeout=deadline,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
            if proc.returncode:
                raise AssertionError(proc.stderr.decode(errors='replace')[-1200:])
            return json.loads(proc.stdout)

        count = int(os.environ.get('BLUEBEAN_TEST_CONTROL_BENCH', '0'))
        if count:
            assert 0 < count <= 150
            check_pages(selected)
            elapsed = []
            for _ in range(count):
                then = time.perf_counter()
                check_pages(selected)
                elapsed.append(round(1000 * (time.perf_counter() - then), 3))
            report['catalog_ms'] = elapsed
            report['ping_ms'] = invoke('ping_bench')['samples']
            assert len(report['ping_ms']) == count
            report['checks'].append('scoped_ping_includes_exact_tabs')
            report['implicit_ms'] = invoke('implicit_bench')['samples']
            assert len(report['implicit_ms']) == count
            if catalog_ready:
                assert not timing['list'], 'catalog fell back to the file channel'
            report['checks'].append('repeated_implicit_target_accuracy')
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
            if os.environ.get('BLUEBEAN_TEST_DSH_IMAGES') == '1':
                report['checks'].extend(invoke('screenshots')['checks'])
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
            if hasattr(lan_bridge, 'BrowserJobs'):
                clients[background].evaluate("reset('form')")
                stopped = invoke('lifecycle')
                report['checks'].extend(stopped['checks'])
                report['cancel_ms'] = round(stopped['stop_ms'], 3)
                assert clients[background].evaluate('eventsSeen') == [['', False, True]]
                assert clients[selected].evaluate('eventsSeen') == [[TEXT, True, True]]
                assert not bridge.page_activity('fixture-chat')
            cells = int(os.environ.get('BLUEBEAN_TEST_CONTROL_FIELDS', 0))
            if cells:
                assert 0 < cells <= 40
                grids = [(60, 6)]
                if os.environ.get('BLUEBEAN_TEST_CONTROL_GRID') == '1':
                    grids.append((100, 16))
                for rows, columns in grids:
                    clients[background].evaluate("""
                      root.innerHTML = Array.from({length:ROWS},(_,i)=>
                        '<article id=r'+i+'>'+Array.from({length:COLS},(_,j)=>
                          '<span class=c'+j+'>'+i+'-'+j+'</span>').join('')+'</article>').join('');
                      void root.offsetHeight
                    """.replace('ROWS', str(rows)).replace('COLS', str(columns)))
                    modes = ['batch'] if hasattr(backend, '_READ_FIELDS_JS') else ['classic']
                    if modes == ['batch'] and os.environ.get('BLUEBEAN_TEST_CONTROL_WINDOWS') == '1':
                        modes.append('classic')
                    for mode in modes:
                        metric = invoke(f'cells_{mode}_{rows}_{columns}')
                        assert len(metric['samples']) == cells and metric['cells'] == rows * columns
                        name = 'extract' if columns == 6 else 'grid'
                        if mode == 'classic' and len(modes) > 1:
                            name += '_windows'
                        report[name] = metric
                        report['checks'].append(f'{mode}_read_{rows * columns}_cells')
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
                check_pages(background)
                browser.send('Target.activateTarget', {'targetId': selected})
                confirm(background, False)
                clients.pop(background).close()
                assert browser.send('Target.closeTarget', {'targetId': background})['result']['success']
                confirm(background, None)
                confirm(selected, True)
                check_pages(selected, closed=True)
            report['checks'].append('native_activation_and_close')
    finally:
        server.shutdown()
        server.server_close()
        entry.unlink(missing_ok=True)
        bridge.backend.close_sessions()
        for client in clients.values():
            client.close()
