"""Reusable proxy definitions. Environment endpoints remain owned by Chromium.

A profile describes a route, never a running relay or a browser session. Existing
authenticated proxies are resolved back to their configured upstream. Direct
and system connections intentionally have no identity in the library.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets

from env_management import ManagementError, atomic_json, definition, revision
from local_account_vault import _dpapi


def route_key(record):
    """Internal equality, including credentials. Never expose this key or its hash."""
    f = record.get('landing') or {}
    return (record.get('node_id') or '', f.get('scheme', ''), f.get('host', '').casefold(),
            str(f.get('port', '')), f.get('username', ''), f.get('password', ''))


def address_key(record):
    # Warn even if another credential or transit node is used for the same exit.
    f = record.get('landing')
    if f:
        return ('exit', f['host'].casefold(), str(f['port']))
    return ('node', record.get('node_id'))


def route_from_settings(settings):
    if settings.get('node_id'):
        return {k: settings.get(k) for k in ('node_id', 'node_name', 'landing')}
    if settings.get('host'):
        return {'landing': settings}
    return None


def display_address(landing):
    if not landing:
        return ''
    host = landing['host']
    return ('[' + host + ']' if ':' in host else host) + ':' + str(landing['port'])


class ProxyProfiles:
    def __init__(self, manager, environments):
        self.manager = manager
        self.environments = environments
        self.settings = manager.proxy_settings
        self.path = manager.profile / 'proxy-profiles.dpapi.json'
        self.records = self._read()
        self.stored = set(self.records)
        self.bindings = {key: [] for key in self.records}
        self.by_env = {}
        self.by_route = {route_key(r): key for key, r in self.records.items()}
        self.nodes, self.warning = manager._proxy_node_status()
        # Resolve by actual endpoint, including old profiles and restored backups.
        endpoints = {r['proxy']: r for r in self.settings.read().values()}
        for env_id, env in environments.items():
            proxy = env.get('proxy')
            if not proxy or proxy in ('direct', 'system'):
                continue
            stored = endpoints.get(proxy)
            if stored:
                record = route_from_settings(stored.get('settings') or stored)
            else:
                f = self.settings.bare(proxy)
                if not f.get('host') or not f.get('port'):
                    continue
                f.pop('has_password', None)
                record = {'landing': {**f, 'proxy': proxy}}
            if not record:
                continue
            signature = route_key(record)
            key = self.by_route.get(signature)
            if not key:
                # A relay URL is a local endpoint. No private authentication
                # fields participate in the public id.
                key = 'p-' + hashlib.sha256(proxy.encode()).hexdigest()[:32]
                if key in self.records:
                    key = 'p-' + hashlib.sha256((proxy + ':' + env_id).encode()).hexdigest()[:32]
                self.records[key] = {**record, 'name': '', 'revision': 1}
                self.by_route[signature] = key
                self.bindings[key] = []
            self.by_env[env_id] = key
            self.bindings[key].append(env_id)

    def _read(self):
        if not self.path.exists():
            return {}
        try:
            doc = json.loads(self.path.read_text(encoding='utf-8'))
            if doc['version'] != 1:
                raise ValueError()
            raw = _dpapi(base64.b64decode(doc['ciphertext'], validate=True), protect=False)
            records = json.loads(raw)
            if not isinstance(records, dict) or any(
                    not isinstance(r, dict) or not (r.get('node_id') or r.get('landing'))
                    for r in records.values()):
                raise ValueError()
            return records
        except (KeyError, ValueError, TypeError, OSError) as exc:
            raise ManagementError('代理库无法读取，请检查本机加密资料。原记录已保留。', 409) from exc

    def _write(self, records):
        raw = json.dumps(records, ensure_ascii=False, separators=(',', ':')).encode()
        sealed = base64.b64encode(_dpapi(raw, protect=True)).decode('ascii')
        atomic_json(self.path, {'version': 1, 'ciphertext': sealed})

    def preserve(self, env_id):
        """Keep a previously environment-only profile when its last binding goes away."""
        key = self.by_env.get(env_id)
        if key and key not in self.stored:
            self._write(self.records)
            self.stored = set(self.records)

    def public(self, key):
        r = self.records[key]
        f = r.get('landing') or {}
        node_id = r.get('node_id') or ''
        node = self.nodes.get(node_id) or {}
        node_name = node.get('name') or r.get('node_name') or ''
        address = display_address(f)
        return {
            'library_id': key, 'revision': r['revision'],
            'name': r.get('name') or address or node_name or '中转代理',
            'automatic_name': not bool(r.get('name')),
            'address': address, 'node_name': node_name,
            'proxy_fields': {**{k: str(f.get(k, '')) for k in ('host', 'port', 'scheme', 'username')},
                             'has_password': bool(f.get('password'))},
            'proxy_route': {'transit': bool(node_id), 'node_id': node_id,
                            'node_name': node_name, 'landing': bool(f),
                            'node_available': bool(node.get('available'))},
        }

    def parse(self, payload, old=None):
        fields = payload.get('proxy_fields', {})
        route = payload.get('proxy_route', {'transit': False, 'landing': True})
        if not isinstance(fields, dict) or not isinstance(route, dict):
            raise ManagementError('请检查代理配置')
        original = (old or {}).get('landing') or {}
        # Retain a saved password only at the exact same endpoint and username.
        if (original.get('password') and not fields.get('password')
                and fields.get('password_action', 'keep') == 'keep'
                and str(fields.get('host', '')).strip('[]').casefold() == original['host'].casefold()
                and fields.get('port') == original['port']
                and fields.get('scheme', 'http') == original['scheme']
                and fields.get('username') == original['username']):
            fields = {**fields, 'password': original['password']}
        settings = self.settings.normalize_route(
            {'proxy_route': route, 'proxy_fields': fields}, 'direct',
            self.manager.proxy_nodes, environment_id='')
        record = route_from_settings(settings)
        if not record:
            raise ManagementError('请选择中转节点或填写落地代理，直连和系统代理无需入库')
        return record

    def resolve(self, record, env_id, original='direct'):
        """Prepare the target's own chain. Never reuse another environment's relay identity."""
        node_id = record.get('node_id') or ''
        return self.settings.normalize_route({
            'proxy_route': {'transit': bool(node_id), 'node_id': node_id,
                            'landing': bool(record.get('landing'))},
            'proxy_fields': {**(record.get('landing') or {}), 'password_action': 'replace'},
        }, original, self.manager.proxy_nodes, environment_id=env_id)

    def delete(self, key):
        if self.bindings[key]:
            raise ManagementError('请先从所有使用该代理的环境解绑，再删除代理', 409)
        self._write({k: r for k, r in self.records.items() if k != key})

    def save(self, payload, key=None):
        old = self.records.get(key)
        name = payload.get('name', '')
        if not isinstance(name, str) or len(name) > 120 or any(ch in name for ch in '\n\r\0'):
            raise ManagementError('代理名称最多 120 个字符')
        record = self.parse(payload, old)
        other = self.by_route.get(route_key(record))
        if other and other != key:
            raise ManagementError('代理库已有相同线路，请直接选择已有代理', 409,
                                  existing_id=other)
        if not key:
            key = 'p-' + secrets.token_hex(16)
        record.update(name=name.strip(), revision=(old or {}).get('revision', 0) + 1)
        changes = self.bindings.get(key, []) if old and route_key(old) != route_key(record) else []
        # Validate every destination before changing any live definition.
        updates = []
        for env_id in changes:
            original = self.environments[env_id]
            settings = self.resolve(record, env_id, original.get('proxy') or 'direct')
            endpoint = self.settings.prepare(settings)
            updates.append((original, endpoint))
        written = []
        try:
            for original, endpoint in updates:
                result = self.manager._save_definition(
                    {**definition(original), 'proxy': endpoint, 'revision': revision(original),
                     'allow_duplicate_name': True}, preserve_proxy=False)
                written.append((original, result['revision']))
            self._write({**self.records, key: record})
        except Exception as exc:
            # Never overwrite a concurrent change during compensation.
            failed = []
            for original, rev in reversed(written):
                try:
                    self.manager._save_definition(
                        {**definition(original), 'revision': rev, 'allow_duplicate_name': True},
                        preserve_proxy=False)
                except Exception:
                    failed.append(original['env_id'])
            if failed or getattr(exc, 'reply', {}).get('outcome_unknown'):
                raise ManagementError('部分环境的更新结果待核实，请刷新代理库检查绑定和线路', 503,
                                      outcome_unknown=True, check_environments=changes) from exc
            raise
        return {'ok': True, 'library_id': key, 'updated_environments': changes}
