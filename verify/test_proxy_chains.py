"""Acceptance tests for imported nodes, relay persistence, and chain order."""
import base64
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
from socketserver import StreamRequestHandler, ThreadingTCPServer
import socket
import ssl
import subprocess
import threading
import time
import unittest
from urllib.parse import urlsplit

from env_management import definition, ManagementError
from environment_proxy import _CHILDREN
from environment_proxy_core import core_path
from proxy_node_library import MAX_BYTES, NodeImportError, ProxyNodeLibrary, parse_document, read_subscription_body
from verify.test_env_management import fixture


class ProxyNodeTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        temporary = tempfile.TemporaryDirectory(prefix='bluebean-node-library-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_packaged_worker_is_selected(self):
        from unittest.mock import patch

        tools = self.root / 'tools'
        tools.mkdir()
        worker = tools / 'BlueBeanProxy.exe'
        worker.touch()
        with patch('bluebean_paths.APP_ROOT', self.root):
            self.assertEqual(core_path(), worker)

    def test_import_ssr_yaml_and_share_link(self):
        def encoded(value):
            return base64.urlsafe_b64encode(value.encode()).decode().rstrip('=')

        yaml = ('proxies: [{name: Example, type: ssr, server: ssr.example, port: 443,'
                ' cipher: aes-256-cfb, password: fixture, protocol: origin, obfs: plain}]\n'
                'rules: [MATCH,DIRECT]\nproxy-groups: [{name: ignored, type: select}]')
        share = 'ssr://' + encoded('ssr.example:443:origin:aes-256-cfb:plain:' + encoded('fixture'))
        nodes, providers, rejected = parse_document(yaml)
        shared, _, _ = parse_document(share)
        self.assertEqual(nodes[0][1], shared[0][1])
        self.assertFalse(providers or rejected)

    def test_import_share_links_and_names(self):
        uuid = 'b3878650-0eee-4a9f-901f-a7eed204c894'
        vmess = base64.b64encode(json.dumps({
            'add': 'vmess.example', 'port': 443, 'id': uuid, 'net': 'ws',
            'tls': 'tls', 'host': 'ws.example', 'path': '/ws', 'ps': 'VMess',
        }).encode()).decode()
        links = '\n'.join([
            'vmess://' + vmess,
            f'vless://{uuid}@vless.example:443?type=grpc&security=tls&serviceName=stream#VLESS',
            'trojan://a%3Ab@trojan.example:443?sni=test.example#Trojan',
            'ss://' + base64.urlsafe_b64encode(b'aes-256-gcm:password').decode() + '@ss.example:443#SS',
        ])
        nodes, providers, rejected = parse_document(base64.b64encode(links.encode()).decode())
        self.assertEqual([record['type'] for _, record in nodes], ['vmess', 'vless', 'trojan', 'ss'])
        self.assertEqual(nodes[0][1]['ws-opts'], {'path': '/ws', 'headers': {'Host': 'ws.example'}})
        self.assertEqual(nodes[1][1]['grpc-opts'], {'grpc-service-name': 'stream'})
        self.assertEqual(nodes[2][1]['password'], 'a:b')
        self.assertFalse(providers or rejected)

    def test_provider_confirmation_refresh_and_secret_storage(self):
        source_url = 'https://sub.example/?key=fixture-token'
        provider_url = 'https://provider.example/nodes?key=fixture-provider-token'
        source = ('mixed-port: 9000\nrules: [MATCH,DIRECT]\n'
                  'proxy-providers:\n  sample:\n    type: http\n    url: ' + provider_url)
        provider = 'proxies: [{name: Original, type: trojan, server: entry.example, port: 443, password: fixture-password}]'
        documents = {source_url: source, provider_url: provider}
        def fetch(url):
            if url not in documents:
                raise NodeImportError('Fixture source unavailable')
            return documents[url]
        library = ProxyNodeLibrary(self.root, fetch=fetch)
        preview = library.import_nodes({'url': source_url})
        self.assertEqual(preview['confirm_providers'], ['provider.example'])
        self.assertFalse(library.path.exists())
        first = library.import_nodes({'url': source_url, 'provider_approval': preview['provider_approval']})
        source_id = first['source_id']
        node_id = first['nodes'][0]['id']
        update = {'source_id': source_id, 'provider_approval': preview['provider_approval']}
        documents.pop(provider_url)
        with self.assertRaisesRegex(NodeImportError, '刷新失败'):
            library.import_nodes(update)
        self.assertEqual(library.catalogue()['nodes'], first['nodes'])
        documents[provider_url] = provider.replace('Original', 'Renamed')
        self.assertEqual(library.import_nodes(update)['nodes'][0]['id'], node_id)
        documents[provider_url] = provider.replace('entry.example', 'changed.example')
        new = library.import_nodes(update)
        self.assertEqual(new['removed_count'], 1)
        self.assertNotEqual(new['nodes'][0]['id'], node_id)
        with self.assertRaises(NodeImportError):
            library.node(node_id)
        self.assertEqual(library.node(node_id, allow_unavailable=True)['name'], 'Renamed')
        raw = library.path.read_text()
        for secret in ('fixture-token', 'fixture-password', 'fixture-provider-token'):
            self.assertNotIn(secret, raw)
            self.assertNotIn(secret, json.dumps(new))

    def test_import_inline_provider_and_standalone_provider_file(self):
        library = ProxyNodeLibrary(self.root)
        embedded = library.import_nodes({'text': '''
proxy-providers:
  bundled-nodes:
    type: inline
    payload:
      - {name: Embedded, type: socks5, server: embedded.example, port: 1080}
'''})
        self.assertEqual([node['name'] for node in embedded['imported']], ['Embedded'])
        standalone = library.import_nodes({'text': '''
proxies:
  - {name: From provider file, type: http, server: provider.example, port: 8080}
'''})
        self.assertEqual([node['name'] for node in standalone['imported']], ['From provider file'])
        self.assertEqual({node['name'] for node in library.catalogue()['nodes']}, {'Embedded', 'From provider file'})

    def test_rejects_unsafe_yaml_and_subscriptions(self):
        from proxy_node_library import fetch_subscription
        with self.assertRaises(NodeImportError):
            parse_document('a: &a [1]\nproxies: *a')
        with self.assertRaisesRegex(NodeImportError, '私有网络'):
            fetch_subscription('http://127.0.0.1/')
        nodes, _, errors = parse_document(
            'proxies: [{name: bad, type: trojan, server: gateway.example, port: 443,'
            ' password: fixture, skip-cert-verify: true}]')
        self.assertFalse(nodes)
        self.assertEqual(sum(errors.values()), 1)

    def test_subscription_body_limits_compressed_and_plain_responses(self):
        class Response(io.BytesIO):
            def __init__(self, body, encoding):
                super().__init__(body)
                self.encoding = encoding

            def getheader(self, name, default):
                return self.encoding if name == 'Content-Encoding' else default

        deadline = time.monotonic() + 10
        self.assertEqual(read_subscription_body(Response(gzip.compress(b'payload'), 'gzip'), deadline),
                         'payload')
        self.assertEqual(read_subscription_body(Response(b'payload', 'identity'), deadline), 'payload')
        large = b'x' * (MAX_BYTES + 1)
        with self.assertRaisesRegex(NodeImportError, '超过 2 MB'):
            read_subscription_body(Response(gzip.compress(large), 'gzip'), deadline)
        with self.assertRaisesRegex(NodeImportError, '超过 2 MB'):
            read_subscription_body(Response(large, 'identity'), deadline)
        with self.assertRaisesRegex(NodeImportError, '无法解压'):
            read_subscription_body(Response(gzip.compress(b'payload')[:-2], 'gzip'), deadline)


class ThreadedServer(ThreadingTCPServer):
    daemon_threads = True


def socks_server(bind_host, outbound_host, events, credentials=None):
    class Socks(StreamRequestHandler):
        def handle(self):
            initial = self.rfile.read(2)
            if len(initial) < 2:
                return
            if initial[0] != 5:
                return
            methods = self.rfile.read(initial[1])
            method = 2 if credentials else 0
            if method not in methods:
                self.wfile.write(b'\x05\xff')
                return
            self.wfile.write(bytes([5, method]))
            if credentials:
                if self.rfile.read(1) != b'\x01':
                    return
                username = self.rfile.read(self.rfile.read(1)[0])
                password = self.rfile.read(self.rfile.read(1)[0])
                accepted = (username, password) == credentials
                self.wfile.write(bytes([1, 0 if accepted else 1]))
                if not accepted:
                    return
            try:
                request = self.rfile.read(4)
            except ConnectionError:
                return
            if len(request) < 4:
                return
            kind = request[3]
            if kind == 1:
                address = socket.inet_ntop(socket.AF_INET, self.rfile.read(4))
            elif kind == 3:
                address = self.rfile.read(self.rfile.read(1)[0]).decode()
            else:
                return
            port = int.from_bytes(self.rfile.read(2), 'big')
            events.append((self.client_address[0], address, port))
            address = '127.0.0.1' if address == 'browser-proxy-fixture.invalid' else address
            try:
                with socket.create_connection((address, port), timeout=3,
                                              source_address=(outbound_host, 0)) as upstream:
                    self.wfile.write(b'\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00')
                    def upload():
                        try:
                            while data := self.rfile.read1(65536):
                                upstream.sendall(data)
                        except OSError:
                            pass
                    worker = threading.Thread(target=upload, daemon=True)
                    worker.start()
                    try:
                        while data := upstream.recv(65536):
                            self.wfile.write(data)
                    finally:
                        self.connection.shutdown(socket.SHUT_RD)
                        worker.join(timeout=1)
            except OSError:
                pass
    return ThreadedServer((bind_host, 0), Socks)


def http_proxy_server(events, tls=None, authenticated=True):
    class ConnectProxy(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def authorize(self):
            expected = 'Basic ' + base64.b64encode(b'fixture-user:fixture-password').decode()
            if authenticated and self.headers.get('Proxy-Authorization') != expected:
                self.send_error(407)
                return False
            return True

        def do_GET(self):
            if not self.authorize():
                return
            target = urlsplit(self.path)
            if target.scheme != 'http' or target.hostname != 'browser-proxy-fixture.invalid':
                self.send_error(400)
                return
            events.append((self.client_address[0], target.hostname, target.port))
            upstream = HTTPConnection('127.0.0.1', target.port, timeout=3, source_address=('127.0.0.6', 0))
            try:
                upstream.request('GET', target.path)
                response = upstream.getresponse()
                payload = response.read()
                self.send_response(response.status)
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            except (ConnectionError, ssl.SSLEOFError):
                # Browser navigation can cancel an in-flight auxiliary request.
                pass
            finally:
                upstream.close()

        def do_CONNECT(self):
            if not self.authorize():
                return
            name, _, port = self.path.rpartition(':')
            if name != 'browser-proxy-fixture.invalid':
                self.send_error(400)
                return
            events.append((self.client_address[0], name, int(port)))
            with socket.create_connection(('127.0.0.1', int(port)), timeout=3,
                                          source_address=('127.0.0.6', 0)) as destination:
                self.send_response(200)
                self.end_headers()
                destination.sendall(self.rfile.readline())
                while header := self.rfile.readline():
                    destination.sendall(header)
                    if header == b'\r\n':
                        break
                while response := destination.recv(65536):
                    self.wfile.write(response)

    server = ThreadingHTTPServer(('127.0.0.1', 0), ConnectProxy)
    if tls is not None:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
    return server


@unittest.skipUnless(core_path().is_file(), 'build the BlueBean proxy worker first')
class ProxyChainTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        temporary = tempfile.TemporaryDirectory(prefix='bluebean-chain-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.bridge = fixture(temporary.name)
        self.manager = self.bridge.env_management
        self.exits, self.transit_hits, self.landing_hits = [], [], []
        exits = self.exits

        class Destination(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                exits.append((self.client_address[0], self.path, bool(self.headers.get('X-Forwarded-For'))))
                payload = self.client_address[0].encode()
                if self.headers.get('Upgrade', '').lower() == 'websocket':
                    key = self.headers['Sec-WebSocket-Key'] + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
                    accept = base64.b64encode(hashlib.sha1(key.encode('ascii')).digest()).decode('ascii')
                    self.send_response(101)
                    self.send_header('Upgrade', 'websocket')
                    self.send_header('Connection', 'Upgrade')
                    self.send_header('Sec-WebSocket-Accept', accept)
                    self.end_headers()
                    self.wfile.write(bytes([0x81, len(payload)]) + payload + b'\x88\x00')
                    return
                self.send_response(200)
                self.send_header('Content-Length', str(len(payload)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(payload)

        self.destination = self.run_server(ThreadingHTTPServer(('127.0.0.1', 0), Destination))
        self.transit = self.run_server(socks_server('127.0.0.1', '127.0.0.2', self.transit_hits))
        self.landing = self.run_server(socks_server('127.0.0.1', '127.0.0.3', self.landing_hits))
        self.addCleanup(self.stop_relays)
        imported = self.manager.proxy_library({
            'action': 'import', 'name': 'Fixture', 'text': 'proxies: ' + json.dumps([
                {'name': 'Transit fixture', 'type': 'socks5', 'server': '127.0.0.1',
                 'port': self.transit.server_address[1]}]),
        })
        self.node = imported['nodes'][0]['id']

    def run_server(self, server):
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def tls_fixture(self, name):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
        from ipaddress import ip_address

        try:
            identity = x509.IPAddress(ip_address(name))
        except ValueError:
            identity = x509.DNSName(name)
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
        now = datetime.now(timezone.utc)
        certificate = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
                       .public_key(key.public_key()).serial_number(x509.random_serial_number())
                       .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(hours=1))
                       .add_extension(x509.SubjectAlternativeName([identity]), critical=False)
                       .sign(key, hashes.SHA256()))
        cert_file = self.root / 'fixture-cert.pem'
        key_file = self.root / 'fixture-key.pem'
        cert_file.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
        key_file.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                               serialization.NoEncryption()))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert_file, key_file)
        public_key = key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        spki = base64.b64encode(hashlib.sha256(public_key).digest()).decode()
        return context, spki, cert_file.read_text(encoding='ascii')

    def https_destination(self):
        context, spki, _ = self.tls_fixture('browser-proxy-fixture.invalid')
        server = ThreadingHTTPServer(('127.0.0.1', 0), self.destination.RequestHandlerClass)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        return self.run_server(server), spki

    def stop_relays(self, proxy=None):
        from _runtime_state import process_identity
        import signal
        for path in self.manager.proxy_settings.directory.glob('*.json'):
            state = json.loads(path.read_text())
            if proxy is not None and state['proxy'] != proxy:
                continue
            child = _CHILDREN.pop(state['pid'], None)
            identity = process_identity(state['pid'])
            if identity.get('alive') and identity.get('started') == state['started']:
                if state.get('core_pid'):
                    core = process_identity(state['core_pid'])
                    if core.get('alive') and core.get('started') == state.get('core_started'):
                        os.kill(state['core_pid'], signal.SIGTERM)
                elif child:
                    child.terminate()
            if child:
                child.wait(timeout=7)

    def save_route(self, transit, landing, env_id='fb-008', node_id=None, proxy_fields=None):
        row = next(row for row in self.manager.list()['envs'] if row['env_id'] == env_id)
        return self.manager.save({
            **definition(row), 'revision': row['revision'],
            'proxy_route': {'transit': transit, 'node_id': node_id or self.node, 'landing': landing},
            'proxy_fields': proxy_fields or {
                'scheme': 'socks5', 'host': '127.0.0.1', 'port': str(self.landing.server_address[1]),
            },
        })

    def get(self, proxy):
        import requests
        url = f'http://browser-proxy-fixture.invalid:{self.destination.server_port}/route'
        with requests.Session() as session:
            session.trust_env = False
            return session.get(url, proxies={'http': proxy.replace('socks5://', 'socks5h://')}, timeout=5).text

    def wait_for_core(self, child, port):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and child.poll() is None:
            try:
                with socket.create_connection(('127.0.0.1', port), timeout=.2):
                    return
            except OSError:
                time.sleep(.05)
        self.fail(f'Proxy fixture did not bind port {port}, exit status {child.poll()}')

    @unittest.skipUnless(os.environ.get('BLUEBEAN_TEST_PROTOCOL_SERVER'),
                         'set BLUEBEAN_TEST_PROTOCOL_SERVER to the protocol fixture server')
    def test_imported_share_links_support_single_and_double_hop(self):
        from unittest.mock import patch

        from environment_proxy_core import core_config, start_core

        uuid = 'b3878650-0eee-4a9f-901f-a7eed204c894'
        password = 'fixture-shared-password'
        cipher = 'aes-256-gcm'
        _, _, certificate = self.tls_fixture('127.0.0.1')
        tls = {'certificate': certificate, 'private-key': (self.root / 'fixture-key.pem').read_text()}
        listeners = {
            'vmess': {'type': 'vmess', 'users': [{'username': 'fixture', 'uuid': uuid, 'alterId': 0}]},
            'vless': {'type': 'vless', 'users': [{'username': 'fixture', 'uuid': uuid}], **tls},
            'trojan': {'type': 'trojan', 'users': [{'username': 'fixture', 'password': password}], **tls},
            'ss': {'type': 'shadowsocks', 'cipher': cipher, 'password': password, 'udp': False},
        }
        ports = {}
        with ExitStack() as sockets:
            for name, listener in listeners.items():
                reservation = sockets.enter_context(socket.socket())
                reservation.bind(('127.0.0.1', 0))
                ports[name] = reservation.getsockname()[1]
                listener.update(name=name, listen='127.0.0.1', port=ports[name], proxy='observed-egress')
        gateway = {
            'log-level': 'silent', 'allow-lan': False, 'mode': 'rule', 'geo-auto-update': False,
            'listeners': list(listeners.values()), 'rules': ['MATCH,REJECT'],
            'proxies': [{'name': 'observed-egress', 'type': 'socks5', 'server': '127.0.0.1',
                         'port': self.transit.server_address[1]}],
        }
        config = self.root / 'gateway.json'
        config.write_text(json.dumps(gateway), encoding='utf-8')
        child = subprocess.Popen([os.environ['BLUEBEAN_TEST_PROTOCOL_SERVER'], '-d', str(self.root), '-f', str(config)],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(child.wait, timeout=7)
        self.addCleanup(child.terminate)
        for port in ports.values():
            self.wait_for_core(child, port)

        vmess = base64.b64encode(json.dumps({'add': '127.0.0.1', 'port': ports['vmess'],
                                            'id': uuid, 'net': 'tcp'}).encode()).decode()
        ss = base64.urlsafe_b64encode(f'{cipher}:{password}'.encode()).decode()
        links = '\n'.join([
            'vmess://' + vmess,
            f"vless://{uuid}@127.0.0.1:{ports['vless']}?security=tls&encryption=none",
            f"trojan://{password}@127.0.0.1:{ports['trojan']}",
            f"ss://{ss}@127.0.0.1:{ports['ss']}",
        ])
        imported = self.manager.proxy_library({'action': 'import',
                                               'text': base64.b64encode(links.encode()).decode()})
        nodes = {node['protocol']: node['id'] for node in imported['nodes']
                 if node['source_id'] == imported['source_id']}
        self.assertEqual(nodes.keys(), listeners.keys())

        def trust_test_gateway(record):
            config = core_config(record)
            config['transit']['fingerprint'] = hashlib.sha256(ssl.PEM_cert_to_DER_cert(certificate)).hexdigest()
            return config

        for protocol, node_id in nodes.items():
            for landing, exit_ip in ((False, '127.0.0.2'), (True, '127.0.0.3')):
                with self.subTest(protocol=protocol, landing=landing):
                    route = self.save_route(True, landing, node_id=node_id)['proxy']
                    if protocol in ('vless', 'trojan'):
                        record = next(row for row in self.manager.proxy_settings.read().values() if row['proxy'] == route)
                        self.stop_relays(route)
                        # Trust the temporary TLS certificate only in this disposable client.
                        with patch('environment_proxy_core.core_config', side_effect=trust_test_gateway):
                            client = start_core(record)
                        self.addCleanup(client.wait, timeout=7)
                        self.addCleanup(client.stdin.close)
                        self.wait_for_core(client, int(route.rsplit(':', 1)[1]))
                    before = len(self.landing_hits)
                    self.assertEqual(self.get(route), exit_ip)
                    expected = [('127.0.0.2', 'browser-proxy-fixture.invalid', self.destination.server_port)]
                    self.assertEqual(self.landing_hits[before:], expected if landing else [])

    def test_single_hop_double_hop_off_and_restart(self):
        direct = self.save_route(False, False)
        self.assertEqual(direct['proxy'], 'direct')
        single = self.save_route(False, True)
        self.assertEqual(self.get(single['proxy']), '127.0.0.3')
        self.assertEqual(self.landing_hits[-1][0], '127.0.0.1')
        transit = self.save_route(True, False)
        self.assertEqual(self.get(transit['proxy']), '127.0.0.2')
        chained = self.save_route(True, True)
        self.assertEqual(self.get(chained['proxy']), '127.0.0.3')
        self.assertEqual(self.transit_hits[-1][2], self.landing.server_address[1])
        self.assertEqual(self.landing_hits[-1][0], '127.0.0.2')
        self.assertEqual(self.exits[-1], ('127.0.0.3', '/route', False))
        self.stop_relays()
        self.assertEqual(self.manager.proxy_settings.restore([chained['proxy']]), [chained['proxy']])
        self.assertEqual(self.get(chained['proxy']), '127.0.0.3')
        self.stop_relays()
        previous = len(self.exits)
        import requests
        with self.assertRaises(requests.RequestException):
            self.get(chained['proxy'])
        self.assertEqual(len(self.exits), previous)

    def test_ssr_origin_plain_single_and_double_hop(self):
        from cryptography.hazmat.decrepit.ciphers.modes import CFB
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms

        password = b'fixture-ssr'
        first = hashlib.md5(password).digest()
        key = first + hashlib.md5(first + password).digest()
        hits = []

        class SSR(StreamRequestHandler):
            def handle(self):
                self.connection.settimeout(5)
                iv = self.rfile.read(16)
                if len(iv) != 16:
                    return
                decoder = Cipher(algorithms.AES(key), CFB(iv)).decryptor()

                def read(size):
                    return decoder.update(self.rfile.read(size))

                if read(1) == b'\x01':
                    host = socket.inet_ntoa(read(4))
                else:
                    host = read(read(1)[0]).decode('ascii')
                port = int.from_bytes(read(2), 'big')
                hits.append((host, port))
                with socket.create_connection(('127.0.0.1', port), timeout=5,
                                              source_address=('127.0.0.2', 0)) as target:
                    def upload():
                        try:
                            while data := self.rfile.read1(65536):
                                target.sendall(decoder.update(data))
                        except OSError:
                            pass
                        finally:
                            try:
                                target.shutdown(socket.SHUT_WR)
                            except OSError:
                                pass
                    threading.Thread(target=upload, daemon=True).start()
                    response_iv = os.urandom(16)
                    encoder = Cipher(algorithms.AES(key), CFB(response_iv)).encryptor()
                    self.wfile.write(response_iv)
                    while data := target.recv(65536):
                        self.wfile.write(encoder.update(data))

        transit = self.run_server(ThreadedServer(('127.0.0.1', 0), SSR))
        node = {'name': 'SSR fixture', 'type': 'ssr', 'server': '127.0.0.1',
                'port': transit.server_address[1], 'cipher': 'aes-256-cfb',
                'password': password.decode(), 'protocol': 'origin', 'obfs': 'plain'}
        imported = self.manager.proxy_library({'action': 'import', 'text': 'proxies: ' + json.dumps([node])})
        node_id = next(row['id'] for row in imported['nodes'] if row['protocol'] == 'ssr')
        standalone = self.save_route(True, False, node_id=node_id)['proxy']
        self.assertEqual(self.get(standalone), '127.0.0.2')
        chained = self.save_route(True, True, node_id=node_id)['proxy']
        self.assertEqual(self.get(chained), '127.0.0.3')
        self.assertEqual(hits, [('browser-proxy-fixture.invalid', self.destination.server_port),
                                ('127.0.0.1', self.landing.server_address[1])])

    def test_environments_choose_different_nodes_and_recover_independently(self):
        import requests

        second_hits = []
        second = self.run_server(socks_server('127.0.0.1', '127.0.0.4', second_hits))
        imported = self.manager.proxy_library({
            'action': 'import', 'name': 'Second transit', 'text': 'proxies: ' + json.dumps([
                {'name': 'Second transit', 'type': 'socks5', 'server': '127.0.0.1',
                 'port': second.server_address[1]}]),
        })
        second_node = imported['imported'][0]['id']
        first_route = self.save_route(True, True)
        second_route = self.save_route(True, False, 'fb-012', second_node)
        self.assertNotEqual(first_route['proxy'], second_route['proxy'])
        self.assertEqual(self.get(first_route['proxy']), '127.0.0.3')
        self.assertEqual(self.get(second_route['proxy']), '127.0.0.4')
        self.assertEqual(self.landing_hits[-1][0], '127.0.0.2')
        self.assertEqual(second_hits[-1][1], 'browser-proxy-fixture.invalid')
        self.stop_relays(first_route['proxy'])
        with self.assertRaises(requests.RequestException):
            self.get(first_route['proxy'])
        self.assertEqual(self.get(second_route['proxy']), '127.0.0.4')
        # Exercise the management endpoint used by the proxy inspection page:
        # a retest of a saved environment must recreate its managed relay.
        self.manager._probe = lambda proxy: {'ok': True, 'exit_ip': self.get(proxy)}
        result = self.manager.dispatch('proxy-test', {'env_id': 'fb-008', 'proxy': first_route['proxy']})
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['exit_ip'], '127.0.0.3')
        self.assertEqual(self.get(first_route['proxy']), '127.0.0.3')

    def test_startup_check_recovers_a_stopped_relay_before_probing(self):
        from env_startup_check import StartupChecks

        saved = self.save_route(True, True)
        self.stop_relays(saved['proxy'])
        row = {'ok': True, 'env_id': saved['env_id'], 'proxy': saved['proxy'],
               'expected_exit_ip': '203.0.113.3', 'ip_mode': 'static'}

        def command(payload):
            if payload['action'] == 'unlock':
                row['unlocked'] = True
            return dict(row)

        def probe(proxy, _url):
            # Keep the real loopback transport check. The IP service fixture
            # reports a documentation address only for the correct landing.
            landing = self.get(proxy)
            observed = '203.0.113.3' if landing == '127.0.0.3' else landing
            return {'ok': True, 'status': 200, 'body': json.dumps({'ip': observed})}

        checks = StartupChecks(self.root, command, probe)
        key = 'r' * 32
        checks.start(saved['env_id'], key)
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            result = checks.status(saved['env_id'], key)
            if not result.get('checking_network') and (result.get('unlocked') or result['status'] == 'error'):
                break
            time.sleep(.03)
        self.assertTrue(result.get('unlocked'), result)
        self.assertFalse(result['checking_network'])
        self.assertEqual(result['exit_ip'], '203.0.113.3')
        self.assertTrue(self.exits)
        self.assertTrue(all(ip == '127.0.0.3' for ip, _, _ in self.exits))
        self.assertEqual(self.landing_hits[-1][0], '127.0.0.2')

    def test_subscription_refresh_preserves_the_route_of_a_removed_node(self):
        from unittest.mock import patch

        original = {'name': 'Original transit', 'type': 'socks5', 'server': '127.0.0.1',
                    'port': self.transit.server_address[1]}
        replacement = {**original, 'name': 'Replacement transit', 'port': self.landing.server_address[1]}
        with patch.object(self.manager.proxy_nodes, 'fetch', side_effect=[
            'proxies: ' + json.dumps([original]),
            NodeImportError('Controlled subscription outage'),
            'proxies: ' + json.dumps([replacement]),
        ]):
            imported = self.manager.proxy_library({'action': 'import', 'url': 'https://subscription-fixture.invalid/'})
            node_id = imported['imported'][0]['id']
            saved = self.save_route(True, True, node_id=node_id)
            refresh = {'action': 'refresh', 'source_id': imported['source_id']}
            with self.assertRaises(ManagementError):
                self.manager.proxy_library(refresh)
            self.assertEqual(self.get(saved['proxy']), '127.0.0.3')
            self.assertEqual(self.manager.proxy_library(refresh)['removed_count'], 1)

        row = next(row for row in self.manager.list()['envs'] if row['env_id'] == saved['env_id'])
        self.assertEqual(row['proxy'], saved['proxy'])
        self.assertEqual(row['proxy_route']['node_id'], node_id)
        self.assertFalse(row['proxy_route']['node_available'])
        with self.assertRaises(ManagementError):
            self.save_route(True, True, 'fb-012', node_id)

        self.stop_relays(saved['proxy'])
        renewed = self.save_route(True, True, node_id=node_id)
        self.assertEqual(renewed['proxy'], saved['proxy'])
        self.assertEqual(self.get(saved['proxy']), '127.0.0.3')
        self.assertEqual(self.landing_hits[-1][0], '127.0.0.2')

    def test_library_route_reuse_separates_environment_relays_and_keeps_remaining_route(self):
        def catalog():
            rows = self.manager.resources({})['proxies']
            self.assertEqual(len(rows), 1)
            return rows[0]

        def ref(profile):
            return {k: profile[k] for k in ('library_id', 'revision', 'usage_token')}

        def bind(env_id, profile, approvals=None):
            target = next(row for row in self.manager.list()['envs'] if row['env_id'] == env_id)
            return self.manager.save({'env_id': env_id, 'revision': target['revision'],
                'resources': {'proxy_ref': ref(profile), 'approvals': approvals or []}})

        self.manager.resources({'action': 'save-proxy', 'name': 'Local chain',
            'proxy_route': {'transit': True, 'node_id': self.node, 'landing': True},
            'proxy_fields': {'scheme': 'socks5', 'host': '127.0.0.1', 'port': str(self.landing.server_address[1])}})
        self.assertFalse(self.manager.proxy_settings.read())
        profile = catalog()
        self.assertFalse(profile['bindings'])
        self.assertEqual(profile['proxy_route']['node_id'], self.node)
        first = bind('fb-008', profile)
        self.assertEqual(self.get(first['proxy']), '127.0.0.3')
        self.assertEqual(self.landing_hits[-1][0], '127.0.0.2')
        current = catalog()
        with self.assertRaises(ManagementError) as pending:
            bind('fb-012', current)
        self.assertEqual(pending.exception.reply['usage_conflicts'][0]['bindings'][0]['env_id'], 'fb-008')
        self.assertEqual(len(self.manager.proxy_settings.read()), 1)
        second = bind('fb-012', current, [current['usage_token']])
        self.assertNotEqual(first['proxy'], second['proxy'])
        self.assertEqual(self.get(second['proxy']), '127.0.0.3')
        self.assertEqual(len(catalog()['bindings']), 2)
        self.manager.resources({'action': 'unbind-proxy', **ref(catalog()), 'env_id': 'fb-008'})
        self.assertEqual([b['env_id'] for b in catalog()['bindings']], ['fb-012'])
        self.assertEqual(self.get(second['proxy']), '127.0.0.3')
        self.assertEqual(self.landing_hits[-1][0], '127.0.0.2')

    def test_authenticated_landing_uses_transit_and_rejects_invalid_credentials(self):
        import requests

        landing_hits = []
        landing = self.run_server(socks_server('127.0.0.1', '127.0.0.5', landing_hits,
                                               credentials=(b'fixture-user', b'fixture-password')))
        fields = {'scheme': 'socks5', 'host': '127.0.0.1', 'port': str(landing.server_address[1]),
                  'username': 'fixture-user', 'password': 'fixture-password'}
        route = self.save_route(True, True, proxy_fields=fields)
        self.assertEqual(self.get(route['proxy']), '127.0.0.5')
        self.assertEqual(landing_hits[-1][0], '127.0.0.2')
        self.assertNotIn('fixture-password', self.manager.proxy_settings.path.read_text())
        before = len(self.exits)
        bad_route = self.save_route(True, True, proxy_fields={**fields, 'password': 'wrong'})
        with self.assertRaises(requests.RequestException):
            self.get(bad_route['proxy'])
        self.assertEqual(len(self.exits), before)

    def test_unreadable_node_library_keeps_existing_routes_and_environment_edits(self):
        saved = self.save_route(True, True)
        catalogue = self.manager.proxy_nodes.path
        catalogue.write_bytes(b'invalid DPAPI wrapper')

        environments = self.manager.list()
        self.assertIn('节点库暂时不可读', environments['warning'])
        row = next(row for row in environments['envs'] if row['env_id'] == saved['env_id'])
        self.assertEqual(row['proxy'], saved['proxy'])
        self.assertFalse(row['proxy_route']['node_available'])
        updated = self.manager.save({**definition(row), 'revision': row['revision'], 'notes': 'saved despite failure',
                                     'proxy_route': row['proxy_route'], 'proxy_fields': row['proxy_fields']})
        self.assertTrue(updated['config_saved'])
        self.assertIn('节点库暂时不可读', updated['warning'])
        self.assertEqual(self.get(updated['proxy']), '127.0.0.3')
        with self.assertRaisesRegex(ManagementError, '节点库暂时不可读'):
            self.save_route(True, True, 'fb-012', self.node)
        self.assertEqual(catalogue.read_bytes(), b'invalid DPAPI wrapper')

    def test_authenticated_http_landing_tunnels_through_transit(self):
        events = []
        landing = self.run_server(http_proxy_server(events))
        fields = {'scheme': 'http', 'host': '127.0.0.1', 'port': str(landing.server_port),
                  'username': 'fixture-user', 'password': 'fixture-password'}
        route = self.save_route(True, True, proxy_fields=fields)
        self.assertEqual(self.get(route['proxy']), '127.0.0.6')
        self.assertEqual(events, [('127.0.0.2', 'browser-proxy-fixture.invalid', self.destination.server_port)])
        self.assertEqual(self.exits[-1], ('127.0.0.6', '/route', False))

    def test_authenticated_https_landing_verifies_certificate_and_uses_transit(self):
        import requests
        from environment_proxy_core import core_config, start_core

        events = []
        context, _, certificate = self.tls_fixture('127.0.0.1')
        landing = self.run_server(http_proxy_server(events, tls=context))
        fields = {'scheme': 'https', 'host': '127.0.0.1', 'port': str(landing.server_port),
                  'username': 'fixture-user', 'password': 'fixture-password'}
        route = self.save_route(True, True, proxy_fields=fields)
        with self.assertRaises(requests.RequestException):
            self.get(route['proxy'])
        self.assertFalse(events)
        self.assertFalse(self.exits)

        # Pin the generated certificate only in this isolated test process.
        from unittest.mock import patch
        record = next(record for record in self.manager.proxy_settings.read().values()
                      if record['proxy'] == route['proxy'])
        self.stop_relays(route['proxy'])

        def trust_fixture(test_record):
            config = core_config(test_record)
            config['landing']['fingerprint'] = hashlib.sha256(
                ssl.PEM_cert_to_DER_cert(certificate)).hexdigest()
            return config

        with patch('environment_proxy_core.core_config', side_effect=trust_fixture):
            child = start_core(record)
        self.addCleanup(child.wait, timeout=7)
        self.addCleanup(child.stdin.close)
        self.wait_for_core(child, int(route['proxy'].rsplit(':', 1)[1]))
        self.assertEqual(self.get(route['proxy']), '127.0.0.6')
        self.assertEqual(events, [('127.0.0.2', 'browser-proxy-fixture.invalid', self.destination.server_port)])
        self.assertEqual(self.exits, [('127.0.0.6', '/route', False)])

    def isolated_browser(self, **kwargs):
        # Parallel desktop tests and the installed browser own their own port
        # records. Never claim their preferred port or replace their records.
        from unittest.mock import patch
        import _env_driver
        self.enterContext(patch.object(_env_driver, 'DATA_ROOT', self.root))
        return _env_driver.EnvBrowser(os.environ['BLUEBEAN_TEST_CHROME'],
                                      cdp_port=_env_driver.free_port(), **kwargs)

    @unittest.skipUnless(os.environ.get('BLUEBEAN_TEST_CHROME'), 'set BLUEBEAN_TEST_CHROME to the browser under test')
    def test_chromium_startup_check_is_reachable_with_the_relay_stopped(self):

        route = self.save_route(True, True)
        self.stop_relays(route['proxy'])
        startup_check = self.run_server(ThreadingHTTPServer(('127.0.0.1', 0), self.destination.RequestHandlerClass))
        browser = self.isolated_browser(user_data_dir=self.root / 'startup-browser',
                             log_file=self.root / 'startup-browser.log', extra_argv=[
                                 '--headless=new', '--disable-background-networking', '--disable-component-update',
                                 f'--lan-env-check-port={startup_check.server_port}',
                             ])
        self.addCleanup(browser.stop)
        self.assertTrue(browser.start(), browser.startup_error)
        result = browser.activate('fixture-startup', proxy=route['proxy'])
        self.assertTrue(result.get('ok'), result)
        target = browser.target_by_url(f'http://127.0.0.1:{startup_check.server_port}/check')
        self.assertIsNotNone(target)
        with browser.cdp_for(target) as cdp:
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                if cdp.evaluate('document.body?.innerText?.trim()') == '127.0.0.1':
                    break
                time.sleep(.1)
            else:
                self.fail('The startup check could not load with a stopped environment relay')

    @unittest.skipUnless(os.environ.get('BLUEBEAN_TEST_CHROME') and os.environ.get('BLUEBEAN_TEST_RELAY_ONLY') == '1',
                         'requires Chromium with the current BlueBean network patch')
    def test_proxy_change_restarts_only_one_environment_and_preserves_cookies(self):
        import env_cli

        first = self.save_route(True, True)['proxy']
        second = self.save_route(True, False, 'fb-012')['proxy']
        browser = self.isolated_browser(user_data_dir=self.root / 'restart-browser',
                             log_file=self.root / 'restart-browser.log', extra_argv=[
                                 '--headless=new', '--disable-background-networking', '--disable-component-update',
                             ])
        self.addCleanup(browser.stop)
        self.assertTrue(browser.start(), browser.startup_error)
        process_id = browser.proc.pid
        website = f'http://browser-proxy-fixture.invalid:{self.destination.server_port}'
        first_url, second_url = website + '/restart-primary', website + '/restart-independent'

        def read_page(target, expression, expected):
            with browser.cdp_for(target) as cdp:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    value = cdp.evaluate(expression)
                    if value == expected:
                        return
                    time.sleep(.1)
                self.assertEqual(value, expected)

        self.assertTrue(browser.activate('restart-first', proxy=first, url=first_url)['ok'])
        target = browser.target_by_url('/restart-primary')
        self.assertIsNotNone(target)
        read_page(target, 'document.body?.innerText?.trim()', '127.0.0.3')
        self.assertIn(('127.0.0.3', '/restart-primary', False), self.exits)
        with browser.cdp_for(target) as cdp:
            cdp.evaluate("document.cookie='restart_fixture=present; path=/'; localStorage.setItem('restart', 'preserved');")
        self.assertTrue(browser.activate('restart-other', proxy=second, url=second_url)['ok'])
        independent = browser.target_by_url('/restart-independent')
        self.assertIsNotNone(independent)
        read_page(independent, 'document.body?.innerText?.trim()', '127.0.0.2')
        send = lambda **command: env_cli.send(browser.profile_dir(), command, 8)
        updated = send(command='create', env_id='restart-first', proxy=second, start_url=first_url)
        self.assertTrue(updated.get('ok'), updated)
        previous = next(env for env in browser.state()['envs'] if env['env_id'] == 'restart-first')
        self.assertTrue(previous['proxy_restart_required'])
        result = send(command='restart-environment', env_id='restart-first')
        self.assertTrue(result.get('ok'), result)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            restarted = next((page for page in browser.targets_by_url('/restart-primary')
                              if page['id'] != target['id']), None)
            if restarted:
                break
            time.sleep(.15)
        self.assertIsNotNone(restarted)
        read_page(restarted, 'document.body?.innerText?.trim()', '127.0.0.2')
        self.assertIn(('127.0.0.2', '/restart-primary', False), self.exits)
        read_page(restarted, "document.cookie + ' / ' + localStorage.getItem('restart')",
                  'restart_fixture=present / preserved')
        self.assertEqual(browser.proc.pid, process_id)
        self.assertEqual(browser.target_by_url('/restart-independent')['id'], independent['id'])
        self.exits.clear()
        with browser.cdp_for(independent) as cdp:
            navigation = cdp.send('Page.navigate', {'url': second_url + '/after-restart'})
            self.assertFalse(navigation.get('result', {}).get('errorText'), navigation)
        read_page(independent, 'document.body?.innerText?.trim()', '127.0.0.2')
        deadline = time.monotonic() + 10
        expected = ('127.0.0.2', '/restart-independent/after-restart', False)
        while expected not in self.exits and time.monotonic() < deadline:
            time.sleep(.1)
        self.assertIn(expected, self.exits)

    @unittest.skipUnless(os.environ.get('BLUEBEAN_TEST_CHROME'), 'set BLUEBEAN_TEST_CHROME to the browser under test')
    def test_chromium_environment_uses_landing_and_stops_after_disconnect(self):
        from tempfile import TemporaryDirectory
        from time import monotonic, sleep

        chained = self.save_route(True, True)
        transit_only = self.save_route(True, False, 'fb-012')
        landing_only = self.save_route(False, True, 'fb-020')
        self.manager.save({'env_id': 'fixture-direct', 'display_name': 'Direct fixture', 'create_only': True})
        direct = self.save_route(False, False, 'fixture-direct')
        https_destination, spki = self.https_destination()
        proxy_tls, proxy_spki, _ = self.tls_fixture('localhost')
        http_events = []
        http_servers = {}
        http_routes = {}
        for scheme, tls in (('http', None), ('https', proxy_tls)):
            server = self.run_server(http_proxy_server(http_events, tls=tls, authenticated=False))
            env_id = f'fixture-{scheme}'
            http_servers[env_id] = server
            self.manager.save({'env_id': env_id, 'display_name': env_id, 'create_only': True})
            http_routes[scheme] = self.save_route(False, True, env_id, proxy_fields={
                'scheme': scheme, 'host': 'localhost', 'port': str(server.server_port),
            })
        relay_only = os.environ.get('BLUEBEAN_TEST_RELAY_ONLY') == '1'
        prefetch_host = 'proxy-prefetch-regression.invalid'
        browser_args = ['--headless=new', '--disable-background-networking', '--disable-component-update',
                        '--allow-loopback-in-peer-connection',
                        '--ignore-certificate-errors-spki-list=' + ','.join((spki, proxy_spki))]
        with TemporaryDirectory(dir=self.root, prefix='browser-') as temp:
            profile = Path(temp) / 'Profile'
            net_log = Path(temp) / 'network.json'
            if relay_only:
                browser_args.append(f'--log-net-log={net_log}')
            browser = self.isolated_browser(user_data_dir=profile,
                                 log_file=Path(temp) / 'chrome.log', extra_argv=browser_args)
            try:
                self.assertTrue(browser.start(), browser.startup_error)
                path = f'http://browser-proxy-fixture.invalid:{self.destination.server_port}'
                result = browser.activate('fixture-chain', proxy=chained['proxy'], url=path + '/chromium')
                self.assertTrue(result.get('ok'), result)
                target = browser.target_by_url('/chromium', timeout=15)
                self.assertIsNotNone(target)
                with browser.cdp_for(target) as cdp:
                    deadline = monotonic() + 8
                    while monotonic() < deadline:
                        if cdp.evaluate('document.body?.innerText?.trim()') == '127.0.0.3':
                            break
                        sleep(.1)
                    else:
                        self.fail('Browser did not show the controlled landing address')
                    self.assertIn(('127.0.0.3', '/chromium', False), self.exits)
                    secure = f'https://browser-proxy-fixture.invalid:{https_destination.server_port}/chromium-https'
                    reply = cdp.send('Page.navigate', {'url': secure})
                    self.assertIn('frameId', reply.get('result', {}), reply)
                    self.assertFalse(reply['result'].get('errorText'), reply)
                    deadline = monotonic() + 8
                    while monotonic() < deadline and ('127.0.0.3', '/chromium-https', False) not in self.exits:
                        sleep(.1)
                    self.assertIn(('127.0.0.3', '/chromium-https', False), self.exits)
                    ws_url = f'wss://browser-proxy-fixture.invalid:{https_destination.server_port}/chromium-wss'
                    ws_exit = cdp.evaluate('''new Promise((resolve, reject) => {
                      const ws = new WebSocket(%s);
                      ws.onmessage = event => resolve(event.data);
                      ws.onerror = () => reject(new Error("WebSocket fixture connection failed"));
                    })''' % json.dumps(ws_url), await_promise=True)
                    self.assertEqual(ws_exit, '127.0.0.3')
                    self.assertIn(('127.0.0.3', '/chromium-wss', False), self.exits)
                    self.assertEqual(self.landing_hits[-1][0], '127.0.0.2')
                    if relay_only:
                        self.assertTrue(cdp.evaluate('''(async () => {
                          const link = document.createElement("link");
                          link.rel = "dns-prefetch";
                          link.href = "//%s";
                          document.head.append(link);
                          await new Promise(resolve => setTimeout(resolve, 1200));
                          return true;
                        })()''' % prefetch_host, await_promise=True))
                        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                            udp.bind(('127.0.0.1', 0))
                            udp.setblocking(False)
                            udp_port = udp.getsockname()[1]
                            result = cdp.evaluate('''(async () => {
                              const peer = new RTCPeerConnection({iceServers: [
                                {urls: "stun:127.0.0.1:%d"}
                              ]});
                              const candidates = [];
                              peer.onicecandidate = e => {
                                if (e.candidate) candidates.push(e.candidate.candidate);
                              };
                              peer.createDataChannel("fixture");
                              try {
                                await peer.setLocalDescription(await peer.createOffer());
                                await new Promise(resolve => setTimeout(resolve, 2000));
                                return {candidates, supported: true};
                              } finally {
                                peer.close();
                              }
                            })()''' % udp_port, await_promise=True)
                            self.assertEqual(result, {'candidates': [], 'supported': True})
                            with self.assertRaises(BlockingIOError):
                                udp.recvfrom(1500)
                            outcome = cdp.evaluate('''(async () => {
                              const transport = new WebTransport("https://127.0.0.1:%d/fixture");
                              try {
                                return await Promise.race([
                                  transport.ready.then(() => "connected", () => "blocked"),
                                  new Promise(resolve => setTimeout(() => resolve("timeout"), 1500))
                                ]);
                              } finally {
                                transport.close();
                              }
                            })()''' % udp_port, await_promise=True)
                            self.assertEqual(outcome, 'blocked')
                            with self.assertRaises(BlockingIOError):
                                udp.recvfrom(1500)
                    self.stop_relays(chained['proxy'])
                    reply = cdp.send('Page.navigate', {'url': path + '/chromium-after-disconnect'})
                    self.assertTrue(reply.get('result', {}).get('errorText'), reply)
                    self.assertFalse(any(path == '/chromium-after-disconnect' for _, path, _ in self.exits))
                    if relay_only:
                        # Chromium normally bypasses configured proxies for IP loopback
                        # destinations. A relay-only environment must keep this browser
                        # request blocked too, even though the HTTP service is reachable.
                        reachable_locally = f'http://127.0.0.1:{self.destination.server_port}/loopback-after-disconnect'
                        reply = cdp.send('Page.navigate', {'url': reachable_locally})
                        self.assertTrue(reply.get('result', {}).get('errorText'), reply)
                        self.assertFalse(any(path == '/loopback-after-disconnect' for _, path, _ in self.exits))
                direct_url = f'http://127.0.0.1:{self.destination.server_port}'
                for env_id, route, base_url, endpoint, expected_ip in (
                    ('fixture-transit', transit_only, path, '/transit-only', '127.0.0.2'),
                    ('fixture-landing', landing_only, path, '/landing-only', '127.0.0.3'),
                    ('fixture-direct', direct, direct_url, '/direct', '127.0.0.1'),
                    ('fixture-http', http_routes['http'], path, '/http-only', '127.0.0.6'),
                    ('fixture-https', http_routes['https'], path, '/https-only', '127.0.0.6'),
                ):
                    with self.subTest(environment=env_id):
                        result = browser.activate(env_id, proxy=route['proxy'], url=base_url + endpoint)
                        self.assertTrue(result.get('ok'), result)
                        target = browser.target_by_url(endpoint)
                        self.assertIsNotNone(target)
                        expected = (expected_ip, endpoint, False)
                        with browser.cdp_for(target) as cdp:
                            deadline = monotonic() + 8
                            while monotonic() < deadline:
                                if cdp.evaluate('document.body?.innerText?.trim()') == expected_ip:
                                    break
                                sleep(.1)
                            else:
                                self.fail(f'Browser did not show the controlled exit for {env_id}')
                            self.assertIn(expected, self.exits)
                            if relay_only and env_id in http_servers:
                                server = http_servers[env_id]
                                server.shutdown()
                                server.server_close()
                                blocked_path = f'{endpoint}-local-after-disconnect'
                                reply = cdp.send('Page.navigate', {'url': direct_url + blocked_path})
                                self.assertTrue(reply.get('result', {}).get('errorText'), reply)
                                self.assertFalse(any(path == blocked_path for _, path, _ in self.exits))
                self.assertEqual(self.landing_hits[-1][0], '127.0.0.1')
                expected_http_hit = ('127.0.0.1', 'browser-proxy-fixture.invalid', self.destination.server_port)
                self.assertGreaterEqual(http_events.count(expected_http_hit), 2)
            finally:
                if browser.alive():
                    from contextlib import suppress
                    from _env_driver import Cdp
                    with suppress(OSError, TimeoutError, RuntimeError):
                        with Cdp(browser.browser_ws()) as cdp:
                            cdp.send('Browser.close', timeout=3)
                    try:
                        browser.proc.wait(timeout=20)
                    except subprocess.TimeoutExpired:
                        browser.stop()
            if relay_only:
                network = None
                deadline = monotonic() + 3
                while monotonic() < deadline:
                    try:
                        network = json.loads(net_log.read_text(encoding='utf-8'))
                        break
                    except (OSError, json.JSONDecodeError):
                        sleep(.1)
                if network is None:
                    self.fail('Chromium did not finish writing its network log')
                resolver_job = network['constants']['logEventTypes']['HOST_RESOLVER_MANAGER_JOB']
                self.assertFalse(any(event['type'] == resolver_job
                                     and prefetch_host in event.get('params', {}).get('host', '')
                                     for event in network['events']),
                                 'DNS prefetch created a local resolver job for a proxied destination')
