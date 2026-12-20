"""Per-profile, on-demand startup checks. Never scan inactive environments."""
from __future__ import annotations

import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from functools import lru_cache
import hashlib
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
import re
from pathlib import Path
import secrets
import subprocess
import threading
import time
from urllib.parse import parse_qs, urlsplit
import urllib.request

from _runtime_state import atomic_json, startup_lock

VERSION = 8
# Shared limits across active environments. A slow site must not hold up an IP
# lookup in this or another environment. No idle environment is scheduled.
_EXIT_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix='exit-check')
_SITE_POOL = ThreadPoolExecutor(max_workers=12, thread_name_prefix='site-check')
_RETRY_POOL = ThreadPoolExecutor(max_workers=3, thread_name_prefix='site-recheck')
CHECK_BUDGET = 22
SITES = [('Google', 'https://www.gstatic.com/generate_204'),
         ('Facebook', 'https://www.facebook.com/robots.txt'),
         ('Instagram', 'https://www.instagram.com/robots.txt'),
         ('TikTok', 'https://www.tiktok.com/robots.txt'),
         ('百度', 'https://www.baidu.com/robots.txt'),
         ('哔哩哔哩', 'https://www.bilibili.com/robots.txt')]
SITE_FALLBACKS = {'Facebook': 'https://m.facebook.com/'}
_SITE_URLS = frozenset(url for _, url in SITES).union(SITE_FALLBACKS.values())
_LOCAL_RANGES = tuple(map(ipaddress.ip_network, (
    '0.0.0.0/8', '10.0.0.0/8', '100.64.0.0/10', '172.16.0.0/12',
    '192.168.0.0/16', '198.18.0.0/15', '240.0.0.0/4', 'fc00::/7')))
EXIT_SOURCES = [('IPinfo', 'https://ipinfo.io/json'), ('IPIP', 'https://myip.ipip.net/')]
EXIT_FALLBACKS = [('ipify', 'https://api.ipify.org?format=json'),
                  ('ipify 双栈', 'https://api64.ipify.org?format=json'),
                  ('icanhazip', 'https://icanhazip.com/'),
                  ('3322', 'https://ip.3322.net/')]


def signature(row):
    return tuple(str(row.get(k, '')) for k in ('proxy', 'expected_exit_ip', 'ip_mode'))


def report_signature(row):
    return hashlib.sha256(json.dumps(signature(row), ensure_ascii=False).encode()).hexdigest()


@lru_cache(maxsize=1)
def platform_icons():
    path = Path(__file__).with_name('lan_seats') / 'lib/client.js'
    try:
        match = re.search(r'const PLATFORM_ICONS = (\{.*?\});', path.read_text(encoding='utf-8'), re.S)
        return json.loads(match.group(1)) if match else {}
    except (OSError, ValueError):
        return {}


def normalize_ip(value):
    value = str(value).strip()
    if '%' in value:
        raise ValueError('出口地址不能包含本机网卡标识')
    address = ipaddress.ip_address(value)
    return str(getattr(address, 'ipv4_mapped', None) or address)


def probe_system_url(url):
    """Use Windows Internet Settings, including PAC and bypass rules.

    Never substitute shell HTTP_PROXY variables for Chromium's system setting.
    A private WinINet session does not read or write the browser's cookies.
    """
    import ctypes as c
    from ctypes import wintypes as w
    started = time.monotonic()
    session = request = None
    try:
        api = c.WinDLL('wininet', use_last_error=True)
        api.InternetOpenW.argtypes = [w.LPCWSTR, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD]
        api.InternetOpenW.restype = w.HANDLE
        api.InternetSetOptionW.argtypes = [w.HANDLE, w.DWORD, c.c_void_p, w.DWORD]
        api.InternetOpenUrlW.argtypes = [w.HANDLE, w.LPCWSTR, w.LPCWSTR, w.DWORD, w.DWORD, c.c_size_t]
        api.InternetOpenUrlW.restype = w.HANDLE
        api.HttpQueryInfoW.argtypes = [w.HANDLE, w.DWORD, c.c_void_p, c.POINTER(w.DWORD), c.POINTER(w.DWORD)]
        api.InternetReadFile.argtypes = [w.HANDLE, c.c_void_p, w.DWORD, c.POINTER(w.DWORD)]
        api.InternetCloseHandle.argtypes = [w.HANDLE]
        session = api.InternetOpenW('BlueBean Environment Check', 0, None, None, 0)
        if not session:
            raise c.WinError(c.get_last_error())
        for option, value in ((2, 3000), (3, 1), (5, 7000), (6, 7000)):
            timeout = w.DWORD(value)
            if not api.InternetSetOptionW(session, option, c.byref(timeout), c.sizeof(timeout)):
                raise c.WinError(c.get_last_error())
        # Reload, do not cache, never use cookies, never display an OS dialog.
        request = api.InternetOpenUrlW(session, url, None, 0, 0x84080200, 0)
        if not request:
            raise c.WinError(c.get_last_error())
        status, length = w.DWORD(), w.DWORD(c.sizeof(w.DWORD))
        if not api.HttpQueryInfoW(request, 19 | 0x20000000, c.byref(status), c.byref(length), None):
            raise c.WinError(c.get_last_error())
        chunks, size = [], 0
        while url not in _SITE_URLS and size < 32768:
            buffer, received = c.create_string_buffer(min(8192, 32768-size)), w.DWORD()
            if not api.InternetReadFile(request, buffer, len(buffer), c.byref(received)):
                raise c.WinError(c.get_last_error())
            if not received.value:
                break
            chunks.append(buffer.raw[:received.value]);size += received.value
        return {'ok': 200 <= status.value < 400, 'status': status.value, 'reachable': True,
                'latency_ms': round((time.monotonic()-started)*1000),
                'body': b''.join(chunks).decode('utf-8', 'replace')}
    except (OSError, AttributeError) as exc:
        return {'ok': False, 'status': 0, 'reachable': False,
                'error': 'WindowsSystemProxy:' + str(getattr(exc, 'winerror', type(exc).__name__)),
                'latency_ms': round((time.monotonic()-started)*1000)}
    finally:
        if request:
            api.InternetCloseHandle(request)
        if session:
            api.InternetCloseHandle(session)


