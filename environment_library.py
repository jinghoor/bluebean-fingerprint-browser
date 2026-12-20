"""Account and proxy libraries for the local, authenticated workspace.

All binding decisions are made from the latest environment definitions under
the management and account locks. Lists never contain credentials, account
session ids, relay secrets or node configurations. The DSH tool schema does
not expose this private workspace API.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from urllib.parse import urlsplit

from env_management import ManagementError, definition, revision, session_owners
from proxy_profiles import ProxyProfiles, address_key, display_address, route_from_settings, route_key


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode()).hexdigest()[:32]


def account_key(row):
    platform = row.get('platform_id') or 'custom'
    if platform == 'custom':
        platform = urlsplit(row.get('url') or '').hostname or row.get('platform') or 'custom'
    return platform.casefold(), row.get('login', '').strip().casefold()


def _account_copy(row):
    return {k: v for k, v in row.items() if k not in ('session_env_id', 'status_at', 'status')}


def import_accounts(store, groups, unbound):
    """Import links within a verified package only. Never trust an external
    library id to refer to existing local credentials, or import session ids.
    Older encrypted exports have no unbound list or shared identifiers.
    """
    data = store.read()
    spare = store.unbound(secrets=True)
    local = {account_key(r) for b in data.values() for r in b['accounts']}
    local.update(account_key(r) for r in spare)
    imported, results = {}, []
    for env, accounts in [*groups.items(), (None, unbound)]:
        target = data.get(env, {'accounts': []})['accounts'] if env else spare
        ids = {r['account_id'] for r in target}
        identities = {account_key(r) for r in target}
        for account in accounts:
            aid = account.get('account_id') if isinstance(account, dict) else None
            item = {'env_id': env or '', 'account_id': aid if isinstance(aid, str) else '',
                    'label': env or '未绑定账号', 'ok': False}
            results.append(item)
            if not isinstance(aid, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', aid):
                item['error'] = '账号编号格式无效'
                continue
            if aid in ids:
                item['error'] = '已有同编号账号，保留本机资料'
                continue
            try:
                clean, _ = store.clean({**account, 'password_action':'replace',
                                        'otp_secret_action':'replace'}, {}, aid)
                identity = account_key(clean)
                external = account.get('library_id')
                if identity in local or identity in identities:
                    item['error'] = '账号库已存在同一账号，请从账号库选择，原记录已保留'
                    continue
                if external is not None:
                    if not isinstance(external, str) or not re.fullmatch(r'a-[a-f0-9]{32}', external):
                        raise ValueError()
                    # Only identical payloads in this package may share a new key.
                    signature = tuple(clean.get(k, '') for k in (
                        'login', 'platform_id', 'platform', 'username', 'url', 'site',
                        'label', 'password', 'otp_secret'))
                    if external in imported:
                        previous, key, bound = imported[external]
                        if signature != previous or not (env and bound):
                            raise ValueError()
                        clean['library_id'] = key
                    else:
                        imported[external] = (signature, clean['library_id'], bool(env))
                if env:
                    clean['session_env_id'] = 'acct-' + secrets.token_hex(12)
                else:
                    clean = _account_copy(clean)
                target.append(clean)
                if env and env not in data:
                    data[env] = {'accounts': target}
                ids.add(aid)
                identities.add(identity)
                item['ok'] = True
            except (ValueError, TypeError):
                item['error'] = '账号格式无效或共享资料不一致'
    if any(r['ok'] for r in results):
        session_owners(data, strict=True)
        store._write(data, spare)
    return {'ok': all(r['ok'] for r in results), 'results': results}


def _ref(ref):
    if not isinstance(ref, dict) or not isinstance(ref.get('library_id'), str):
        raise ManagementError('请选择有效的库记录')
    return ref['library_id']


def _items(resources, name):
    items = resources.get(name, [])
    if not isinstance(items, list) or len(items) > 100 or any(not isinstance(i, dict) for i in items):
        raise ManagementError('单次最多操作 100 个账号')
    return items


class AccountChanges:
    """In-memory edits. Seal every credential before submitting a native command."""
    def __init__(self, library):
        self.library = library
        self.store = library.store
        self.data, self.spare, self.envelopes = self.store.binding_snapshot()

    def copies(self, key):
        return [(env, a) for env, bucket in self.data.items() for a in bucket['accounts']
                if a['library_id'] == key]

    def lookup(self, key):
        record = next((a for a in self.spare if a['library_id'] == key), None)
        if record:
            return record
        rows = self.copies(key)
        if not rows:
            raise ManagementError('账号已移除，请重新选择', 409)
        return rows[0][1]

    def with_credentials(self, row):
        return self.store.with_credentials(row, self.envelopes)

    def save(self, fields, key=None):
        old = self.with_credentials(self.lookup(key)) if key else {}
        fresh, changed = self.store.clean(fields, old, old.get('account_id') or 'acc-' + secrets.token_hex(12))
        if any(k != key for k in self.library.matching_accounts.get(account_key(fresh), [])):
            raise ManagementError('账号库已有相同平台和登录账号，请选择已有账号', 409)
        copies = self.copies(key) if key else []
        if changed:
            # Detached sessions are retained for data recovery, but must never
            # be assigned to a new identity, even after another re-binding.
            for bucket in self.data.values():
                bucket.get('detached', {}).pop(key, None)
        if copies:
            for env, account in copies:
                edited = {**account, **_account_copy(fresh), 'account_id': account['account_id']}
                if changed:
                    edited['status'] = 'unknown'
                    edited.pop('status_at', None)
                self.store.replace_in_bucket(self.data[env], env, edited, account, changed)
        else:
            self.spare = [r for r in self.spare if r['library_id'] != key] + [_account_copy(fresh)]
        return fresh

    def attach(self, env, account):
        key = account['library_id']
        bucket = self.data.setdefault(env, {'accounts': []})
        if any(account_key(a) == account_key(account) or a['library_id'] == key
               for a in bucket['accounts']):
            raise ManagementError('此环境已绑定该账号，请勿重复添加', 409, section='accounts')
        # A logical account can have a separate login session at each binding.
        # Reattaching to the same environment can reclaim only its own session.
        session = bucket.get('detached', {}).pop(key, '')
        retained = bucket.get('retained_sessions', [])
        if session and session in retained:
            retained.remove(session)
        else:
            session = 'acct-' + secrets.token_hex(12)
        row = {**_account_copy(account), 'session_env_id': session, 'status': 'saved'}
        if any(a['account_id'] == row['account_id'] for a in bucket['accounts']):
            row['account_id'] = 'acc-' + secrets.token_hex(12)
        bucket['accounts'].append(row)
        self.spare = [a for a in self.spare if a['library_id'] != key]

    def detach(self, env, key, *, delete=False):
        bucket = self.data.get(env, {})
        old = next((r for r in bucket.get('accounts', []) if r['library_id'] == key), None)
        if not old:
            raise ManagementError('账号已解绑，请刷新后重试', 409)
        session = old.get('session_env_id')
        if session and session != env:
            retained = bucket.setdefault('retained_sessions', [])
            if session not in retained:
                retained.append(session)
            if not delete:
                bucket.setdefault('detached', {})[key] = session
        bucket['accounts'].remove(old)
        if not delete and not self.copies(key):
            self.spare.append(_account_copy(old))

    def delete(self, key):
        if self.library.accounts[key]['bindings']:
            raise ManagementError('请先从所有使用该账号的环境解绑，再删除账号', 409)
        for env, _ in self.copies(key):
            self.detach(env, key, delete=True)
        for bucket in self.data.values():
            bucket.get('detached', {}).pop(key, None)
        self.spare = [r for r in self.spare if r['library_id'] != key]

    def prepare(self):
        session_owners(self.data, strict=True)
        return self.store.prepare_document(self.data, self.spare, envelopes=self.envelopes)


class EnvironmentLibrary:
    def __init__(self, manager, state):
        self.manager = manager
        self.store = manager._workspace()
        summaries = self.store.metadata()
        owners = session_owners(summaries, strict=True)
        self.envs = {r['env_id']: r for r in state['envs'] if r['env_id'] not in owners}
        self.accounts = {}
        self.matching_accounts = {}
        self.account_uses = {}
        self.proxy_uses = {}
        self.profiles = ProxyProfiles(manager, self.envs)
        self.proxies = {}
        for env, bucket in [*summaries.items(), (None, {'accounts': self.store.unbound()})]:
            for row in bucket.get('accounts', []):
                key = row['library_id']
                if key not in self.accounts:
                    self.accounts[key] = {**_account_copy(self.store.public(row)), 'bindings': []}
                    self.matching_accounts.setdefault(account_key(row), []).append(key)
                if env in self.envs:
                    self.accounts[key]['bindings'].append(self.binding(env))
                    self.account_uses.setdefault(account_key(row), set()).add(env)
        for key in self.profiles.records:
            row = self.profiles.public(key)
            bindings = self.profiles.bindings[key]
            self.proxy_uses.setdefault(address_key(self.profiles.records[key]), set()).update(bindings)
            self.proxies[key] = {**row, 'bindings': [self.binding(env) for env in bindings]}
        for key, row in self.accounts.items():
            self.describe(row, self.account_uses.get(account_key(row), set()))
        for key, row in self.proxies.items():
            self.describe(row, self.proxy_uses[address_key(self.profiles.records[key])])

    def binding(self, env):
        return {'env_id': env, 'display_name': self.envs[env].get('display_name') or env}

    def describe(self, row, env_ids):
        row['bindings'].sort(key=lambda b: b['env_id'])
        row['uses'] = [self.binding(env) for env in sorted(env_ids)]
        # A confirmation is specific to the resource version AND the observed
        # set of users. Recheck if a second window changes anything in between.
        row['usage_token'] = _digest(row)

    def catalog(self):
        return {'ok': True, 'accounts': list(self.accounts.values()),
                'proxies': list(self.proxies.values()), 'warning': self.profiles.warning}

    def checked(self, ref, kind, *, exact=False):
        key = _ref(ref)
        item = (self.accounts if kind == 'account' else self.proxies).get(key)
        if not item or ref.get('revision') != item['revision'] or (
                exact and ref.get('usage_token') != item['usage_token']):
            raise ManagementError('资料或绑定关系已发生变化，请刷新后重新选择', 409, library_changed=True)
        return item

    def settings_for(self, ref, env_id, original='direct'):
        item = self.checked(ref, 'proxy')
        return self.profiles.resolve(self.profiles.records[item['library_id']], env_id, original)

    def _review(self, env, row, kind, approvals, conflicts, *, duplicate=False):
        uses = [b for b in row['uses'] if b['env_id'] != env]
        if (uses or duplicate) and row['usage_token'] not in approvals:
            conflicts.append({'kind': kind, 'library_id': row['library_id'],
                              'label': row['name'] if kind == 'proxy' else row['platform'] + ' · ' + row['login'],
                              'bindings': uses, 'usage_token': row['usage_token'],
                              'duplicate': duplicate})

    def _plan_accounts(self, env, resources, approvals, conflicts):
        refs = _items(resources, 'account_refs')
        new = _items(resources, 'new_accounts')
        remove = _items(resources, 'detach_accounts')
        if not (refs or new or remove):
            return None
        changes = AccountChanges(self)
        for ref in remove:
            row = self.checked(ref, 'account', exact=True)
            changes.detach(env, row['library_id'])
        for ref in refs:
            row = self.checked(ref, 'account')
            self._review(env, row, 'account', approvals, conflicts)
            changes.attach(env, changes.lookup(row['library_id']))
        for fields in new:
            if fields.get('account_id'):
                raise ManagementError('编辑已有账号请从账号库进入', section='accounts')
            try:
                account, _ = self.store.clean(fields, {}, 'acc-' + secrets.token_hex(12))
            except ValueError as exc:
                raise ManagementError(str(exc), section='accounts') from exc
            matches = self.matching_accounts.get(account_key(account), [])
            if len(matches) > 1:
                raise ManagementError('账号库有多条同名记录，请从账号库选择所需的一条', 409, section='accounts')
            if matches:
                row = self.accounts[matches[0]]
                original = changes.lookup(row['library_id'])
                self._review(env, row, 'account', approvals, conflicts, duplicate=True)
                # Never silently overwrite an existing account or send its
                # credentials to a different URL supplied in a new draft.
                if row['usage_token'] in approvals and (account.get('password') or account.get('otp_secret')):
                    saved = changes.with_credentials(original)
                    if any(account.get(k) and account[k] != saved.get(k) for k in ('password', 'otp_secret')):
                        raise ManagementError('凭据与库中账号不同，请先在账号库核对，或从库中选择已有账号',
                                              409, section='accounts')
                account = original
            changes.attach(env, account)
        return changes

    def _plan_proxy(self, env, payload, resources, approvals, conflicts):
        old = self.envs.get(env, {}).get('proxy') or 'direct'
        ref = resources.get('proxy_ref')
        if ref is not None:
            item = self.checked(ref, 'proxy')
            if self.profiles.by_env.get(env) != item['library_id']:
                self._review(env, item, 'proxy', approvals, conflicts)
            return self.settings_for(ref, env, old)
        original = self.envs.get(env, {}).get('proxy') or payload.get('proxy') or 'direct'
        settings = self.manager.resolve_proxy_input(payload, original)
        if settings is None:
            endpoint = payload.get('proxy', old)
            if not isinstance(endpoint, str):
                raise ManagementError('代理地址格式无效', fields={'proxy': '请输入有效的代理地址'})
            from lan_bridge import validate_proxy_config
            try:
                endpoint = validate_proxy_config(endpoint)
            except ValueError as exc:
                raise ManagementError(str(exc), fields={'proxy': str(exc)}) from exc
            if endpoint == old or endpoint in ('', 'direct', 'system'):
                return None
            # Raw legacy configurations can refer to a managed, local endpoint.
            key = next((k for e, k in self.profiles.by_env.items()
                        if self.envs[e].get('proxy') == endpoint), None)
            if key:
                self._review(env, self.proxies[key], 'proxy', approvals, conflicts)
                return self.profiles.resolve(self.profiles.records[key], env, old)
            f = self.manager.proxy_settings.bare(endpoint)
            settings = self.manager.proxy_settings.normalize(f)
        record = route_from_settings(settings)
        if record:
            key = self.profiles.by_route.get(route_key(record))
            if key and key != self.profiles.by_env.get(env):
                self._review(env, self.proxies[key], 'proxy', approvals, conflicts)
            elif not key:
                others = self.proxy_uses.get(address_key(record), set()) - {env}
                if others:
                    marker = {'name': display_address(record.get('landing')) or record.get('node_name', ''),
                              'library_id': 'new-proxy', 'bindings': []}
                    self.describe(marker, others)
                    self._review(env, marker, 'proxy', approvals, conflicts)
        return settings

    def save_environment(self, payload):
        resources = payload.get('resources')
        if not isinstance(resources, dict) or payload.get('account') is not None:
            raise ManagementError('环境绑定请求格式无效')
        env = payload.get('env_id')
        if not isinstance(env, str) or not env or (env not in self.envs and not payload.get('create_only')):
            raise ManagementError('请选择有效环境')
        approvals = resources.get('approvals', [])
        if not isinstance(approvals, list) or not all(isinstance(s, str) for s in approvals):
            raise ManagementError('复用确认无效')
        conflicts = []
        changes = self._plan_accounts(env, resources, approvals, conflicts)
        settings = self._plan_proxy(env, payload, resources, approvals, conflicts)
        if conflicts:
            raise ManagementError('请确认是否复用已有资料', 409, usage_conflicts=conflicts)
        document = changes.prepare() if changes else None
        result = self.manager._save_definition(payload, resolved=settings, profiles=self.profiles)
        if document is not None and result.get('ok'):
            try:
                self.store.commit_document(document)
            except OSError as exc:
                saved = {k: result[k] for k in ('revision', 'proxy', 'proxy_fields', 'proxy_route',
                                                'fingerprint_seed', 'restart_required')}
                raise ManagementError('环境已保存，账号绑定未写入。请保留草稿并重试账号绑定。', 503,
                                      partial=True, config_saved=True, section='accounts', **saved) from exc
            result['account_saved'] = True
            try:
                self.manager._record('account_save', env)
            except OSError:
                result['warning'] = '保存成功，但维护记录写入失败'
        return result

    def dispatch(self, payload):
        action = payload.get('action', 'list')
        if action == 'list':
            return self.catalog()
        if action not in ('save-account', 'delete-account', 'unbind-account',
                          'save-proxy', 'delete-proxy', 'unbind-proxy'):
            raise ManagementError('资料库操作无效')
        verb, kind = action.split('-')
        row = None
        if verb != 'save' or payload.get('library_id'):
            row = self.checked(payload, kind, exact=True)
        key = row['library_id'] if row else None
        env = payload.get('env_id')
        if verb == 'unbind' and not any(b['env_id'] == env for b in row['bindings']):
            raise ManagementError('绑定关系已变化，请刷新后重试', 409, library_changed=True)
        if verb == 'save' and row and row['bindings'] and payload.get('confirm_bound') is not True:
            raise ManagementError('请确认此编辑将应用到全部绑定环境', 409, affected=row['bindings'])
        if kind == 'proxy':
            if verb == 'save':
                return self.profiles.save(payload, key)
            if verb == 'delete':
                self.profiles.delete(key)
            else:
                current = self.envs[env]
                return self.manager._save_definition(
                    {**definition(current), 'proxy': 'direct', 'expected_exit_ip': '',
                     'allow_duplicate_name': True, 'revision': revision(current)}, profiles=self.profiles)
        else:
            changes = AccountChanges(self)
            if verb == 'save':
                try:
                    key = changes.save(payload.get('account'), key)['library_id']
                except ManagementError:
                    raise
                except ValueError as exc:
                    raise ManagementError(str(exc), section='accounts') from exc
            elif verb == 'delete':
                changes.delete(key)
            else:
                changes.detach(env, key)
            self.store.commit_document(changes.prepare())
        return {'ok': True, 'library_id': key, 'website_data_preserved': True}
