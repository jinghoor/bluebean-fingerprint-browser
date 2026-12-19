"""Four-field proxy editor backed by encrypted, persistent local auth relays.

Only a loopback URL reaches Chromium. Credentials never enter envs.json,
configuration backups, command lines, relay state files or API list responses.
"""
from __future__ import annotations

import base64
import ipaddress
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

from local_account_vault import _dpapi
from _runtime_state import atomic_json, process_identity, startup_lock

_CHILDREN = {}
CORE_START_SECONDS = 18


class ProxySettings:
    def __init__(self, profile):
        self.profile = Path(profile)
        self.path = self.profile / 'network-proxies.dpapi.json'
        self.directory = self.profile / 'network-relays'
        self.lock = threading.RLock()

    def read(self):
        if not self.path.exists():
            return {}
        data = json.loads(self.path.read_text(encoding='utf-8'))
        if data.get('version') != 1:
            raise ValueError('代理凭据格式不兼容')
        return json.loads(_dpapi(base64.b64decode(data['ciphertext'], validate=True), protect=False))

    def write(self, entries):
        raw = json.dumps(entries, ensure_ascii=False).encode('utf-8')
        atomic_json(self.path, {'version': 1, 'ciphertext': base64.b64encode(_dpapi(raw, protect=True)).decode('ascii')})

    @staticmethod
    def bare(proxy):
        try:
            u = urlsplit(proxy)
            return {'host': u.hostname or '', 'port': str(u.port or (80 if u.scheme == 'http' else 443 if u.scheme == 'https' else '')),
                    'scheme': u.scheme, 'username': '', 'password': '', 'has_password': False}
        except ValueError:
            return {'host': '', 'port': '', 'username': '', 'password': '', 'has_password': False}

    def fields(self, proxy, entries=None):
        entries = self.read() if entries is None else entries
        record = next((r for r in entries.values() if r['proxy'] == proxy), None)
        if not record:
            return self.bare(proxy)
        settings = record.get('settings', record.get('landing') or {})
        return {**{k: str(settings.get(k, '')) for k in ('host', 'port', 'username')},
                'scheme': settings.get('scheme', ''), 'password': '', 'has_password': bool(settings.get('password'))}

    def route_fields(self, proxy, entries=None, library=None):
        entries = self.read() if entries is None else entries
        record = next((r for r in entries.values() if r['proxy'] == proxy and r.get('node_id')), None)
        if record:
            current = (library or {}).get(record['node_id'])
            return {'transit': True, 'node_id': record['node_id'], 'node_name': (current or {}).get('name', record['node_name']),
                    'node_available': bool(current and current['available']), 'landing': bool(record.get('landing'))}
        return {'transit': False, 'node_id': '', 'landing': bool(proxy not in ('', 'direct', 'system')),
                'unproxied': 'system' if proxy == 'system' else 'direct'}

    def normalize(self, fields, original='direct'):
        from env_management import ManagementError
        from lan_bridge import validate_proxy_config
        if not isinstance(fields, dict):
            raise ManagementError('代理配置无效', fields={'proxy': '请填写 IP、端口、用户和密码'})
        for key in ('host', 'port', 'username', 'password'):
            if not isinstance(fields.get(key, ''), str) or len(fields.get(key, '')) > 2048:
                raise ManagementError('代理配置无效', fields={'proxy': '代理内容无效或过长'})
        host, port = fields.get('host', '').strip(), fields.get('port', '').strip()
        username, password = fields.get('username', ''), fields.get('password', '')
        record = next((r for r in self.read().values() if r['proxy'] == original), {})
        old = record.get('settings', record.get('landing') or {})
        if not host and not port and not username and not password:
            return {'proxy': 'system' if original == 'system' and not fields.get('edited') else 'direct'}
        if not host or not port or not port.isascii() or not port.isdigit() or not 1 <= int(port) <= 65535:
            raise ManagementError('请检查代理配置', fields={'proxy': 'IP 和端口必须同时填写；端口为 1–65535'})
        # Keep the established scheme for existing proxies; new four-field entries use HTTP.
        scheme = fields.get('scheme') or old.get('scheme') or urlsplit(original).scheme or 'http'
        if scheme not in ('http', 'https', 'socks4', 'socks5'):
            raise ManagementError('不支持该代理协议', fields={'proxy': '请选择代理协议'})
        host = host.strip('[]')
        if ':' in host:
            try:
                host = str(ipaddress.IPv6Address(host))
            except ValueError:
                raise ManagementError('请检查代理配置', fields={'proxy': '请输入有效的 IP 或主机名'}) from None
        bare = f'{scheme}://{"["+host+"]" if ":" in host else host}:{int(port)}'
        try:
            bare = validate_proxy_config(bare)
        except ValueError as exc:
            raise ManagementError('请检查代理配置', fields={'proxy': str(exc)}) from None
        if (username and fields.get('password_action', 'keep') == 'keep' and not password
                and bare == old.get('proxy') and username == old.get('username')):
            password = old.get('password', '')
        if any(c in username + password for c in '\r\n\x00') or bool(username) != bool(password):
            raise ManagementError('请检查代理配置', fields={'proxy': '用户和密码须同时填写，或同时留空'})
        if username and (scheme == 'socks4' or ':' in username):
            raise ManagementError('请检查代理配置', fields={'proxy': '此代理认证格式不受支持'})
        if username and scheme == 'socks5' and (len(username.encode()) > 255 or len(password.encode()) > 255):
            raise ManagementError('请检查代理配置', fields={'proxy': 'SOCKS5 用户和密码各不能超过 255 字节'})
        return {'proxy': bare, 'scheme': scheme, 'host': host, 'port': str(int(port)), 'username': username, 'password': password}

    def normalize_route(self, payload, original, library, *, environment_id):
        from env_management import ManagementError
        from proxy_node_library import NodeImportError

        route = payload['proxy_route']
        if (not isinstance(route, dict) or type(route.get('transit')) is not bool
                or type(route.get('landing')) is not bool):
            raise ManagementError('代理线路设置无效', fields={'proxy': '请选择中转节点和落地代理'})
        landing = self.normalize(payload.get('proxy_fields', {}), original) if route['landing'] else None
        if landing and 'host' not in landing:
            raise ManagementError('请填写落地代理', fields={'proxy': '已开启落地代理，请填写地址和端口'})
        if not route['transit']:
            return landing or {'proxy': 'system' if route.get('unproxied') == 'system' else 'direct'}
        if landing and landing['scheme'] == 'socks4':
            raise ManagementError('双跳支持 SOCKS5、HTTP 和 HTTPS 落地代理', fields={'proxy': '请更换落地协议'})
        node_id = route.get('node_id')
        if not isinstance(node_id, str) or len(node_id) != 32:
            raise ManagementError('请选择中转节点', fields={'proxy': '已开启中转，请从节点库选择节点'})
        previous = next((record for record in self.read().values()
                         if record['proxy'] == original and record.get('node_id') == node_id
                         and record.get('environment_id') == environment_id), None)
        if previous and previous.get('landing') == landing:
            return {key: value for key, value in previous.items() if key != 'proxy'}
        try:
            record = library.node(node_id)
        except NodeImportError as exc:
            raise ManagementError(str(exc), fields={'proxy': str(exc)}) from None
        return {'proxy': 'direct', 'environment_id': environment_id, 'node_id': node_id, 'node_name': record['name'],
                'node': record['config'], 'landing': landing}

    def prepare(self, settings):
        if not settings.get('username') and not settings.get('node_id'):
            return settings['proxy']
        from env_management import ManagementError
        from environment_proxy_core import core_path
        if settings.get('node_id') and not core_path().is_file():
            message = '蓝豆内置代理组件缺失，请重新安装或构建蓝豆'
            raise ManagementError(message, 503, fields={'proxy': message})
        candidate = {k: v for k, v in settings.items() if k != 'proxy'} if settings.get('node_id') else settings
        with self.lock, startup_lock(self.profile / '.network-proxy.lock'):
            entries = self.read()
            for key, record in entries.items():
                saved = ({k: v for k, v in record.items() if k != 'proxy'} if record.get('node_id')
                         else record.get('settings'))
                if saved == candidate:
                    self.ensure(key, record)
                    return record['proxy']
            # Reserve the address briefly; the child must bind this exact port.
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            key = secrets.token_hex(16)
            if settings.get('node_id'):
                record = {**settings, 'proxy': f'socks5://127.0.0.1:{port}'}
            else:
                scheme = 'socks5' if settings['scheme'] == 'socks5' else 'http'
                record = {'settings': settings, 'proxy': f'{scheme}://127.0.0.1:{port}'}
            entries[key] = record
            self.write(entries)
            try:
                self.ensure(key, record)
            except ManagementError:
                del entries[key]
                self.write(entries)
                raise
            return record['proxy']

    def ensure(self, key, record):
        from _nowindow import console_python, detached_no_window, hidden_startup_info
        from env_management import ManagementError
        self.directory.mkdir(parents=True, exist_ok=True)
        state_file = self.directory / (key + '.json')
        with startup_lock(self.directory / (key + '.lock')):
            try:
                state = json.loads(state_file.read_text(encoding='utf-8'))
                identity = process_identity(state['pid'])
                if identity.get('alive') and identity.get('started') == state.get('started') and state.get('proxy') == record['proxy']:
                    with socket.create_connection(('127.0.0.1', urlsplit(record['proxy']).port), timeout=.2):
                        return
            except (OSError, ValueError, KeyError):
                pass
            state_file.unlink(missing_ok=True)
            child = subprocess.Popen([console_python(), str(Path(__file__).resolve()), '--serve', key, '--profile', str(self.profile)],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=detached_no_window(), startupinfo=hidden_startup_info())
            for pid, process in list(_CHILDREN.items()):
                if process.poll() is not None:
                    del _CHILDREN[pid]
            _CHILDREN[child.pid] = child
            deadline = time.monotonic() + (CORE_START_SECONDS + 3 if record.get('node_id') else 8)
            while time.monotonic() < deadline and child.poll() is None:
                try:
                    state = json.loads(state_file.read_text(encoding='utf-8'))
                    if state.get('pid') == child.pid and state.get('proxy') == record['proxy']:
                        return
                except (OSError, ValueError):
                    # A Windows atomic replace can briefly deny reads.
                    pass
                time.sleep(.025)
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)
            protocol = record.get('node', {}).get('type', '').upper()
            message = (f'中转代理服务启动失败，请检查 {protocol} 节点的协议、加密和传输参数'
                       if record.get('node_id') else '本机代理认证服务暂不可用')
            raise ManagementError(message, 503, fields={'proxy': message})

    def restore(self, proxies):
        wanted = set(proxies)
        restored = []
        if not self.path.exists():
            return restored
        with self.lock:
            for key, record in self.read().items():
                if record['proxy'] in wanted:
                    self.ensure(key, record)
                    restored.append(record['proxy'])
        return restored

    def serve(self, key):
        from fp_proxy import ProxySpec, Relay
        record = self.read()[key]
        if record.get('node_id'):
            self.serve_chain(key, record)
            return
        s = record['settings']
        relay = Relay(ProxySpec(mode=s['scheme'], host=s['host'], port=int(s['port']), username=s['username'], password=s['password']),
                      listen_port=urlsplit(record['proxy']).port)
        relay._start()
        identity = process_identity(os.getpid())
        atomic_json(self.directory / (key + '.json'), {'pid': os.getpid(), 'started': identity.get('started'), 'proxy': record['proxy']})
        try:
            while relay._thread.is_alive():
                relay._thread.join(timeout=60)
        finally:
            relay._stop()

    def serve_chain(self, key, record):
        from environment_proxy_core import start_core
        port = urlsplit(record['proxy']).port
        # Do not report ready if a different process already owns this port.
        with socket.socket() as listen_check:
            listen_check.bind(('127.0.0.1', port))
        child = start_core(record)
        try:
            deadline = time.monotonic() + CORE_START_SECONDS
            while child.poll() is None and time.monotonic() < deadline:
                try:
                    with socket.create_connection(('127.0.0.1', port), timeout=.2) as probe:
                        probe.sendall(b'\x05\x01\x00')
                        with probe.makefile('rb') as response:
                            if response.read(2) != b'\x05\x00':
                                raise OSError('SOCKS handshake failed')
                    break
                except OSError:
                    time.sleep(.05)
            else:
                return
            identity = process_identity(os.getpid())
            core_identity = process_identity(child.pid)
            atomic_json(self.directory / (key + '.json'),
                        {'pid': os.getpid(), 'started': identity.get('started'), 'proxy': record['proxy'],
                         'core_pid': child.pid, 'core_started': core_identity.get('started')})
            child.wait()
        finally:
            child.stdin.close()
            if child.poll() is None:
                try:
                    child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--serve', required=True)
    parser.add_argument('--profile', required=True)
    args = parser.parse_args()
    ProxySettings(args.profile).serve(args.serve)