def probe_url(proxy, url):
    if proxy == 'system':
        return probe_system_url(url)
    import requests
    started = time.monotonic()
    try:
        with requests.Session() as session:
            session.trust_env = False
            proxy = proxy.replace('socks5://', 'socks5h://', 1).replace('socks4://', 'socks4a://', 1)
            # Explicit direct mode must never inherit HTTP_PROXY or system settings.
            session.proxies = {} if proxy in ('', 'direct') else {'http': proxy, 'https': proxy}
            session.max_redirects = 4
            response = session.get(url, timeout=(3, 5), allow_redirects=True, stream=True)
            try:
                # A site only needs to return headers. A slow body must not
                # turn a valid status into a timeout or occupy a worker.
                body = bytearray()
                if url not in _SITE_URLS:
                    for chunk in response.iter_content(4096):
                        body.extend(chunk[:32768-len(body)])
                        if len(body) == 32768 or time.monotonic() - started >= 8:
                            break
                return {'ok': 200 <= response.status_code < 400, 'status': response.status_code,
                        'reachable': True,
                        'latency_ms': round((time.monotonic() - started) * 1000),
                        'body': body.decode('utf-8', 'replace')}
            finally:
                response.close()
    except Exception as exc:
        return {'ok': False, 'status': 0, 'error': type(exc).__name__,
                'reachable': False,
                'latency_ms': round((time.monotonic() - started) * 1000)}


def exit_result(reply):
    """Accept structured IP responses, a bare address, or IPIP's explicit IP label.

    Never infer an exit from arbitrary numbers embedded in a block/error page.
    An unavailable geolocation service must not hide a valid public exit address.
    """
    if not reply.get('ok'):
        return None
    body = str(reply.get('body', '')).strip()
    candidate = None
    try:
        parsed = json.loads(body)
        if isinstance(parsed, dict):
            candidate = parsed
    except (ValueError, TypeError):
        pass
    if candidate is None:
        address = body
        match = re.fullmatch(r'当前\s*IP\s*[:：]\s*([^\s,，]+)(?:\s+来自于?\s*[:：]\s*([^<>]{1,256}))?', body)
        if match:
            address = match.group(1)
        candidate = {'ip': address}
        if match and match.group(2):
            parts = match.group(2).split()
            # IPIP returns free text. Only decompose its full four-field form.
            if len(parts) == 4:
                candidate.update(zip(('country', 'region', 'city', 'org'), parts))
            else:
                candidate['location'] = ' '.join(parts)
    try:
        if not isinstance(candidate.get('ip'), str):
            return None
        address = ipaddress.ip_address(normalize_ip(candidate['ip']))
        if (address.is_unspecified or address.is_loopback or address.is_multicast or
                address.is_link_local or getattr(address, 'is_site_local', False) or
                any(address in network for network in _LOCAL_RANGES)):
            return None
    except (ValueError, TypeError):
        return None
    geo = {k: ' '.join(candidate[k].split())[:160]
           for k in ('country', 'region', 'city', 'postal', 'timezone', 'org', 'hostname', 'location')
           if isinstance(candidate.get(k), str) and candidate[k].strip()}
    org = re.fullmatch(r'(AS[0-9]{1,10})(?:\s+(.+))?', geo.get('org', ''), re.I)
    if org:
        geo['asn'] = org[1].upper()
        if org[2]:
            geo['provider'] = org[2]
    loc = candidate.get('loc')
    if isinstance(loc, str) and re.fullmatch(r'-?\d{1,2}(?:\.\d+)?,\s*-?\d{1,3}(?:\.\d+)?', loc):
        lat, lon = map(float, loc.split(','))
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            geo.update(latitude=round(lat, 4), longitude=round(lon, 4))
    return {'ip': str(address), 'version': address.version, **geo, 'latency_ms': reply.get('latency_ms')}


def transient_site_failure(reply):
    """Retry a failed connection, never a site's HTTP restriction or bad URL."""
    if reply.get('ok') or reply.get('reachable') or reply.get('status'):
        return False
    error = str(reply.get('error', ''))
    return error in {'ConnectTimeout', 'ReadTimeout', 'Timeout', 'ConnectionError',
                     'ProxyError', 'ConnectionResetError', 'ConnectionRefusedError',
                     'RemoteDisconnected'} or error in {
                         'WindowsSystemProxy:' + str(code)
                         for code in (12002, 12007, 12029, 12030, 12031)}


