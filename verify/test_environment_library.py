"""Local fixtures only. Exercise the management endpoint, including stale UI requests."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from env_management import ManagementError, atomic_json, definition, revision
from verify.test_env_management import fixture


def ref(item):
    return {key: item[key] for key in ('library_id', 'revision', 'usage_token')}


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='bluebean-library-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bridge = fixture(self.root, probe=lambda _: {'ok': True, 'exit_ip': '203.0.113.9'})
        self.m = self.bridge.env_management
        self.store = self.m._workspace()
        self.backend = self.bridge.backend
        self.account = {'platform_id': 'custom', 'platform': '示例', 'login': 'test@example.test',
                        'url': 'https://example.test/', 'password': 'sample-password',
                        'otp_secret': 'JBSWY3DPEHPK3PXP'}
        self.proxy = {'host': '127.0.0.1', 'port': '18721', 'scheme': 'http'}

    def library(self, action='list', **kwargs):
        return self.m.dispatch('resources', {'action': action, **kwargs})

    def new(self, env, resources=None, **kwargs):
        return self.m.save({'env_id': env, 'display_name': env, 'create_only': True, 'proxy': 'direct',
                            'resources': resources or {}, **kwargs})

    def current(self, env):
        return next(r for r in self.backend.env_state()['envs'] if r['env_id'] == env)

    def edit(self, env, resources=None, **kwargs):
        old = self.current(env)
        return self.m.save({**definition(old), 'revision': revision(old), 'resources': resources or {}, **kwargs})

    def create_library(self):
        self.library('save-account', account=self.account)
        self.library('save-proxy', name='本地线路', proxy_fields=self.proxy)
        rows = self.library()
        return rows['accounts'][0], rows['proxies'][0]

    def test_create_without_any_environment_and_delete(self):
        atomic_json(self.backend.path, {'active': '', 'envs': []})
        a, p = self.create_library()
        self.assertEqual(self.m.list()['envs'], [])
        self.assertFalse(a['bindings'] or p['bindings'])
        self.assertTrue(a['has_password'] and a['has_otp'])
        with patch('environment_accounts._dpapi', side_effect=AssertionError('read a credential')):
            self.assertEqual(a, self.library()['accounts'][0])
        for secret in ('sample-password', 'JBSWY3DPEHPK3PXP'):
            self.assertNotIn(secret, self.store.path.read_text(encoding='utf-8'))
            self.assertNotIn(secret, json.dumps(self.library()))
        self.library('delete-account', **ref(a))
        self.library('delete-proxy', **ref(p))
        self.assertFalse(self.library()['accounts'] or self.library()['proxies'])

    def test_bind_unbind_and_delete_do_not_open_or_reseal_unrelated_credentials(self):
        self.library('save-account', account=self.account)
        self.library('save-account', account={**self.account, 'login': 'spare@example.test'})
        original = {a['summary']['login']: a['ciphertext'] for a in self.store._document()['unbound']}
        with patch('environment_accounts._dpapi', side_effect=AssertionError('processed a credential')):
            a, spare = self.library()['accounts']
            self.new('first', {'account_refs': [ref(a)]})
            self.assertEqual(self.store._document()['entries']['first']['accounts'][0]['ciphertext'],
                             original[a['login']])
            attached = next(b for b in self.library()['accounts'] if b['bindings'])
            self.library('unbind-account', **ref(attached), env_id='first')
            self.assertEqual({a['summary']['login']: a['ciphertext'] for a in self.store._document()['unbound']},
                             original)
            self.library('delete-account', **ref(spare))
        self.assertEqual(self.store.unbound(secrets=True)[0]['password'], self.account['password'])

    def test_account_details_and_status_do_not_process_other_saved_credentials(self):
        self.library('save-account', account=self.account)
        self.edit('fb-008', {'new_accounts': [
            {**self.account, 'login': 'local@example.test'},
            {**self.account, 'login': 'other@example.test'}]})
        self.edit('fb-012', {'new_accounts': [{**self.account, 'login': 'another@example.test'}]})
        spare = self.store._document()['unbound']
        first, second = self.store.list('fb-008')
        with patch.object(self.store, '_open', wraps=self.store._open) as opened:
            self.assertEqual(self.store.get('fb-008', first['account_id'])['login'], first['login'])
            self.assertEqual(opened.call_count, 1)
            with self.assertRaises(ValueError):
                self.store.get('fb-012', first['account_id'])
            self.assertEqual(opened.call_count, 1)
        with patch('environment_accounts._dpapi', side_effect=AssertionError('processed a credential')):
            self.store.set_status('fb-008', first['account_id'], 'unknown')
            self.store.delete('fb-008', second['account_id'], second['revision'])
        self.assertEqual(self.store._document()['unbound'], spare)
        self.assertEqual(self.store.list('fb-008')[0]['status'], 'unknown')
        self.assertTrue(self.store.list('fb-012')[0]['has_password'])

    def test_edit_one_account_reuses_other_envelopes_and_shares_only_record_updates(self):
        self.library('save-account', account=self.account)
        self.library('save-account', account={**self.account, 'login': 'spare@example.test'})
        a, _ = self.library()['accounts']
        self.new('one', {'account_refs': [ref(a)]})
        a = next(b for b in self.library()['accounts'] if b['bindings'])
        self.new('two', {'account_refs': [ref(a)], 'approvals': [a['usage_token']]})
        a = next(b for b in self.library()['accounts'] if b['bindings'])
        unrelated = self.store._document()['unbound']
        with patch.object(self.store, '_open', wraps=self.store._open) as opened:
            self.library('save-account', **ref(a), confirm_bound=True, account={'password': 'dummy-update'})
            self.assertEqual(opened.call_count, 1)
        self.assertEqual(self.store._document()['unbound'], unrelated)
        self.assertTrue(all(self.store.records(e)[0]['password'] == 'dummy-update' for e in ('one', 'two')))
        self.assertNotIn('dummy-update', json.dumps(self.library()))
        self.assertNotIn('dummy-update', self.store.path.read_text(encoding='utf-8'))

    def test_reuse_is_reviewed_before_changes_and_sessions_are_isolated(self):
        a, p = self.create_library()
        refs = {'account_refs': [ref(a)], 'proxy_ref': ref(p)}
        self.new('first', refs)
        before = self.backend.env_state()
        vault = self.store.path.read_bytes()
        with self.assertRaises(ManagementError) as error:
            self.new('second', refs)
        conflicts = error.exception.reply['usage_conflicts']
        self.assertEqual([c['kind'] for c in conflicts], ['account', 'proxy'])
        self.assertTrue(all(c['bindings'] == [{'env_id': 'first', 'display_name': 'first'}]
                            for c in conflicts))
        self.assertEqual(self.backend.env_state(), before)
        self.assertEqual(self.store.path.read_bytes(), vault)
        approved = {**refs, 'approvals': [c['usage_token'] for c in conflicts]}
        self.new('second', approved)
        self.assertEqual(self.current('second')['proxy'], 'http://127.0.0.1:18721')
        self.assertNotEqual(self.store.list('first')[0]['session_env_id'],
                            self.store.list('second')[0]['session_env_id'])
        self.assertTrue(self.m.list()['envs'][-1]['accounts'][0]['has_password'])
        with self.assertRaises(ManagementError) as stale:
            self.new('third', approved)
        self.assertEqual(len(stale.exception.reply['usage_conflicts'][0]['bindings']), 2)
        self.edit('second', group='new')
        with self.assertRaisesRegex(ManagementError, '重复添加'):
            self.edit('first', {'account_refs': [ref(a)]})
        self.assertEqual(len(self.store.list('first')), 1)

    def test_manual_duplicate_is_identified_and_cannot_overwrite_saved_secret(self):
        self.new('one', {'new_accounts': [self.account]}, proxy_fields=self.proxy)
        refs = {'new_accounts': [{**self.account, 'login': 'TEST@example.test', 'password': 'different'}]}
        with self.assertRaises(ManagementError) as err:
            self.new('two', refs, proxy_fields=self.proxy)
        rows = err.exception.reply['usage_conflicts']
        self.assertEqual(len(rows), 2)
        refs['approvals'] = [c['usage_token'] for c in rows]
        with self.assertRaisesRegex(ManagementError, '凭据'):
            self.new('two', refs, proxy_fields=self.proxy)
        self.assertNotIn('two', self.store.metadata())
        refs['new_accounts'] = [self.account]
        self.new('two', refs, proxy_fields=self.proxy)
        self.assertEqual(len(self.library()['accounts']), 1)
        self.assertEqual(len(self.library()['proxies']), 1)
        self.assertEqual(len(self.library()['accounts'][0]['bindings']), 2)

    def test_prevalidation_and_native_rejection_never_bind_an_account(self):
        self.create_library()
        old = self.store.path.read_bytes()
        with self.assertRaises(ManagementError):
            self.new('bad', {'new_accounts': [self.account, {'login': ''}]})
        with self.assertRaises(ManagementError):
            self.new('bad', {'new_accounts': [self.account]}, proxy_fields={'host': '127.0.0.1'})
        self.m._command = lambda command: {'ok': False, 'dispatched': False}
        with self.assertRaises(ManagementError):
            self.new('bad', {'account_refs': [ref(self.library()['accounts'][0])]})
        self.assertEqual(self.store.path.read_bytes(), old)
        self.assertEqual(self.library()['accounts'][0]['bindings'], [])

    def test_legacy_metadata_unchanged_on_read_and_retained_on_unbind(self):
        self.bridge.account_vault.save('fb-008', {'platform': '示例', 'username': 'sample-login',
                                                'password': 'sample-password'})
        original = self.bridge.account_vault.path.read_bytes()
        a = self.library()['accounts'][0]
        self.assertFalse(self.store.path.exists())
        self.assertEqual(a['bindings'][0]['env_id'], 'fb-008')
        self.library('unbind-account', **ref(a), env_id='fb-008')
        self.assertFalse(self.store.list('fb-008'))
        self.assertFalse(self.library()['accounts'][0]['bindings'])
        self.assertEqual(self.bridge.account_vault.path.read_bytes(), original)
        self.assertTrue(self.library()['accounts'][0]['has_password'])

    def test_edit_shared_requires_confirmation_and_detach_is_local(self):
        a, _ = self.create_library()
        self.edit('fb-008', {'account_refs': [ref(a)]})
        a = self.library()['accounts'][0]
        self.edit('fb-012', {'account_refs': [ref(a)], 'approvals': [a['usage_token']]})
        a = self.library()['accounts'][0]
        child = self.store.list('fb-008')[0]['session_env_id']
        with self.assertRaisesRegex(ManagementError, '确认'):
            self.library('save-account', **ref(a), account={'label': '共享'})
        self.library('save-account', **ref(a), account={'label': '共享'}, confirm_bound=True)
        self.assertTrue(all(self.store.list(e)[0]['label'] == '共享' for e in ('fb-008', 'fb-012')))
        with self.assertRaises(ManagementError):
            self.library('delete-account', **ref(a))
        a = self.library()['accounts'][0]
        with self.assertRaisesRegex(ManagementError, '解绑'):
            self.library('delete-account', **ref(a))
        meta = self.m._meta()
        meta['envs'].setdefault('fb-008', {})['selected_account_session'] = child
        self.m._write_meta(meta)
        self.library('unbind-account', **ref(a), env_id='fb-008')
        self.assertEqual(self.m.selected_session('fb-008'), 'fb-008')
        self.assertIn(child, self.store.metadata()['fb-008']['retained_sessions'])
        a = self.library()['accounts'][0]
        self.assertEqual([b['env_id'] for b in a['bindings']], ['fb-012'])
        self.edit('fb-008', {'account_refs': [ref(a)], 'approvals': [a['usage_token']]})
        self.assertEqual(self.store.list('fb-008')[0]['session_env_id'], child)
        self.assertNotIn(child, self.store.metadata()['fb-008']['retained_sessions'])

    def test_removed_environments_and_hidden_account_sessions_do_not_count(self):
        self.new('old', {'new_accounts': [self.account]}, proxy_fields=self.proxy)
        child = self.store.list('old')[0]['session_env_id']
        self.backend.command({'command': 'create', **definition(self.current('old')), 'env_id': child})
        self.assertEqual(len(self.library()['proxies'][0]['bindings']), 1)
        self.m.remove({'env_id': 'old', 'revision': revision(self.current('old'))})
        self.assertFalse(self.library()['accounts'][0]['bindings'])
        self.assertFalse(self.library()['proxies'][0]['bindings'])
        with self.assertRaises(ManagementError):
            self.edit(child, {'account_refs': [ref(self.library()['accounts'][0])]})

    def test_proxy_library_auth_is_sealed_and_edit_rejects_retarget_without_password(self):
        auth = {**self.proxy, 'username': 'test', 'password': 'sample-proxy-password'}
        with patch.object(self.m.proxy_settings, 'prepare', side_effect=AssertionError('started listener')):
            self.library('save-proxy', proxy_fields=auth)
        p = self.library()['proxies'][0]
        self.assertNotIn('sample-proxy-password', json.dumps(p))
        self.assertNotIn('password', p['proxy_fields'])
        self.assertNotIn('sample-proxy-password', (self.root / 'proxy-profiles.dpapi.json').read_text())
        self.library('save-proxy', **ref(p), name='新名称', proxy_fields=p['proxy_fields'])
        p = self.library()['proxies'][0]
        self.assertTrue(p['proxy_fields']['has_password'])
        with self.assertRaises(ManagementError):
            self.library('save-proxy', **ref(p), proxy_fields={**p['proxy_fields'], 'port': '18722'})
        self.assertFalse(self.m.proxy_settings.path.exists())

    def test_proxy_update_applies_to_bound_environments_and_plain_unbind_preserves_record(self):
        _, p = self.create_library()
        self.new('first', {'proxy_ref': ref(p)})
        p = self.library()['proxies'][0]
        self.new('second', {'proxy_ref': ref(p), 'approvals': [p['usage_token']]})
        p = self.library()['proxies'][0]
        with self.assertRaisesRegex(ManagementError, '解绑'):
            self.library('delete-proxy', **ref(p))
        self.library('save-proxy', **ref(p), name='变更', confirm_bound=True,
                     proxy_fields={**self.proxy, 'port': '18725'})
        self.assertTrue(all(self.current(e)['proxy'].endswith(':18725') for e in ('first', 'second')))
        p = self.library()['proxies'][0]
        self.library('unbind-proxy', **ref(p), env_id='first')
        self.assertEqual(self.current('first')['proxy'], 'direct')
        self.assertEqual(self.current('second')['proxy'], 'http://127.0.0.1:18725')
        self.edit('second', proxy='direct')
        self.assertFalse(self.library()['proxies'][0]['bindings'])

    def test_portable_export_preserves_unbound_and_shared_accounts_without_reusing_local_keys(self):
        a, _ = self.create_library()
        self.edit('fb-008', {'account_refs': [ref(a)]})
        a = self.library()['accounts'][0]
        self.edit('fb-012', {'account_refs': [ref(a)], 'approvals': [a['usage_token']]})
        self.library('save-account', account={**self.account, 'login': 'another@example.test'})
        password = 'fixture-migration-passphrase'
        doc = self.m.portable({'action': 'export', 'password': password})['document']
        self.assertNotIn('example.test', json.dumps(doc))
        self.assertNotIn('sample-password', json.dumps(doc))
        with tempfile.TemporaryDirectory(prefix='library-import-') as root:
            other = fixture(root).env_management
            transfer = {'password': password, 'document': doc}
            self.assertEqual(other.portable({**transfer, 'action': 'preview'})['unbound_count'], 1)
            self.assertTrue(other.portable({**transfer, 'action': 'import'})['ok'])
            rows = other.resources({})['accounts']
            self.assertEqual(sorted(len(r['bindings']) for r in rows), [0, 2])
            self.assertTrue(all(r['has_password'] and r['has_otp'] for r in rows))
            self.assertNotIn(a['library_id'], {r['library_id'] for r in rows})
            self.assertNotEqual(other._workspace().list('fb-008')[0]['session_env_id'],
                                self.store.list('fb-008')[0]['session_env_id'])
            self.assertFalse(other.portable({**transfer, 'action': 'import'})['ok'])
            self.assertEqual(rows, other.resources({})['accounts'])

    def test_transfer_includes_accounts_from_removed_definitions_exactly_once(self):
        a, _ = self.create_library()
        self.new('removed', {'account_refs': [ref(a)], 'new_accounts': [
            {**self.account, 'login': 'orphan@example.test'}]})
        a = next(r for r in self.library()['accounts'] if r['login'] == self.account['login'])
        self.edit('fb-008', {'account_refs': [ref(a)], 'approvals': [a['usage_token']]})
        self.m.remove({'env_id': 'removed', 'revision': revision(self.current('removed'))})
        password = 'fixture-migration-passphrase'
        transfer = {'password': password, 'document': self.m.portable(
            {'action': 'export', 'password': password})['document']}
        with tempfile.TemporaryDirectory(prefix='library-import-') as root:
            target = fixture(root).env_management
            preview = target.portable({**transfer, 'action': 'preview'})
            self.assertEqual(preview['unbound_count'], 1)
            self.assertEqual(preview['environments'], [{'env_id': 'fb-008', 'count': 1, 'exists': True}])
            self.assertTrue(target.portable({**transfer, 'action': 'import'})['ok'])
            rows = target.resources({})['accounts']
            self.assertEqual({r['login']: len(r['bindings']) for r in rows},
                             {self.account['login']: 1, 'orphan@example.test': 0})
            self.assertEqual(len(rows), 2)

    def test_changed_domain_requires_confirmation_and_clears_stored_credentials(self):
        row, _ = self.create_library()
        update = {'url': 'https://other.example.test'}
        with self.assertRaises(ManagementError):
            self.library('save-account', **ref(row), account=update)
        self.assertTrue(self.library()['accounts'][0]['has_password'])
        self.library('save-account', **ref(row), account={**update, 'confirm_identity_change': True})
        saved = self.library()['accounts'][0]
        self.assertFalse(saved['has_password'] or saved['has_otp'])

    def test_backup_restore_links_original_records_without_plaintext_secrets(self):
        self.new('first', {'new_accounts': [self.account]}, proxy_fields=self.proxy)
        original = self.library()
        old = self.current('first')
        document = self.m.backup({})['document']
        self.assertNotIn('sample-password', json.dumps(document))
        self.m.remove({'env_id': 'first', 'revision': revision(old)})
        preview = self.m.restore({'document': document})
        result = self.m.restore({'action': 'apply', 'env_ids': ['first'], 'document': document,
                                 'preview_token': preview['preview_token']})
        self.assertTrue(result['ok'])
        self.assertEqual(self.library(), original)

    def test_legacy_editor_retains_replaced_proxy_and_rejects_invalid_url(self):
        self.new('legacy-route', proxy='http://127.0.0.1:18777')
        old = self.current('legacy-route')
        for bad in ('localhost:9999', 'https://broken/', 'http://', 42, None):
            with self.subTest(bad=bad), self.assertRaises(ManagementError) as error:
                self.edit('legacy-route', proxy=bad)
            self.assertIn('proxy', error.exception.reply['field_errors'])
            self.assertEqual(old, self.current('legacy-route'))
        self.m.save({**definition(old), 'proxy': 'system', 'revision': revision(old)})
        previous = next(p for p in self.library()['proxies'] if p['address'].endswith(':18777'))
        self.assertEqual(previous['bindings'], [])
        self.assertEqual(self.current('legacy-route')['proxy'], 'system')

    def test_partial_commit_can_retry_without_changing_seed_or_proxy(self):
        _, p = self.create_library()
        request = {'new_accounts': [{**self.account, 'login': 'other@example.test'}], 'proxy_ref': ref(p)}
        with patch.object(self.store, 'commit_document', side_effect=OSError('disk full')):
            with self.assertRaises(ManagementError) as error:
                self.new('partial', request)
        result = error.exception.reply
        actual = self.current('partial')
        self.assertTrue(result['partial'] and result['config_saved'])
        self.assertTrue(result['fingerprint_seed'])
        self.assertEqual(result['fingerprint_seed'], actual['fingerprint_seed'])
        self.assertEqual(result['proxy'], actual['proxy'])
        self.assertEqual(result['revision'], revision(actual))
        self.assertNotIn('sample-password', json.dumps(result))
        self.assertFalse(self.store.list('partial'))
        second = self.m.save({**definition(actual), 'revision': result['revision'],
                              'proxy_fields': result['proxy_fields'], 'proxy_route': result['proxy_route'],
                              'resources': {'new_accounts': request['new_accounts']}})
        self.assertTrue(second['ok'] and second['account_saved'])
        self.assertFalse(second['config_changed'])
        self.assertEqual(len(self.store.list('partial')), 1)

    def test_multi_proxy_update_rolls_back_prior_environment_on_failure(self):
        _, p = self.create_library()
        self.new('first', {'proxy_ref': ref(p)})
        p = self.library()['proxies'][0]
        self.new('second', {'proxy_ref': ref(p), 'approvals': [p['usage_token']]})
        p = self.library()['proxies'][0]
        before = copy.deepcopy(self.library())
        self.m._command = lambda command: ({'ok': False, 'dispatched': False}
                                            if command['env_id'] == 'second' else self.backend.command(command))
        with self.assertRaises(ManagementError):
            self.library('save-proxy', **ref(p), confirm_bound=True,
                         proxy_fields={**self.proxy, 'port': '18726'})
        self.assertEqual(self.library(), before)
        self.assertTrue(all(self.current(e)['proxy'].endswith(':18721') for e in ('first', 'second')))


if __name__ == '__main__':
    unittest.main()
