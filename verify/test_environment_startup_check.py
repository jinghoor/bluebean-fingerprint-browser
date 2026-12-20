"""Network policy and capability checks; all state lives in disposable profiles."""
import copy
import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from env_startup_check import network_check, StartupChecks, make_server, SITES, SITE_FALLBACKS, EXIT_SOURCES, EXIT_FALLBACKS, exit_result
from env_management import definition, validate_definition, ManagementError

KEY = 'a' * 32
PROBE_COUNT = len(SITES) + len(EXIT_SOURCES)


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='bluebean-startup-check-')
        self.row = {'ok': True, 'env_id': 'test-env', 'display_name': '测试环境', 'proxy': 'socks5://127.0.0.1:10101',
                    'expected_exit_ip': '203.0.113.1', 'ip_mode': 'static'}
        self.calls = []
        self.commands = []
        self.checks = StartupChecks(self.temp.name, self.command, self.probe)

    def tearDown(self):
        self.temp.cleanup()

    def command(self, payload):
        self.commands.append(copy.deepcopy(payload))
        if payload.get('key') != KEY or payload.get('env_id') != 'test-env':
            return {'ok': False, 'error': 'expired'}
        if payload.get('recheck'):
            self.row['unlocked'] = False
        if payload['action'] == 'unlock':
            self.row['unlocked'] = True
            if payload['decision'] == 'dynamic':
                self.row['ip_mode'] = 'dynamic'
            if payload['decision'] == 'baseline':
                self.row['expected_exit_ip'] = payload['exit_ip']
        return copy.deepcopy(self.row)

    def probe(self, proxy, url):
        self.calls.append((proxy, url))
        return {'ok': True, 'status': 200, 'latency_ms': 23,
                'body': json.dumps({'ip': '203.0.113.1', 'country': 'US', 'city': 'Test City', 'timezone': 'America/New_York'})}

    def start(self):
        self.checks.start('test-env', KEY)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            row = self.checks.status('test-env', KEY)
            if row['status'] != 'checking' and not row.get('checking_network') and (not row.get('allowed') or row.get('unlocked')):
                return row
            time.sleep(.01)
        self.fail('startup check timed out')

    def test_matching_exit_unlocks(self):
        result = self.start()
        self.assertEqual(result['status'], 'matched')
        self.assertTrue(result['unlocked'])
        self.assertEqual(len(self.calls), PROBE_COUNT)
        self.assertTrue((Path(self.temp.name) / 'env-check/test-env.json').exists())

    def test_system_mode_still_checks_exit_and_websites(self):
        self.row['proxy'] = 'system'
        result = self.start()
        self.assertEqual(result['status'], 'matched')
        self.assertTrue(result['unlocked'])
        self.assertEqual(len(self.calls), PROBE_COUNT)
        self.assertTrue(all(proxy == 'system' for proxy, _ in self.calls))

    def test_system_probe_uses_windows_settings_transport(self):
        from unittest.mock import patch
        from env_startup_check import probe_url
        with patch('env_startup_check.probe_system_url', return_value={'ok':True}) as probe:
            self.assertTrue(probe_url('system','https://ipinfo.io/json')['ok'])
            probe.assert_called_once_with('https://ipinfo.io/json')

    def test_windows_system_transport_local_http(self):
        import os
        if os.name != 'nt':
            self.skipTest('Windows Internet Settings transport')
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from env_startup_check import probe_system_url
        class Local(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                body=b'{"ip":"203.0.113.1"}'
                self.send_response(200)
                self.send_header('Content-Length',str(len(body)))
                self.end_headers();self.wfile.write(body)
        server=ThreadingHTTPServer(('127.0.0.1',0),Local)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            result=probe_system_url(f'http://127.0.0.1:{server.server_port}/exit')
            self.assertTrue(result['ok'],result)
            self.assertEqual(json.loads(result['body'])['ip'],'203.0.113.1')
            self.assertGreaterEqual(result['latency_ms'],0)
        finally:
            server.shutdown();server.server_close()

    def test_direct_displays_exit_without_static_ip_comparison(self):
        self.row['proxy'] = 'direct'
        result = self.start()
        self.assertEqual(result['status'], 'direct')
        self.assertTrue(result['unlocked'])
        self.assertEqual(result['exit_ip'],'203.0.113.1')
        self.assertEqual(len(self.calls),PROBE_COUNT)
        self.assertTrue(all(proxy=='direct' for proxy,_ in self.calls))

    def test_mainland_exit_survives_foreign_lookup_failure_and_site_restrictions(self):
        def domestic(proxy,url):
            self.calls.append((proxy,url))
            if url=='https://myip.ipip.net/':
                return {'ok':True,'body':'当前IP：180.101.49.12 来自于：中国 江苏 南京 电信','latency_ms':16}
            if 'baidu.com' in url:return {'ok':True,'reachable':True,'status':200,'latency_ms':12}
            if 'bilibili.com' in url:return {'ok':False,'reachable':True,'status':412,'latency_ms':21}
            return {'ok':False,'reachable':False,'status':0}
        row=network_check({**self.row,'expected_exit_ip':'180.101.49.12'},domestic)
        self.assertEqual(row['exit_ip'],'180.101.49.12');self.assertEqual(row['status'],'matched')
        self.assertTrue(row['allowed']);self.assertEqual(row['ip_source'],'IPIP')
        self.assertTrue(row['probes']['百度']['ok']);self.assertEqual(row['probes']['哔哩哔哩']['status'],412)
        self.assertEqual(set(row['probes']),{name for name,_ in SITES})
        self.assertTrue(all(proxy==self.row['proxy'] for proxy,_ in self.calls))
    def test_plain_domestic_fallback_and_ipv6_preserve_real_address_without_fake_geo(self):
        for address in ('180.101.49.12','2001:4860:4860::8888'):
            calls=[]
            def probe(proxy,url):
                calls.append((proxy,url))
                return {'ok':True,'body':address,'latency_ms':14} if url=='https://ip.3322.net/' else {'ok':False}
            row=network_check({**self.row,'expected_exit_ip':address},probe)
            self.assertEqual(row['exit_ip'],address);self.assertEqual(row['status'],'matched')
            self.assertEqual(row['ip_source'],'3322');self.assertNotIn('country',row['geo'])
            self.assertEqual(len(calls),PROBE_COUNT+len(EXIT_FALLBACKS))
            self.assertTrue(all(proxy==self.row['proxy'] for proxy,_ in calls))
    def test_ip_lookup_failure_is_not_reported_as_network_offline(self):
        def probe(proxy,url):
            return {'ok':True,'reachable':True,'status':200} if 'baidu.com' in url else {'ok':False,'status':0}
        row=network_check(self.row,probe)
        self.assertEqual(row['network_status'],'online');self.assertEqual(row['ip_error'],'ip_lookup_failed')
        self.assertIn('网络已连通',row['error']);self.assertFalse(row['allowed']);self.assertEqual(row['exit_ip'],'')
        direct=network_check({**self.row,'proxy':'direct'},probe)
        self.assertTrue(direct['allowed']);self.assertEqual(direct['status'],'direct')
        self.assertIn('网络已连通',direct['warning'])
    def test_ip_service_restriction_is_not_reported_as_network_offline(self):
        def probe(proxy,url):
            if url == EXIT_SOURCES[0][1]:
                return {'ok':False,'reachable':True,'status':403,'body':'access denied'}
            return {'ok':False,'reachable':False,'status':0}
        row=network_check(self.row,probe)
        self.assertEqual(row['exit_ip'],'')
        self.assertEqual(row['network_status'],'online')
        self.assertEqual(row['ip_error'],'ip_lookup_failed')
        self.assertFalse(row['allowed'])
    def test_cold_site_connections_recover_once_on_the_same_route(self):
        from collections import Counter
        calls=Counter();partials=[]
        def cold(proxy,url):
            self.assertEqual(proxy,self.row['proxy']);calls[url]+=1
            if url in dict(SITES).values():
                if url==dict(SITES)['哔哩哔哩']:
                    return {'ok':False,'reachable':True,'status':412,'latency_ms':21}
                if calls[url]==1:
                    return {'ok':False,'reachable':False,'status':0,'error':'ConnectTimeout','latency_ms':3001}
            return self.probe(proxy,url)
        result=network_check(self.row,cold,partials.append)
        self.assertEqual(result['status'],'matched')
        self.assertEqual(result['exit_ip'],'203.0.113.1')
        for name,url in SITES:
            if name=='哔哩哔哩':
                self.assertEqual(calls[url],1);self.assertEqual(result['probes'][name]['status'],412)
            else:
                self.assertEqual(calls[url],2);self.assertTrue(result['probes'][name]['recovered'])
                self.assertEqual(result['probes'][name]['first_error'],'ConnectTimeout')
                self.assertEqual(result['probes'][name]['first_latency_ms'],3001)
                self.assertEqual(result['probes'][name]['latency_ms'],23)
        self.assertTrue(any(any(p.get('retrying') for p in r['probes'].values()) for r in partials))
        self.assertFalse(any(p.get('retrying') for p in result['probes'].values()))
        for _,url in EXIT_SOURCES:self.assertEqual(calls[url],1)
        for _,url in EXIT_FALLBACKS:self.assertEqual(calls[url],0)
    def test_persistent_transient_failure_stops_after_one_recheck(self):
        from collections import Counter
        calls=Counter()
        def failed(proxy,url):
            calls[url]+=1
            if url==SITES[0][1]:return {'ok':False,'status':0,'error':'ProxyError','latency_ms':30}
            return self.probe(proxy,url)
        result=network_check(self.row,failed)
        self.assertEqual(calls[SITES[0][1]],2)
        self.assertFalse(result['probes'][SITES[0][0]]['ok'])
        self.assertFalse(result['probes'][SITES[0][0]]['recovered'])
        self.assertEqual(result['probes'][SITES[0][0]]['attempts'],2)
        self.assertTrue(result['allowed'])
        for _,url in SITES[1:]:self.assertEqual(calls[url],1)
    def test_http_restrictions_and_certificate_errors_are_not_retried(self):
        from collections import Counter
        for failure in ({'ok':False,'reachable':True,'status':412},
                        {'ok':False,'reachable':True,'status':403},
                        {'ok':False,'reachable':True,'status':429},
                        {'ok':False,'reachable':False,'status':0,'error':'SSLError'}):
            calls=Counter()
            def restricted(proxy,url):
                calls[url]+=1
                return failure if url==SITES[0][1] else self.probe(proxy,url)
            network_check(self.row,restricted)
            self.assertEqual(calls[SITES[0][1]],1)
    def test_facebook_tls_failure_uses_mobile_endpoint_on_same_route(self):
        primary = dict(SITES)['Facebook']
        fallback = SITE_FALLBACKS['Facebook']

        def probe(proxy, url):
            if url in (primary, fallback):
                self.assertEqual(proxy, self.row['proxy'])
                if url == primary:
                    return {'ok': False, 'reachable': False, 'status': 0, 'error': 'SSLError'}
                return {'ok': True, 'reachable': True, 'status': 200}
            return self.probe(proxy, url)

        facebook = network_check(self.row, probe)['probes']['Facebook']
        self.assertTrue(facebook['recovered'])
        self.assertEqual(facebook['first_error'], 'SSLError')
        self.assertEqual(facebook['probe_host'], 'm.facebook.com')

    def test_unreachable_route_does_not_double_every_website_request(self):
        calls=[]
        def offline(proxy,url):
            calls.append((proxy,url))
            return {'ok':False,'status':0,'reachable':False,'error':'ConnectTimeout'}
        result=network_check(self.row,offline)
        self.assertEqual(result['ip_error'],'network_unreachable')
        self.assertEqual(len(calls),PROBE_COUNT+len(EXIT_FALLBACKS))
    def test_real_http_first_connection_reset_recovers_without_manual_refresh(self):
        import socket
        from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
        from unittest.mock import patch
        from env_startup_check import probe_url
        calls={};lock=threading.Lock()
        class Endpoint(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                with lock:
                    calls[self.path]=calls.get(self.path,0)+1;attempt=calls[self.path]
                if self.path=='/site' and attempt==1:
                    self.close_connection=True
                    self.connection.shutdown(socket.SHUT_RDWR);self.connection.close();return
                body=json.dumps({'ip':'203.0.113.1'}).encode() if self.path=='/ip' else b'User-agent: *'
                self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        server=ThreadingHTTPServer(('127.0.0.1',0),Endpoint)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        base=f'http://127.0.0.1:{server.server_port}'
        try:
            with patch('env_startup_check.SITES',[('Google',base+'/site')]),patch('env_startup_check.EXIT_SOURCES',[('local',base+'/ip')]):
                result=network_check({**self.row,'proxy':'direct'},probe_url)
            self.assertEqual(result['exit_ip'],'203.0.113.1')
            self.assertTrue(result['probes']['Google']['ok'])
            self.assertTrue(result['probes']['Google']['recovered'])
            self.assertEqual(calls,{'/site':2,'/ip':1})
        finally:server.shutdown();server.server_close()
    def test_all_probes_unreachable_never_invent_an_address(self):
        row=network_check(self.row,lambda proxy,url:{'ok':False,'status':0})
        self.assertEqual(row['exit_ip'],'');self.assertEqual(row['ip_error'],'network_unreachable')
        self.assertEqual(row['network_status'],'unreachable');self.assertFalse(row['allowed'])
    def test_exit_parser_rejects_error_pages_and_malformed_payloads(self):
        for body in ('<html>IP 180.101.49.12 blocked</html>','{"ip":"invalid"}','[]','null','429 Too Many Requests'):
            self.assertIsNone(exit_result({'ok':True,'body':body}))
        self.assertIsNone(exit_result({'ok':False,'body':'180.101.49.12'}))
        self.assertEqual(exit_result({'ok':True,'body':'180.101.49.12\n'})['ip'],'180.101.49.12')
    def test_direct_is_unlocked_before_slow_informational_probes_complete(self):
        self.row['proxy']='direct';release=threading.Event()
        self.checks.probe=lambda proxy,url:(release.wait(2),self.probe(proxy,url))[1]
        try:
            self.checks.start('test-env',KEY)
            deadline=time.monotonic()+1
            while time.monotonic()<deadline and not self.row.get('unlocked'):time.sleep(.01)
            row=self.checks.status('test-env',KEY)
            self.assertTrue(row['unlocked']);self.assertTrue(row['checking_network'])
        finally:release.set()
        row=self.start();self.assertEqual(row['exit_ip'],'203.0.113.1')
    def test_valid_exit_is_published_before_slow_website_finishes(self):
        release=threading.Event();partials=[]
        def probe(proxy,url):
            if 'baidu.com' in url:release.wait(2)
            return self.probe(proxy,url)
        worker=threading.Thread(target=lambda:network_check(self.row,probe,partials.append));worker.start()
        try:
            deadline=time.monotonic()+1
            while time.monotonic()<deadline and not any(p.get('exit_ip') for p in partials):time.sleep(.01)
            self.assertTrue(any(p.get('exit_ip')=='203.0.113.1' for p in partials));self.assertTrue(worker.is_alive())
        finally:release.set();worker.join()
    def test_direct_transport_does_not_use_proxy_environment(self):
        from unittest.mock import patch,MagicMock
        from env_startup_check import probe_url
        session=MagicMock();session.__enter__.return_value=session
        session.get.return_value.status_code=200;session.get.return_value.text='180.101.49.12'
        with patch('requests.Session',return_value=session):
            self.assertTrue(probe_url('direct','https://ip.3322.net/')['ok'])
        self.assertFalse(session.trust_env);self.assertEqual(session.proxies,{})

    def test_changed_runtime_proxy_requires_restart_without_probing(self):
        self.row['restart_required'] = True
        result = self.start()
        self.assertEqual(result['status'], 'restart_required')
        self.assertIn('重启此环境', result['error'])
        self.assertEqual(self.calls, [])

        self.checks.decide('test-env', KEY, 'restart')
        self.assertEqual(self.commands[-1], {'command':'startup-check', 'env_id':'test-env',
                                            'key':KEY, 'action':'restart'})
        self.row['restarting'] = True
        self.assertEqual(self.checks.start('test-env', KEY, force=True)['status'], 'restarting')
        self.assertEqual(self.calls, [])

    def test_restarting_environment_cannot_reuse_previously_unlocked_result(self):
        result = self.start()
        self.assertTrue(result['unlocked'])
        self.row['restarting'] = True
        status = self.checks.status('test-env', KEY)
        self.assertEqual(status['status'], 'restarting')
        self.assertFalse(status.get('unlocked', False))
        previous_commands = list(self.commands)
        with self.assertRaisesRegex(ValueError, '完成环境重启'):
            self.checks.decide('test-env', KEY, 'pass', result['receipt'])
        self.assertEqual([command for command in self.commands[len(previous_commands):]
                          if command['action'] == 'unlock'], [])

    def test_real_http_proxy_transport_and_latency(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from env_startup_check import probe_url
        requested = []
        class Proxy(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                requested.append(self.path)
                body = b'{"ip":"203.0.113.1"}'
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers();self.wfile.write(body)
        proxy = ThreadingHTTPServer(('127.0.0.1', 0), Proxy)
        thread = threading.Thread(target=proxy.serve_forever, daemon=True);thread.start()
        try:
            result = probe_url(f'http://127.0.0.1:{proxy.server_port}', 'http://destination.invalid/exit')
            self.assertTrue(result['ok'])
            self.assertTrue(result['reachable'])
            self.assertIsInstance(result['latency_ms'], int)
            self.assertEqual(requested, ['http://destination.invalid/exit'])
        finally:
            proxy.shutdown();proxy.server_close();thread.join()

    def test_mismatch_remains_locked(self):
        self.row['expected_exit_ip'] = '203.0.113.2'
        result = self.start()
        self.assertEqual(result['status'], 'mismatch')
        self.assertFalse(result.get('unlocked', False))
        self.assertFalse(any(c['action'] == 'unlock' for c in self.commands))

    def test_continue_once_keeps_saved_ip(self):
        self.row['expected_exit_ip'] = '203.0.113.2'
        result = self.start()
        self.checks.decide('test-env', KEY, 'continue_once', result['receipt'])
        self.assertEqual(self.row['expected_exit_ip'], '203.0.113.2')
        self.assertEqual(self.row['ip_mode'], 'static')

    def test_dynamic_persists_without_overwriting_original_ip(self):
        self.row['expected_exit_ip'] = '203.0.113.2'
        result = self.start()
        self.checks.decide('test-env', KEY, 'dynamic', result['receipt'])
        self.assertEqual(self.row['ip_mode'], 'dynamic')
        self.assertEqual(self.row['expected_exit_ip'], '203.0.113.2')
        self.assertTrue(self.checks.status('test-env', KEY)['unlocked'])

    def test_dynamic_exit_changes_do_not_warn(self):
        self.row.update(ip_mode='dynamic', expected_exit_ip='203.0.113.2')
        result = self.start()
        self.assertEqual(result['status'], 'dynamic')
        self.assertTrue(result['unlocked'])
        self.assertEqual(len(self.calls), PROBE_COUNT)

    def test_no_baseline_requires_explicit_save(self):
        self.row['expected_exit_ip'] = ''
        result = self.start()
        self.assertEqual(result['status'], 'unrecorded')
        with self.assertRaises(ValueError):
            self.checks.decide('test-env', KEY, 'pass', result['receipt'])
        self.checks.decide('test-env', KEY, 'baseline', result['receipt'])
        self.assertEqual(self.row['expected_exit_ip'], '203.0.113.1')

    def test_unknown_exit_never_passes(self):
        self.checks.probe = lambda proxy, url: {'ok': False, 'status': 0}
        result = self.start()
        self.assertEqual(result['status'], 'error')
        with self.assertRaises(ValueError):
            self.checks.decide('test-env', KEY, 'dynamic', result['receipt'])

    def test_site_failures_do_not_misreport_proxy_failure(self):
        result = network_check(self.row, lambda p, u: self.probe(p, u) if 'ipinfo' in u else {'ok': False, 'status': 403, 'latency_ms': 19})
        self.assertEqual(result['status'], 'matched')
        self.assertTrue(result['allowed'])
        self.assertTrue(all(not p['ok'] for p in result['probes'].values()))

    def test_invalid_ip_fallback(self):
        result = network_check(self.row, lambda p, u: {'ok': True, 'body': json.dumps({'ip': 'invalid'})} if 'ipinfo' in u else self.probe(p, u))
        self.assertEqual(result['status'], 'matched')

    def test_canonical_ipv6_comparison(self):
        self.row['expected_exit_ip'] = '2001:0db8:0000::1'
        result = network_check(self.row, lambda p, u: {'ok': True, 'body': '{"ip":"2001:db8::1"}', 'status': 200})
        self.assertEqual(result['status'], 'matched')

    def test_stale_configuration_cannot_unlock(self):
        self.row['expected_exit_ip'] = '203.0.113.2'
        result = self.start()
        self.row['proxy'] = 'http://127.0.0.1:8081'
        with self.assertRaises(ValueError):
            self.checks.decide('test-env', KEY, 'continue_once', result['receipt'])
        self.assertEqual(self.checks.status('test-env', KEY)['status'], 'stale')

    def test_wrong_capability_receipt_and_environment_rejected(self):
        with self.assertRaises(ValueError):
            self.checks.start('test-env', 'b' * 32)
        with self.assertRaises(ValueError):
            self.checks.start('../escape', KEY)
        self.row['expected_exit_ip'] = '203.0.113.2'
        self.start()
        with self.assertRaises(ValueError):
            self.checks.decide('test-env', KEY, 'continue_once', 'forged')
        with self.assertRaises(ValueError):
            self.checks.decide('test-env', KEY, 'baseline', self.checks.status('test-env', KEY)['receipt'])

    def test_close_does_not_require_successful_probe(self):
        self.checks.decide('test-env', KEY, 'close')
        self.assertEqual(self.commands[-1]['action'], 'close')
        self.assertEqual(self.calls, [])

    def test_concurrent_requests_share_one_check(self):
        released = threading.Event()
        self.checks.probe = lambda p, u: (released.wait(2), self.probe(p, u))[1]
        first = self.checks.start('test-env', KEY)
        second = self.checks.start('test-env', KEY)
        self.assertEqual(first['receipt'], second['receipt'])
        released.set()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and self.checks.status('test-env', KEY).get('checking_network'):
            time.sleep(.01)
        self.assertEqual(len(self.calls), PROBE_COUNT)

    def test_http_rejects_cross_origin_and_unscoped_page(self):
        server = make_server(self.temp.name, command=self.command, probe=self.probe)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            connection = http.client.HTTPConnection('127.0.0.1', server.server_port)
            connection.request('POST', '/decision', '{}', {'Origin': 'https://untrusted.example', 'Content-Type': 'application/json'})
            response = connection.getresponse();response.read()
            self.assertEqual(response.status, 403)
            connection.request('GET', '/?env=test-env&key=' + 'b' * 32)
            response = connection.getresponse();response.read()
            self.assertEqual(response.status, 409)
            connection.request('GET', '/?env=test-env&key=' + KEY)
            response = connection.getresponse();body = response.read()
            self.assertEqual(response.status, 200)
            self.assertIn(b'frame-ancestors', response.getheader('Content-Security-Policy').encode())
            self.assertIn(b'account-list', body)
            self.assertNotIn('打开环境主页'.encode(), body)
            connection.request('GET', '/client.js')
            response = connection.getresponse();script = response.read()
            self.assertEqual(response.status, 200)
            self.assertIn('接受本次风险'.encode(), script)
            self.assertIn('text/javascript', response.getheader('Content-Type'))
            connection.close()
        finally:
            server.shutdown();server.server_close();thread.join()

    def test_ip_metadata_is_parsed_and_never_mixed_between_exits(self):
        def probe(proxy, url):
            if url == EXIT_SOURCES[0][1]:
                data = {'ip':'203.0.113.1', 'org':'AS64500 Example Network',
                        'loc':'37.7749,-122.4194', 'postal':'94103', 'timezone':'America/Los_Angeles'}
                return {'ok':True, 'body':json.dumps(data), 'latency_ms':26}
            return {'ok':True, 'body':'当前IP：203.0.113.2 来自于：中国 江苏 南京 电信'}
        result = network_check(self.row, probe)
        self.assertEqual(result['geo']['asn'], 'AS64500')
        self.assertEqual(result['geo']['provider'], 'Example Network')
        self.assertEqual(result['geo']['longitude'], -122.4194)
        self.assertNotIn('country', result['geo'])
        self.assertTrue(result['ip_conflict'])
        self.assertEqual(result['status'], 'mismatch')
        self.assertFalse(result['allowed'])
        self.assertEqual(len(result['exit_sources']), 2)

    def test_matching_sources_fill_missing_fields_only(self):
        def probe(proxy, url):
            if url == EXIT_SOURCES[0][1]:
                return {'ok':True, 'body':'{"ip":"203.0.113.1","org":"AS64500 Example","loc":"91,20"}'}
            return {'ok':True, 'body':'当前IP：203.0.113.1 来自于：中国 江苏 南京 电信'}
        result = network_check(self.row, probe)
        self.assertEqual(result['geo']['region'], '江苏')
        self.assertEqual(result['geo']['city'], '南京')
        self.assertEqual(result['geo']['org'], 'AS64500 Example')
        self.assertNotIn('latitude', result['geo'])
        self.assertFalse(result['ip_conflict'])
        self.assertTrue(result['allowed'])

    def test_dual_stack_compares_the_family_of_the_saved_address(self):
        addresses = ['2001:db8::1', '203.0.113.1']
        for index in range(2):
            def probe(proxy, url):
                return {'ok':True, 'body':addresses[0 if url == EXIT_SOURCES[0][1] else 1]}
            result = network_check({**self.row,'expected_exit_ip':addresses[index]}, probe)
            self.assertFalse(result['ip_conflict'])
            self.assertEqual(result['exit_ip'], addresses[index])
            self.assertTrue(result['allowed'])

    def test_ip_result_rejects_local_or_malformed_addresses(self):
        for ip in ['::', '127.0.0.1', '::1', 'fe80::1', '2001:db8::1%3', 'ff02::1',
                   '0.0.0.0', '255.255.255.256', '::ffff:127.0.0.1', '::ffff:10.0.0.1',
                   'fd01::1', '192.168.0.1', '172.16.0.2', '100.64.0.1', '255.255.255.255']:
            self.assertIsNone(exit_result({'ok':True,'body':json.dumps({'ip':ip})}), ip)

    def test_mapped_ipv4_is_compared_to_the_same_exit_without_a_false_conflict(self):
        def probe(proxy, url):
            return {'ok': True, 'body': ('::ffff:' if url == EXIT_SOURCES[0][1] else '') + '203.0.113.1'}
        result = network_check(self.row, probe)
        self.assertEqual(result['exit_ip'], '203.0.113.1')
        self.assertEqual(result['geo']['version'], 4)
        self.assertTrue(result['allowed'])
        self.assertFalse(result['ip_conflict'])

    def test_only_exit_queries_read_bodies_and_all_responses_are_closed(self):
        from unittest.mock import MagicMock, patch
        from env_startup_check import probe_url
        session = MagicMock()
        session.__enter__.return_value = session
        response = session.get.return_value
        response.status_code = 403
        response.iter_content.side_effect = TimeoutError
        with patch('requests.Session', return_value=session):
            site = probe_url('direct', SITES[0][1])
            self.assertTrue(site['reachable'])
            self.assertEqual(site['status'], 403)
            response.iter_content.assert_not_called()
            response.close.assert_called_once()
            response.status_code = 200
            failed = probe_url('direct', EXIT_SOURCES[0][1])
            self.assertFalse(failed['ok'])
            self.assertEqual(response.close.call_count, 2)
            response.iter_content.side_effect = None
            response.iter_content.return_value = [b'203.0.113.1']
            self.assertEqual(probe_url('direct', EXIT_SOURCES[0][1])['body'], '203.0.113.1')
            self.assertEqual(response.close.call_count, 3)

    def test_blocked_site_does_not_delay_exit_approval_or_trigger_second_job(self):
        release = threading.Event()
        def probe(proxy, url):
            if url == SITES[0][1]:
                release.wait(2)
            return self.probe(proxy, url)
        self.checks.probe = probe
        first = self.checks.start('test-env', KEY)
        try:
            deadline = time.monotonic() + 1
            while not self.row.get('unlocked') and time.monotonic() < deadline:
                time.sleep(.01)
            state = self.checks.status('test-env', KEY)
            self.assertTrue(state['unlocked'])
            self.assertTrue(state['checking_network'])
            again = self.checks.start('test-env', KEY, force=True)
            self.assertEqual(first['receipt'], again['receipt'])
            self.assertFalse(any(c.get('recheck') for c in self.commands))
        finally:
            release.set()
        self.assertTrue(self.start()['unlocked'])
        self.assertEqual(len(self.calls), PROBE_COUNT)
        self.assertEqual(sum(c['action']=='unlock' for c in self.commands),1)

    def test_manual_choice_while_sites_are_busy_is_preserved(self):
        self.row['expected_exit_ip'] = ''
        release = threading.Event()
        def probe(proxy, url):
            if url == SITES[0][1]:
                release.wait(2)
            return self.probe(proxy, url)
        self.checks.probe = probe
        first = self.checks.start('test-env', KEY)
        try:
            deadline = time.monotonic()+1
            while time.monotonic() < deadline:
                if self.checks.status('test-env', KEY)['status']=='unrecorded':
                    break
                time.sleep(.01)
            self.checks.decide('test-env', KEY, 'baseline', first['receipt'])
            with self.assertRaises(ValueError):
                self.checks.decide('test-env', KEY, 'dynamic', first['receipt'])
        finally:
            release.set()
        result = self.start()
        self.assertEqual(result['decision'], 'baseline')
        self.assertEqual(result['expected_exit_ip'], result['exit_ip'])
        self.assertTrue(result['unlocked'])
        self.assertTrue(result['allowed'])
        self.assertEqual(sum(c['action']=='unlock' for c in self.commands),1)

    def test_closing_cancels_late_results(self):
        entered, release = threading.Event(), threading.Event()
        def slow(proxy, url):
            entered.set()
            release.wait(2)
            return self.probe(proxy,url)
        self.checks.probe = slow
        self.checks.start('test-env',KEY)
        self.assertTrue(entered.wait(1))
        job = self.checks.jobs[('test-env',KEY)]
        try:
            self.checks.decide('test-env',KEY,'close')
            self.assertTrue(job['cancelled'].is_set())
        finally:
            release.set()
        time.sleep(.1)
        self.assertNotIn(('test-env',KEY),self.checks.jobs)
        self.assertFalse(self.row.get('unlocked'))
        self.assertFalse(any(c['action']=='unlock' for c in self.commands))

    def test_force_revokes_previous_approval_and_old_receipt(self):
        first = self.start()
        def changed(proxy,url):
            return {'ok':True,'body':'203.0.113.4'}
        self.checks.probe = changed
        row = self.checks.start('test-env',KEY,force=True)
        self.assertTrue(any(c.get('recheck') for c in self.commands))
        self.assertFalse(self.row['unlocked'])
        self.assertNotEqual(first['receipt'],row['receipt'])
        current = self.start()
        self.assertEqual(current['status'],'mismatch')
        with self.assertRaises(ValueError):
            self.checks.decide('test-env',KEY,'continue_once',first['receipt'])
        self.assertFalse(self.row['unlocked'])

    def test_stored_report_is_bound_to_live_approval_and_network_settings(self):
        self.start()
        path = Path(self.temp.name)/'env-check/test-env.json'
        content = path.read_text('utf8')
        self.assertNotIn(self.row['proxy'], content)
        self.assertNotIn(KEY, content)
        saved=json.loads(content)
        self.assertNotIn('receipt',saved)
        self.assertNotIn('auto_open_url',saved)
        self.row['expected_exit_ip']='203.0.113.99'
        self.checks=StartupChecks(self.temp.name,self.command,self.probe)
        self.assertEqual(self.start()['status'],'mismatch')
        self.assertFalse(self.row.get('unlocked'))
        self.assertEqual(len(self.calls),PROBE_COUNT*2)
        self.row['expected_exit_ip']='203.0.113.1'
        self.row['unlocked']=False
        self.checks=StartupChecks(self.temp.name,self.command,self.probe)
        self.assertTrue(self.start()['unlocked'])
        self.assertEqual(len(self.calls),PROBE_COUNT*3)

    def test_conflicting_new_route_cannot_be_saved_as_a_baseline(self):
        self.row['expected_exit_ip']=''
        self.checks.probe=lambda p,u:{'ok':True,'body':'203.0.113.1' if u==EXIT_SOURCES[0][1] else '203.0.113.2'}
        row = self.start()
        self.assertTrue(row['ip_conflict'])
        with self.assertRaises(ValueError):
            self.checks.decide('test-env',KEY,'baseline',row['receipt'])
        self.assertFalse(self.row.get('unlocked'))

    def test_deadline_cancels_slow_responses_without_fabricating_a_success(self):
        from unittest.mock import patch
        release=threading.Event()
        def probe(proxy,url):
            release.wait(2)
            return self.probe(proxy,url)
        try:
            start=time.monotonic()
            with patch('env_startup_check.CHECK_BUDGET',.1):
                row=network_check(self.row,probe)
            self.assertLess(time.monotonic()-start,.8)
            self.assertFalse(row['allowed'])
            self.assertEqual(row['status'],'error')
            self.assertFalse(row['checking_network'])
            self.assertTrue(all(site.get('error')=='Timeout' for site in row['probes'].values()))
        finally:
            release.set()

    def test_short_http_entry_requires_valid_native_headers_and_same_origin_for_status(self):
        server=make_server(self.temp.name,command=self.command,probe=self.probe)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        conn=http.client.HTTPConnection('127.0.0.1',server.server_port)
        headers={'X-BlueBean-Environment':'test-env','X-BlueBean-Check':KEY}
        post={'Content-Type':'application/json','Origin':f'http://127.0.0.1:{server.server_port}'}
        try:
            for path,request_headers,code in (
                ('/check',{},409),('/check?env=test-env&key='+KEY,headers,400),
                ('/check',{**headers,'X-BlueBean-Check':'z'*32},409),('/check',headers,200)):
                conn.request('GET',path,headers=request_headers)
                response=conn.getresponse()
                body=response.read()
                self.assertEqual(response.status,code)
                if code==200:
                    self.assertIn(b'data-env="test-env"',body)
                    self.assertEqual(response.getheader('Referrer-Policy'),'no-referrer')
                    self.assertEqual(response.getheader('Cache-Control'),'no-store')
                else:
                    self.assertNotIn(KEY.encode(),body)
            payload=json.dumps({'env':'test-env','key':KEY})
            conn.request('GET','/status?env=test-env&key='+KEY)
            resp=conn.getresponse();resp.read()
            self.assertEqual(resp.status,404)
            conn.request('POST','/status',payload,headers={**post,'Origin':'https://foreign.invalid'})
            resp=conn.getresponse();resp.read()
            self.assertEqual(resp.status,403)
            conn.request('POST','/status',payload,headers=post)
            resp=conn.getresponse();body=resp.read()
            self.assertEqual(resp.status,200)
            self.assertNotIn(KEY.encode(),body)
            conn.request('POST','/status',json.dumps({'env':[],'key':{},'revision':1}),headers=post)
            resp=conn.getresponse();resp.read()
            self.assertEqual(resp.status,409)
        finally:
            conn.close()
            server.shutdown();server.server_close();thread.join()

    def test_ip_mode_validation_and_legacy_default(self):
        self.assertEqual(definition({})['ip_mode'], 'static')
        row = {'env_id': 'test-env', 'display_name': 'Test', 'proxy': 'direct', 'ip_mode': 'dynamic'}
        self.assertEqual(validate_definition(row)['ip_mode'], 'dynamic')
        with self.assertRaises(ManagementError):
            validate_definition({**row, 'ip_mode': 'unknown'})


if __name__ == '__main__':
    unittest.main()