def _exit_decision(row, geo, conflicting=False):
    if row.get('proxy', '').strip() in ('', 'direct'):
        return 'direct'
    if row.get('ip_mode') == 'dynamic':
        return 'dynamic'
    try:
        expected = normalize_ip(row.get('expected_exit_ip', ''))
    except ValueError:
        return 'unrecorded'
    return 'matched' if expected == geo['ip'] and not conflicting else 'mismatch'


def network_check(row, probe=probe_url, progress=None, *, exit_ready=None, cancelled=None):
    if row.get('restart_required'):
        error = ('环境重启未完成，请重试。' if row.get('restart_failed') else
                 '此环境的代理设置已更改。请重启此环境后重新检测。')
        return {'status': 'restart_required', 'error': error, 'probes': {}}
    proxy = row.get('proxy', '').strip()
    direct = proxy in ('', 'direct')
    expected_version = None
    if not direct and row.get('ip_mode') != 'dynamic':
        try:
            expected_version = ipaddress.ip_address(normalize_ip(row.get('expected_exit_ip'))).version
        except ValueError:
            pass
    started = time.monotonic()
    deadline = started + CHECK_BUDGET
    probes, exits, pending = {}, {}, {}
    responded = fallback = retry_started = resolved = False

    def submit(pool, kind, name, url, order=0):
        def run():
            if time.monotonic() >= deadline or (cancelled and cancelled.is_set()):
                return {'ok': False, 'error': 'Timeout'}
            return probe(proxy, url)
        pending[pool.submit(run)] = (kind, name, url, order)

    def submit_exits(sources):
        for rank, (name, url) in enumerate(sources):
            submit(_EXIT_POOL, 'exit', name, url, rank)

    def snapshot():
        # Resolve deterministically, irrespective of response order. Never mix
        # one address's geography with a second address on a multi-exit route.
        observations = sorted(exits.values(), key=lambda o: (o[2]['version'] != expected_version, o[0]))
        source = observations[0][1] if observations else ''
        geo = {}
        sources = []
        for _, name, data in observations:
            sources.append({'source': name, 'ip': data['ip'], 'version': data['version'],
                            'latency_ms': data.get('latency_ms')})
            if not geo or data['ip'] == geo['ip']:
                for field, value in data.items():
                    geo.setdefault(field, value)
        families = {}
        for observation in sources:
            families.setdefault(observation['version'], set()).add(observation['ip'])
        return {'geo': geo, 'exit_ip': geo.get('ip', ''), 'ip_source': source,
                'exit_sources': sources, 'ip_conflict': any(len(s) > 1 for s in families.values()),
                'probes': {name: dict(value) for name, value in probes.items()}}

    def collect(kind, name, url, order, reply):
        nonlocal responded
        responded = responded or bool(reply.get('reachable') or reply.get('ok') or reply.get('status'))
        if kind == 'exit':
            found = exit_result(reply)
            if found:
                exits[name] = (order, name, found)
            return
        previous = probes.get(name, {})
        item = {k: reply[k] for k in ('ok', 'reachable', 'error', 'status', 'latency_ms') if k in reply}
        item.update(attempts=2 if kind == 'retry' else 1,
                    reachable=bool(reply.get('reachable') or reply.get('ok') or reply.get('status')))
        if kind == 'retry':
            item.update(first_error=previous.get('error', ''), first_latency_ms=previous.get('latency_ms'),
                        recovered=bool(reply.get('ok')))
            if url == SITE_FALLBACKS.get(name):
                item['probe_host'] = urlsplit(url).hostname
        probes[name] = item

    submit_exits(EXIT_SOURCES)
    for name, url in SITES:
        submit(_SITE_POOL, 'site', name, url)
    try:
        while pending:
            if cancelled and cancelled.is_set():
                return {'status': 'cancelled', 'allowed': False}
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                for future, item in pending.items():
                    future.cancel()
                    collect(*item, {'ok': False, 'error': 'Timeout', 'status': 0})
                pending.clear()
                break
            done, _ = wait(pending, timeout=min(remaining, .35), return_when=FIRST_COMPLETED)
            if not done:
                continue
            for future in done:
                item = pending.pop(future)
                try:
                    reply = future.result()
                    if not isinstance(reply, dict):
                        raise ValueError('invalid probe result')
                except Exception as exc:
                    reply = {'ok': False, 'error': type(exc).__name__, 'status': 0}
                collect(*item, reply)
            if not resolved and not any(task[0] == 'exit' for task in pending.values()):
                if not exits and not fallback:
                    fallback = True
                    submit_exits(EXIT_FALLBACKS)
                else:
                    resolved = True
                    if exits and exit_ready:
                        ready = snapshot()
                        status = _exit_decision(row, ready['geo'], ready['ip_conflict'])
                        exit_ready({**ready, 'status': status, 'network_status': 'online',
                                    'allowed': status in ('direct', 'matched', 'dynamic')})
            # Only transient failures are retried, once, along the same route.
            if responded and not retry_started and len(probes) == len(SITES):
                retry_started = True
                retry = []
                for name, url in SITES:
                    site = probes[name]
                    if SITE_FALLBACKS.get(name) and site.get('error') == 'SSLError':
                        retry.append((name, SITE_FALLBACKS[name]))
                    elif transient_site_failure(site):
                        retry.append((name, url))
                if retry:
                    for name, _ in retry:
                        probes[name]['retrying'] = True
                    if progress:
                        progress(snapshot())
                    delay = min(.25, max(0, deadline - time.monotonic()))
                    if cancelled is not None:
                        if cancelled.wait(delay):
                            return {'status': 'cancelled', 'allowed': False}
                    else:
                        time.sleep(delay)
                    for name, url in retry:
                        submit(_RETRY_POOL, 'retry', name, url)
            if progress:
                progress(snapshot())
    finally:
        for future in pending:
            future.cancel()
    connected = bool(exits) or responded
    result = {**snapshot(), 'network_status': 'online' if connected else 'unreachable',
              'checking_network': False, 'checked_at': time.time(),
              'elapsed_ms': round((time.monotonic() - started) * 1000),
              'expected_exit_ip': row.get('expected_exit_ip', '')}
    if not exits:
        message = ('网络已连通，但出口 IP 查询服务暂不可用，请重新检测。' if connected else
                   '当前环境的网络检测未能连通，无法取得出口 IP，请检查网络后重试。')
        result.update(ip_error='ip_lookup_failed' if connected else 'network_unreachable')
        if direct:
            return {**result, 'status': 'direct', 'allowed': True, 'warning': message}
        return {**result, 'status': 'error', 'error': message, 'allowed': False}
    status = _exit_decision(row, result['geo'], result['ip_conflict'])
    return {**result, 'status': status, 'allowed': status in ('direct', 'matched', 'dynamic')}


class StartupChecks:
    def __init__(self, profile, command=None, probe=probe_url, account_store=None, account_command=None):
        self.profile = Path(profile)
        self.command = command or self._command
        self.probe = probe
        self.lock = threading.RLock()
        self.changed = threading.Condition(self.lock)
        # Serialize launch, approval and closure per environment. Never block
        # unrelated status requests on Chromium IPC or filesystem I/O.
        self.operations = [threading.RLock() for _ in range(64)]
        self.jobs = {}
        if account_store is None:
            import env_cli
            from environment_accounts import AccountStore
            from local_account_vault import LocalAccountVault
            account_store = AccountStore(LocalAccountVault(
                env_cli.resolve_profile_dir(self.profile) / 'env-account-vault.dpapi.json'))
        self.account_store = account_store
        self.account_command = account_command or self._account_command
        self.account_open_lock = threading.Lock()

    def _account_command(self, payload):
        from bluebean_paths import DATA_ROOT
        state = json.loads((DATA_ROOT / '.lan-bridge.json').read_text(encoding='utf-8'))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        headers = {'Authorization': 'Bearer ' + state['token']}
        with opener.open(urllib.request.Request(f"http://127.0.0.1:{int(state['port'])}/v1/health",
                         headers=headers), timeout=3) as reply:
            health = json.load(reply)
        if (not health.get('ok') or Path(health.get('profile_root', '')).resolve() != self.profile.resolve()
                or Path(health.get('app_root', '')).resolve() != Path(__file__).resolve().parent):
            raise ValueError('账号服务未连接到当前环境，请重新启动浏览器。')
        request = urllib.request.Request(f"http://127.0.0.1:{int(state['port'])}/v1/lan/manage/accounts",
            data=json.dumps(payload).encode('utf-8'), headers={**headers, 'Content-Type':'application/json'})
        with opener.open(request, timeout=25) as reply:
            result = json.load(reply)
        if not result.get('ok'):
            raise ValueError(result.get('error', '账号网站未能打开，请重试。'))
        return result

    def account_owner(self, env):
        for parent, bucket in self.account_store.metadata().items():
            if any(a.get('session_env_id') == env for a in bucket.get('accounts', [])):
                return parent
        return env

    def accounts(self, env, key):
        row = self.inspect(env, key)
        owner = self.account_owner(env)
        rows = self.account_store.list(owner)
        # The parent environment may show its complete saved account list. An
        # account's dedicated session environment must only expose that one
        # account, otherwise a child session could enumerate sibling accounts.
        if owner != env:
            rows = [a for a in rows if a.get('session_env_id') == env]
        # The installed icons do not change during a service's lifetime.
        icons = platform_icons()
        public = []
        from environment_accounts import catalog
        platforms = {p['name'].lower(): p for p in catalog()}
        for account in rows:
            item = {k: account.get(k, '') for k in
                    ('account_id', 'platform_id', 'platform', 'username', 'login', 'label', 'url', 'site')}
            status = account.get('status')
            item['status'] = status if status in ('user_confirmed', 'login_required',
                                                   'verification_required', 'saved') else 'unknown'
            recorded = account.get('status_at')
            if isinstance(recorded, (int, float)) and 0 < recorded <= time.time() + 60:
                item['status_at'] = recorded
            inferred = platforms.get(str(item['platform']).lower(), {})
            icon = item['platform_id'] if item['platform_id'] in icons and item['platform_id'] != 'custom' else inferred.get('id', 'custom')
            item.update(has_password=bool(account.get('has_password')),
                        has_otp=bool(account.get('has_otp')),
                        icon=icons.get(icon, icons.get('custom', '')))
            item['can_open'] = bool(item['url'] or inferred.get('url'))
            public.append(item)
        return {'ok': True, 'accounts': public, 'allowed': bool(row.get('unlocked')),
                'env_id': env, 'owner_env_id': owner}

    def account_action(self, env, key, action, account_id, field='password'):
        row = self.inspect(env, key)
        owner = self.account_owner(env)
        account = self.account_store.get(owner, account_id)
        if owner != env and account.get('session_env_id') != env:
            raise ValueError('此账号不属于当前会话环境，请刷新账号列表')
        if action == 'credential':
            if field != 'password':
                raise ValueError('此页面仅允许查看密码，不返回验证器密钥。')
            if not account.get('password'):
                raise ValueError('此账号尚未保存密码，请在“我的环境”中编辑账号。')
            # This is deliberately a single-field, short-lived response. The
            # account list and 2FA endpoint never return the password or OTP
            # secret, and this value is never written to the audit/state files.
            now = time.time()
            return {'ok': True, 'field': 'password', 'value': account['password'],
                    'server_time': now, 'expires_at': now + 15}
        if action == 'totp':
            if not account.get('otp_secret'):
                raise ValueError('此账号尚未设置 2FA 验证器密钥，请在“我的环境”中编辑账号。')
            from environment_accounts import totp
            now = time.time()
            return {'ok': True, **totp(account['otp_secret'], now=now), 'server_time': now}
        if action != 'open':
            raise ValueError('账号操作无效。')
        if not row.get('unlocked') or row.get('restart_required') or row.get('restarting'):
            raise ValueError('请先完成当前环境的代理检测和风险确认，再打开账号网站。')
        from environment_accounts import catalog
        platform = next((p for p in catalog() if p['id'] == account.get('platform_id') or
                         p['name'].lower() == str(account.get('platform', '')).lower()), {})
        url = account.get('url') or platform.get('url', '')
        parsed = urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError('请先在“我的环境”中为此账号补充有效网站地址。')
        if not self.account_open_lock.acquire(blocking=False):
            raise ValueError('另一个账号正在打开，请稍后重试。')
        try:
            # Existing account service preserves its dedicated Cookie/session partition.
            reply = self.account_command({'env_id': owner, 'account_id': account_id, 'action': 'open'})
            if reply.get('session_env_id') == env:
                opened = self.command({'command': 'newtab', 'env_id': env, 'url': url})
                if not opened.get('ok'):
                    raise ValueError('账号网站未能打开，请重试。')
            return reply
        finally:
            self.account_open_lock.release()

    def inherited_check(self, env, row):
        """An account partition may reuse its own verified parent's network check."""
        owner = self.account_owner(env)
        if owner == env or row.get('restart_required') or row.get('restarting'):
            return None
        with self.lock:
            parents = [(k, v) for k, v in self.jobs.items()
                       if k[0] == owner and v['result'].get('unlocked') and
                       v['result'].get('exit_ip') and not v['result'].get('ip_conflict')]
        for (parent, key), job in reversed(parents):
            try:
                current = self.inspect(parent, key)
            except (ValueError, OSError):
                continue  # Parent closed; the account must run its own check.
            if (not current.get('unlocked') or current.get('restart_required') or current.get('restarting') or
                    signature(current) != job['signature'] or signature(row) != signature(current)):
                continue
            result = {k: v for k, v in job['result'].items()
                      if k not in ('unlocked', 'decision', 'auto_open_url')}
            proxy = row.get('proxy', '')
            status = 'direct' if proxy in ('', 'direct') else 'dynamic' if row.get('ip_mode') == 'dynamic' else 'matched'
            if status == 'matched' and _exit_decision(row, result['geo']) != 'matched':
                if job['result'].get('decision') != 'continue_once':
                    continue
                status = 'mismatch'
            account = next((a for a in self.account_store.list(owner) if a.get('session_env_id') == env), None)
            if not account:
                return None
            from environment_accounts import catalog
            platform = next((p for p in catalog() if p['name'].lower() == str(account.get('platform', '')).lower()), {})
            url = account.get('url') or platform.get('url', '')
            parsed = urlsplit(url)
            if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
                return None
            return {**result, 'status': status, 'allowed': True, 'inherited': True, 'auto_open_url': url}
        return None

    def _command(self, payload):
        import env_cli
        return env_cli.send(env_cli.resolve_profile_dir(self.profile), payload, 6)

    def inspect(self, env, key, recheck=False):
        from local_account_vault import valid_env_id
        if (not valid_env_id(env) or not isinstance(key, str) or
                not re.fullmatch(r'[a-zA-Z0-9_-]{24,128}', key)):
            raise ValueError('检测入口无效，请重新启动此环境。')
        request = {'command': 'startup-check', 'action': 'inspect', 'env_id': env, 'key': key}
        if recheck:
            request['recheck'] = True
        row = self.command(request)
        if not row.get('ok') and row.get('error') not in ('startup_check_expired', 'expired'):
            raise OSError('浏览器暂时未响应，请稍后重试。')
        if not row.get('ok') or row.get('env_id') != env:
            raise ValueError('检测入口已过期，请重新启动此环境。')
        return row

    def _operation(self, env):
        return self.operations[hash(str(env)) % len(self.operations)]

    def _notify(self, job):
        job['revision'] += 1
        self.changed.notify_all()

    def _discard(self, identity):
        job = self.jobs.pop(identity, None)
        if job:
            job['cancelled'].set()
            self._notify(job)

    @staticmethod
    def _state(row):
        if row.get('restarting'):
            return {'ok': True, 'status': 'restarting', 'display_name': row.get('display_name')}
        if row.get('restart_required'):
            return {'ok': True, **network_check(row), 'display_name': row.get('display_name')}

    def _cached(self, row, now):
        env = row['env_id']
        try:
            path = self.profile / 'env-check' / f'{env}.json'
            if path.stat().st_size > 65536:
                return None
            saved = json.loads(path.read_text(encoding='utf-8'))
            if (isinstance(saved, dict) and saved.get('check_version') == VERSION and
                    saved.get('env_id') == env and saved.get('signature') == report_signature(row) and
                    not saved.get('checking_network') and saved.get('unlocked') is True and
                    0 <= now - float(saved.get('checked_at', 0)) <= 300 and
                    saved.get('decision') in ('pass', 'continue_once', 'dynamic', 'baseline') and
                    saved.get('status') in ('direct', 'dynamic', 'matched', 'mismatch', 'unrecorded') and
                    isinstance(saved.get('probes'), dict) and isinstance(saved.get('geo'), dict)):
                keys = ('status', 'geo', 'probes', 'exit_ip', 'decision', 'ip_source', 'exit_sources',
                        'network_status', 'warning', 'ip_error', 'ip_conflict', 'checked_at', 'elapsed_ms')
                return {**{k: saved[k] for k in keys if k in saved}, 'unlocked': True,
                        'allowed': True, 'checking_network': False}
        except (OSError, ValueError, TypeError):
            pass
        return None

    def start(self, env, key, force=False):
        identity = (env, key)
        with self._operation(env):
            row = self.inspect(env, key)
            now = time.time()
            with self.lock:
                for other, job in list(self.jobs.items()):
                    if ((other[0] == env and other != identity) or
                            (now - job['created_at'] >= 3600 and not job['result'].get('checking_network'))):
                        self._discard(other)
                state = self._state(row)
                if state:
                    self._discard(identity)
                    return state
                previous = self.jobs.get(identity)
                if (previous and signature(row) == previous['signature'] and
                        previous['result'].get('status') not in ('error', 'stale') and
                        (not previous['result'].get('unlocked') or row.get('unlocked')) and
                        (previous['result'].get('checking_network') or
                         (not force and now - previous['created_at'] < 300))):
                    previous['row']['display_name'] = row.get('display_name', env)
                    return self.public(previous)
                self._discard(identity)
            cached = self._cached(row, now) if row.get('unlocked') and not force else None
            if not cached and row.get('unlocked') and row.get('proxy', '').strip() not in ('', 'direct'):
                # A duplicate click while the platform checks finish must not
                # revoke an approval with an identical check already in flight.
                row = self.inspect(env, key, recheck=True)
                state = self._state(row)
                if state:
                    return state
            job = {'signature': signature(row), 'row': dict(row), 'revision': 1,
                   'receipt': secrets.token_urlsafe(24), 'created_at': now, 'cancelled': threading.Event(),
                   'result': cached or {'status': 'checking', 'checking_network': True}}
            with self.lock:
                self.jobs[identity] = job
                first = self.public(job)
            if not cached:
                threading.Thread(target=self._run, args=(identity, job), daemon=True,
                                 name='environment-startup-check').start()
            return first

    @staticmethod
    def public(job):
        row = job['row']
        proxy = row.get('proxy', '').strip()
        route = 'direct' if proxy in ('', 'direct') else 'system' if proxy == 'system' else 'proxy'
        return {'ok': True, 'env_id': row['env_id'], 'display_name': row.get('display_name') or row['env_id'],
                'ip_mode': row.get('ip_mode', 'static'), 'expected_exit_ip': row.get('expected_exit_ip', ''),
                'route': route, 'sites': [name for name, _ in SITES], 'revision': job['revision'],
                'receipt': job['receipt'], **job['result']}

    def _report(self, env, job):
        # Never persist a launch key, a destination, a proxy URL or account data.
        with self.lock:
            report = {k: v for k, v in job['result'].items() if k not in ('auto_open_url', 'inherited')}
        if report.get('checking_network') or not report.get('unlocked'):
            return
        try:
            atomic_json(self.profile / 'env-check' / f'{env}.json', {
                'env_id': env, 'reported_at': time.time(), 'check_version': VERSION,
                'signature': report_signature(job['row']),
                'ip_mode': job['row'].get('ip_mode', 'static'), **report})
        except OSError:
            with self.lock:
                job['result']['warning'] = '已放行，但本次检测记录未能保存。'
                self._notify(job)

    def _run(self, identity, job):
        env, key = identity
        cancelled = job['cancelled']
        original = dict(job['row'])
        try:
            proxy = original.get('proxy', '').strip()
            if urlsplit(proxy).hostname == '127.0.0.1':
                from env_cli import resolve_profile_dir
                from environment_proxy import ProxySettings
                ProxySettings(resolve_profile_dir(self.profile)).restore([proxy])

            def progress(partial):
                with self.lock:
                    if self.jobs.get(identity) is job:
                        job['result'].update(partial, checking_network=True)
                        self._notify(job)

            def ready(partial):
                if cancelled.is_set():
                    return
                # Child sessions still probe their own exit. Never copy a
                # parent's approval onto another exit or an ambiguous route.
                inherited = None
                if partial.get('exit_ip') and not partial.get('ip_conflict'):
                    inherited = self.inherited_check(env, original)
                if inherited and inherited.get('exit_ip') == partial['exit_ip']:
                    partial.update(allowed=True, inherited=True, auto_open_url=inherited['auto_open_url'])
                with self._operation(env):
                    if cancelled.is_set():
                        return
                    progress(partial)
                    if partial.get('allowed') and not job['result'].get('unlocked'):
                        action = 'continue_once' if partial['status'] == 'mismatch' else 'pass'
                        self.decide(env, key, action, job['receipt'], navigate=False)

            if proxy in ('', 'direct'):
                ready({'status': 'direct', 'allowed': True})
            result = network_check(original, self.probe, progress, exit_ready=ready, cancelled=cancelled)
            with self._operation(env):
                if cancelled.is_set():
                    return
                if result.get('allowed') and not job['result'].get('unlocked'):
                    ready(result.copy())
                current = self.inspect(env, key)
                if (current.get('restart_required') or current.get('restarting') or
                        signature(current) != job['signature'] or
                        (job['result'].get('unlocked') and not current.get('unlocked'))):
                    raise ValueError('环境代理或 IP 设置已改变，请重新检测。')
                with self.lock:
                    if self.jobs.get(identity) is not job:
                        return
                    result.pop('expected_exit_ip', None)
                    job['result'].update(result)
                    if job['result'].get('unlocked'):
                        job['result']['allowed'] = True
                self._report(env, job)
                with self.lock:
                    self._notify(job)
        except Exception as exc:
            with self.lock:
                if self.jobs.get(identity) is job:
                    job['result'] = {'status': 'error', 'checking_network': False,
                                     'error': '检测服务暂时不可用，或环境设置已改变，请重新检测。'}
                    self._notify(job)

    def status(self, env, key, revision=None, receipt=''):
        identity = (env, key)
        if isinstance(revision, int) and isinstance(env, str) and isinstance(key, str):
            with self.changed:
                job = self.jobs.get(identity)
                if (job and job['receipt'] == receipt and job['result'].get('checking_network')
                        and job['revision'] == revision):
                    self.changed.wait_for(lambda: job['revision'] != revision, timeout=1.5)
        with self._operation(env):
            current = self.inspect(env, key)
            state = self._state(current)
            if state:
                return state
            with self.lock:
                job = self.jobs.get(identity)
                if not job:
                    return {'ok': True, 'status': 'idle', 'display_name': current.get('display_name', env)}
                if (signature(current) != job['signature'] or
                        (job['result'].get('unlocked') and not current.get('unlocked'))):
                    self._discard(identity)
                    return {'ok': True, 'status': 'stale', 'error': '环境配置已改变，请重新检测。'}
                return self.public(job)

    def decide(self, env, key, action, receipt='', navigate=True):
        with self._operation(env):
            row = self.inspect(env, key)
            if action in ('close', 'restart'):
                if action == 'restart' and not (row.get('restart_required') or row.get('restarting')):
                    raise ValueError('当前环境代理已生效，请重新检测。')
                reply = self.command({'command': 'startup-check', 'env_id': env, 'key': key, 'action': action})
                if not reply.get('ok'):
                    raise ValueError('未能完成操作，请重新启动此环境。')
                with self.lock:
                    self._discard((env, key))
                return {'ok': True}
            if row.get('restart_required') or row.get('restarting'):
                raise ValueError('请完成环境重启后重新检测。')
            with self.lock:
                job = self.jobs.get((env, key))
                if (not job or not isinstance(receipt, str) or not receipt.isascii() or
                        not secrets.compare_digest(receipt, job['receipt'])):
                    raise ValueError('检测结果已过期，请重新检测。')
                if signature(row) != job['signature'] or time.time() - job['created_at'] > 300:
                    raise ValueError('检测结果或环境配置已改变，请重新检测。')
                result = job['result']
                permitted = {'matched': ('pass',), 'dynamic': ('pass',), 'direct': ('pass',),
                             'mismatch': ('continue_once', 'dynamic'), 'unrecorded': ('baseline', 'dynamic')}
                if (result.get('unlocked') or action not in permitted.get(result.get('status'), ()) or
                        (action == 'baseline' and result.get('ip_conflict'))):
                    raise ValueError('当前检测结果不允许此操作，请重新检测或关闭环境。')
            reply = self.command({'command': 'startup-check', 'env_id': env, 'key': key,
                                  'action': 'unlock', 'decision': action, 'navigate': False,
                                  'exit_ip': result.get('exit_ip', ''), 'ip_mode': row.get('ip_mode', 'static'),
                                  'proxy': row.get('proxy', ''), 'expected_exit_ip': row.get('expected_exit_ip', '')})
            if not reply.get('ok'):
                raise ValueError('检测结果或环境配置已改变，请重新检测。')
            with self.lock:
                if action == 'dynamic':
                    job['row']['ip_mode'] = 'dynamic'
                elif action == 'baseline':
                    job['row']['expected_exit_ip'] = result['exit_ip']
                job['signature'] = signature(job['row'])
                result.update(unlocked=True, allowed=True, decision=action)
                self._notify(job)
            self._report(env, job)
            return {'ok': True, 'allowed': True, 'destination': row.get('destination', '') if navigate else '',
                    'warning': result.get('warning', '')}


def make_server(profile, port=0, command=None, probe=probe_url, account_store=None, account_command=None):
    checks = StartupChecks(profile, command, probe, account_store, account_command)

    class Handler(BaseHTTPRequestHandler):
        timeout = 12

        def handle(self):
            try:
                super().handle()
            except (ConnectionError, TimeoutError):
                pass  # A closed environment may reset an idle browser connection.

        def log_message(self, *args):
            pass

        def send(self, value, status=200, html=False, javascript=False):
            body = value if html or javascript else json.dumps(value, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'text/javascript; charset=utf-8' if javascript else 'text/html; charset=utf-8' if html else 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            try:
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionError):
                pass  # Closing the environment can close its pending HTTP request.

        def do_GET(self):
            parsed = urlsplit(self.path)
            if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}':
                return self.send({'ok': False}, 403)
            if parsed.path == '/health':
                return self.send({'ok': True, 'version': VERSION, 'profile': str(Path(profile).resolve()),
                                  'app': str(Path(__file__).resolve().parent), 'pid': os.getpid()})
            if parsed.path == '/client.js':
                return self.send(Path(__file__).with_name('env_check.js').read_bytes(), javascript=True)
            query = parse_qs(parsed.query)
            env, key = query.get('env', [''])[0], query.get('key', [''])[0]
            try:
                if parsed.path in ('/check', '/'):
                    if parsed.path == '/check':
                        if parsed.query:
                            return self.send({'ok': False}, 400)
                        env = self.headers.get('X-BlueBean-Environment', '')
                        key = self.headers.get('X-BlueBean-Check', '')
                    # The old entry point is accepted for installations being
                    # upgraded. New windows never put launch data in the URL.
                    checks.inspect(env, key)
                    page = Path(__file__).with_name('env_check.html').read_bytes()
                    context = (f'<meta id="check-context" data-env="{escape(env, quote=True)}" '
                               f'data-key="{escape(key, quote=True)}">').encode('ascii')
                    return self.send(page.replace(b'<!--CHECK_CONTEXT-->', context, 1), html=True)
                self.send({'ok': False, 'error': 'not found'}, 404)
            except ValueError as exc:
                self.send({'ok': False, 'error': str(exc)}, 409)
            except OSError:
                self.send({'ok': False, 'error': '检测服务暂时不可用，请刷新页面。'}, 503)

        def do_POST(self):
            origin = f'http://127.0.0.1:{self.server.server_port}'
            if self.headers.get('Host') != urlsplit(origin).netloc or self.headers.get('Origin') != origin:
                return self.send({'ok': False, 'error': 'origin rejected'}, 403)
            if self.headers.get_content_type() != 'application/json':
                return self.send({'ok': False}, 415)
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 8192:
                    return self.send({'ok': False}, 413)
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError('请求格式无效')
                env, key = data.get('env', ''), data.get('key', '')
                if self.path == '/check':
                    return self.send(checks.start(env, key, force=data.get('force') is True))
                if self.path == '/status':
                    return self.send(checks.status(env, key, data.get('revision'), data.get('receipt', '')))
                if self.path == '/decision':
                    return self.send(checks.decide(env, key, data.get('action'), data.get('receipt', '')))
                if self.path == '/accounts':
                    return self.send(checks.accounts(env, key))
                if self.path == '/account':
                    if not isinstance(data.get('account_id'), str):
                        raise ValueError('请选择当前环境的账号。')
                    return self.send(checks.account_action(env, key, data.get('action'), data.get('account_id'), data.get('field', 'password')))
                self.send({'ok': False}, 404)
            except ValueError as exc:
                self.send({'ok': False, 'error': str(exc)}, 409)
            except (OSError, RuntimeError):
                self.send({'ok': False, 'error': '本地检测服务暂时不可用，请稍后重试。'}, 503)

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    server.checks = checks
    return server


def ensure_service(profile):
    from _nowindow import console_python, detached_no_window, hidden_startup_info
    profile = Path(profile).resolve()
    state_file = profile / '.env-check-service.json'
    def health():
        try:
            state = json.loads(state_file.read_text(encoding='utf-8'))
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(f"http://127.0.0.1:{int(state['port'])}/health", timeout=0.3) as response:
                row = json.load(response)
            if (row.get('version') == VERSION and row.get('profile') == str(profile)
                    and row.get('app') == str(Path(__file__).resolve().parent)):
                return state
        except (OSError, ValueError, KeyError):
            pass
        return None
    with startup_lock(profile / '.env-check-service.lock', timeout=6):
        state = health()
        if state:
            return state
        log_path = profile / 'logs' / 'environment-startup-check.log'
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open('ab') as log:
            child = subprocess.Popen([console_python(), '-B', str(Path(__file__).resolve()), '--profile', str(profile)],
                cwd=str(Path(__file__).resolve().parent), stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                creationflags=detached_no_window(), startupinfo=hidden_startup_info())
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            state = health()
            if state and state.get('pid') == child.pid:
                return state
            if child.poll() is not None:
                break
            time.sleep(0.04)
        if child.poll() is None:
            child.terminate()
        raise RuntimeError('环境检测服务未能启动，请重试启动浏览器。')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--profile', type=Path, required=True)
    parser.add_argument('--port', type=int, default=0)
    args = parser.parse_args()
    server = make_server(args.profile, port=args.port)
    atomic_json(args.profile / '.env-check-service.json', {'port': server.server_port, 'pid': os.getpid(), 'version': VERSION})
    server.serve_forever()


if __name__ == '__main__':
    main()
