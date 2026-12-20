"""Isolated management tests for the independent DSH environment window."""
import copy
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_env_management import fixture
from env_management import EnvironmentManagement, ManagementError, atomic_json
from environment_status import AgentActivity


class EnvironmentWindowTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory(prefix='bluebean-environment-window-')
        self.addCleanup(root.cleanup)
        self.bridge = fixture(root.name)
        self.bridge.execution_lock = threading.Lock()
        self.bridge.agent_activity = AgentActivity()
        self.manager = self.bridge.env_management
        self.backend = self.bridge.backend
        self.commands = []
        self.manager._command = self.native
        self.accounts = {
            'fb-008': {'accounts': [{'session_env_id': 'acct-first'}, {'session_env_id': 'acct-idle'}],
                       'retained_sessions': ['acct-retained']},
            'fb-012': {'accounts': [{'session_env_id': 'acct-second'}]},
        }
        self.store = self.manager._workspace()
        self.store.metadata = lambda: copy.deepcopy(self.accounts)
        state = self.backend.env_state()
        for name in ['acct-first', 'acct-idle', 'acct-retained', 'acct-second']:
            state['envs'].append({**state['envs'][0], 'env_id': name, 'display_name': name})
        for row in state['envs']:
            env = row['env_id']
            row['tabs'] = [] if env == 'acct-idle' else [
                {'target_id': 'private-id-' + env, 'title': 'private-title', 'url': 'https://private.test/'}
            ]
        state['envs'][0]['tabs'].append({'target_id': 'private-id-extra'})
        state['active'] = 'acct-first'
        self.write(state)

    def write(self, state):
        atomic_json(self.backend.path, state)

    def native(self, payload):
        self.commands.append(payload)
        state = self.backend.env_state()
        self.assertEqual(payload['command'], 'close-environments')
        self.assertTrue(self.bridge.execution_lock.locked())
        for row in state['envs']:
            if row['env_id'] in payload['env_ids']:
                row['tabs'] = []
        state['active'] = 'acct-second' if 'acct-second' not in payload['env_ids'] else ''
        self.write(state)
        return {'ok': True}

    def close(self, token=None, ids=None):
        payload = {'env_ids': ids or ['fb-008'], 'action': 'preview'}
        if token is not None:
            payload.update(action='apply', preview_token=token)
        return self.manager.dispatch('close', payload)

    def test_confirmed_close_includes_accounts_and_preserves_other_targets(self):
        state = self.backend.env_state()
        token = self.bridge.agent_activity.begin('acct-first')
        self.bridge.agent_activity.finish(token, True)
        marker = self.bridge.agent_activity.begin('fb-020')
        self.bridge.agent_activity.finish(marker, True)
        preview = self.close()
        self.assertEqual(preview['environment_count'], 1)
        self.assertEqual(preview['tab_count'], 4)
        self.assertEqual(preview['account_session_count'], 2)
        self.assertEqual(self.commands, [])
        self.assertNotIn('private', json.dumps(preview))
        result = self.close(preview['preview_token'])
        self.assertTrue(result['storage_preserved'])
        self.assertEqual(result['active'], 'fb-012')
        self.assertEqual(result['active_session'], 'acct-second')
        self.assertNotIn('private', json.dumps(result))
        self.assertNotIn('private', self.manager.path.read_text('utf8'))
        self.assertEqual(len(self.commands), 1)
        self.assertEqual(self.commands[0]['env_ids'], ['acct-first', 'acct-idle', 'acct-retained', 'fb-008'])
        self.assertCountEqual(self.commands[0]['target_ids'],
                              ['private-id-' + i for i in ('acct-first', 'acct-retained', 'fb-008', 'extra')])
        for row in state['envs']:
            if row['env_id'] in self.commands[0]['env_ids']:
                row['tabs'] = []
        self.assertEqual(state['envs'], self.backend.env_state()['envs'])
        self.assertEqual(set(self.bridge.agent_activity.snapshot()), {'fb-020'})
        with self.assertRaises(ManagementError):
            self.close(preview['preview_token'])
        self.assertFalse(self.bridge.execution_lock.locked())

    def test_multi_close_and_no_active_environment(self):
        ids = ['fb-008', 'fb-012', 'fb-020']
        preview = self.close(ids=ids)
        result = self.close(preview['preview_token'], ids[::-1])
        self.assertEqual(result['environment_count'], 3)
        self.assertEqual(result['tab_count'], 7)
        self.assertEqual(result['active'], '')
        self.assertEqual(self.backend.runtime_state()['running_envs'], [])
        self.assertEqual(len(self.backend.env_state()['envs']), 7)
        with self.assertRaises(ManagementError):
            self.close()

    def test_rejects_unconfirmed_unknown_internal_and_changed_selection(self):
        for ids in [[], ['unknown'], ['acct-first'], ['acct-retained'], ['fb-008', 'fb-008'],
                    [False], 'fb-008', ['fb-008', 'unknown'], ['../fb-008']]:
            with self.subTest(ids=ids), self.assertRaises(ManagementError):
                self.manager.dispatch('close', {'action': 'preview', 'env_ids': ids})
        with self.assertRaises(ManagementError):
            self.close('invalid')
        token = self.close()['preview_token']
        with self.assertRaises(ManagementError):
            self.close(token, ['fb-012'])
        with self.assertRaises(ManagementError):
            self.close(token)
        self.assertEqual(self.commands, [])

    def test_close_is_bound_to_targets_definition_and_session_ownership(self):
        original = self.backend.env_state()
        for change in ['new', 'replaced', 'edited', 'idle', 'reassigned']:
            self.write(original)
            token = self.close()['preview_token']
            state = copy.deepcopy(original)
            rows = {row['env_id']: row for row in state['envs']}
            if change == 'new':
                rows['fb-008']['tabs'].append({'target_id': 'new'})
            elif change == 'replaced':
                rows['acct-retained']['tabs'][0]['target_id'] = 'replacement'
            elif change == 'idle':
                rows['acct-idle']['tabs'].append({'target_id': 'added'})
            elif change == 'edited':
                rows['fb-008']['display_name'] = 'renamed'
            else:
                self.accounts['fb-008']['retained_sessions'].clear()
            self.write(state)
            with self.subTest(change=change), self.assertRaises(ManagementError):
                self.close(token)
        self.assertEqual(self.commands, [])

    def test_ambiguity_and_malformed_snapshots_fail_closed(self):
        self.accounts['fb-012']['retained_sessions'] = ['acct-first']
        with self.assertRaises(ManagementError):
            self.close()
        self.accounts['fb-012']['retained_sessions'] = ['fb-020']
        with self.assertRaises(ManagementError):
            self.close()
        self.accounts['fb-012']['retained_sessions'] = []
        original = self.backend.env_state()
        for tabs in [None, [{'title': 'missing target'}], [{'target_id': 'private-id-acct-first'}]]:
            state = copy.deepcopy(original)
            state['envs'][0]['tabs'] = tabs
            self.write(state)
            with self.assertRaises(ManagementError):
                self.close()
        self.backend.offline = True
        with self.assertRaises(ManagementError):
            self.close()
        self.assertEqual(self.commands, [])

    def test_never_interrupt_agent_or_wait_behind_browser_work(self):
        with self.bridge.execution_lock, self.assertRaises(ManagementError):
            self.close()
        token = self.close()['preview_token']
        operation = self.bridge.agent_activity.begin('acct-first')
        with self.assertRaises(ManagementError):
            self.close(token)
        self.bridge.agent_activity.finish(operation, True)
        self.bridge.sessions = SimpleNamespace(turn_started=1)
        with self.assertRaises(ManagementError):
            self.close()
        self.assertFalse(self.bridge.execution_lock.locked())
        self.assertEqual(self.commands, [])

    def test_no_false_success_or_automatic_retry(self):
        for result in [{'ok': False, 'error': 'environment_tabs_changed'}, {'ok': True, 'pending': True},
                       TimeoutError('no response')]:
            attempts = []
            def send(payload):
                attempts.append(payload)
                if isinstance(result, Exception):
                    raise result
                return result
            self.manager._command = send
            token = self.close()['preview_token']
            with self.subTest(result=result), self.assertRaises(ManagementError) as caught:
                self.close(token)
            if result == {'ok': True, 'pending': True}:
                self.assertTrue(caught.exception.reply['pending'])
            self.assertEqual(len(attempts), 1)
            self.assertFalse(self.bridge.execution_lock.locked())

    def test_preview_expires_and_catalog_uses_only_public_metadata(self):
        with patch('env_management.time.monotonic', return_value=100.0):
            token = self.close()['preview_token']
        with patch('env_management.time.monotonic', return_value=191.0), self.assertRaises(ManagementError):
            self.close(token)
        self.accounts.clear()
        with patch.object(self.store, 'read', side_effect=AssertionError('unexpected vault read')):
            listing = self.manager.list()
        self.assertNotIn('private', json.dumps(listing))
        self.assertEqual(listing['envs'][0]['tab_count'], 2)

    def test_workspace_refresh_bypasses_only_short_lived_status_cache(self):
        snapshot = {'ok': True, 'active': 'acct-first', 'running_envs': ['acct-first']}
        with patch.object(self.backend, 'runtime_state', return_value=snapshot) as status:
            self.manager.dispatch('status', {})
            status.assert_called_once_with(max_age=1)
            active = self.manager.dispatch('status', {'fresh': True})
            status.assert_called_with(max_age=0)
            self.assertEqual(active['active'], 'fb-008')
            self.assertTrue(active['states']['fb-008']['running'])
            self.manager.dispatch('status', {'fresh': 'true'})
            status.assert_called_with(max_age=1)

    def test_prior_settings_are_only_returned_by_history(self):
        self.accounts.clear()
        meta = self.manager._meta()
        old = [{'id': 'old', 'at': 100, 'config': {'notes': 'previous note'}}]
        meta['envs'].setdefault('fb-008', {})['versions'] = old
        self.manager._write_meta(meta)
        listing = self.manager.list()['envs']
        self.assertTrue(any(e['env_id'] == 'fb-008' for e in listing))
        self.assertFalse(any('versions' in e for e in listing))
        self.assertEqual(self.manager.history({'env_id': 'fb-008'})['versions'], old)

    def test_legacy_and_explicit_two_level_layout_roundtrip(self):
        original = {'groups': ['A/B', '海外', '测试', '海外 / 欧盟', '测试 / 欧盟'],
                    'group_parents': {'海外 / 欧盟': '海外', '测试 / 欧盟': '测试'},
                    'group_labels': {'海外 / 欧盟': '欧盟', '测试 / 欧盟': '欧盟', '测试': '备用'},
                    'order': ['fb-020', 'fb-012', 'fb-008'], 'collapsed': ['海外', '']}
        result = self.manager.dispatch('layout', original)
        self.assertEqual(result['environment_layout'], original)
        self.manager.save_layout({'order': ['fb-008', 'fb-008']})
        with self.assertRaises(ManagementError):
            self.manager.save_layout({'expected_layout': original, 'groups': []})
        restored = EnvironmentManagement(self.bridge, command=self.backend.command)
        self.assertEqual(restored._meta()['environment_layout'], {**original, 'order': ['fb-008']})

    def test_layout_rejects_ambiguous_or_nested_tree(self):
        original = {'groups': ['A', 'B', 'C']}
        self.manager.save_layout(original)
        for changes in [{'group_parents': {'A': 'A'}}, {'group_parents': {'B': 'A', 'A': 'B'}},
                        {'group_parents': {'B': 'A', 'C': 'B'}}, {'group_parents': {'C': 'missing'}},
                        {'group_labels': {'A': 'B'}}, {'group_labels': {'A': 'x' * 81}},
                        {'groups': ['']}, {'order': 'not-list'}, {'group_labels': {'missing': 'B'}},
                        {'group_parents': {'A': ['B']}}, {'extra': 123}]:
            with self.subTest(changes=changes), self.assertRaises(ManagementError):
                self.manager.save_layout(changes)
        self.assertEqual(self.manager._meta()['environment_layout'], original)
        state = self.backend.env_state()
        state['envs'][0]['group'] = 'A'
        self.write(state)
        with self.assertRaises(ManagementError):
            self.manager.save_layout({'groups': ['B', 'C']})

    def test_removal_does_not_orphan_running_account_sessions(self):
        with self.assertRaises(ManagementError):
            self.manager.remove({'env_id': 'fb-008'})
        with self.assertRaises(ManagementError):
            self.manager.remove({'env_id': 'acct-second'})
        self.assertEqual(self.commands, [])

    def test_new_environment_can_be_opened_without_restart(self):
        self.manager._command = self.backend.command
        self.accounts.clear()
        result = self.manager.save({'create_only': True, 'env_id': 'fresh', 'display_name': '新建',
                                    'proxy': 'direct', 'locale': 'zh-CN'})
        self.assertEqual(result['restart_required'], [])
        self.assertTrue(result['fingerprint_seed'])

    def layout_backup(self):
        self.accounts.clear()
        state = self.backend.env_state()
        state['envs'] = state['envs'][:3]
        for row, group in zip(state['envs'], ['branch', 'other', 'main']):
            row['group'] = group
        self.write(state)
        self.manager.save_layout({'groups': ['main', 'branch', 'other', 'unused'],
            'group_parents': {'branch': 'main'}, 'group_labels': {'main': '总部', 'branch': '子组'},
            'order': ['fb-020', 'fb-012', 'fb-008'], 'collapsed': ['main']})
        self.manager._command = self.backend.command
        document = self.manager.backup({})['document']
        self.assertNotIn('private-', json.dumps(document))
        self.write({'envs': [], 'active': ''})
        self.manager._write_meta({'schema_version': 1, 'envs': {}, 'events': []})
        return document

    def test_layout_backup_restores_hierarchy_on_empty_profile(self):
        document = self.layout_backup()
        preview = self.manager.restore({'document': document})
        result = self.manager.restore({'document': document, 'action': 'apply',
            'preview_token': preview['preview_token'], 'env_ids': [e['env_id'] for e in document['envs']]})
        self.assertTrue(result['ok'])
        self.assertEqual(self.manager._meta()['environment_layout'], document['environment_layout'])

    def test_partial_layout_restore_preserves_local_groups(self):
        document = self.layout_backup()
        self.manager.save_layout({'groups': ['main', 'mine'], 'group_labels': {'main': '本地名称'}})
        preview = self.manager.restore({'document': document})
        result = self.manager.restore({'document': document, 'action': 'apply',
            'preview_token': preview['preview_token'], 'env_ids': ['fb-008']})
        self.assertTrue(result['ok'])
        layout = self.manager._meta()['environment_layout']
        self.assertEqual(layout['groups'], ['main', 'mine', 'branch'])
        self.assertEqual(layout['group_labels'], {'main': '本地名称', 'branch': '子组'})
        self.assertEqual(layout['group_parents'], {'branch': 'main'})

    def test_layout_backup_revalidates_before_any_native_writes(self):
        document = self.layout_backup()
        preview = self.manager.restore({'document': document})
        document['environment_layout']['group_labels']['main'] = '改名'
        with self.assertRaises(ManagementError):
            self.manager.restore({'document': document, 'action': 'apply',
                'preview_token': preview['preview_token'], 'env_ids': ['fb-008']})
        document['environment_layout']['group_parents']['main'] = 'branch'
        with self.assertRaises(ManagementError):
            self.manager.restore({'document': document})
        self.assertEqual(self.backend.env_state()['envs'], [])
        del document['environment_layout']
        self.assertEqual(len(self.manager.restore({'document': document})['changes']), 3)


if __name__ == '__main__':
    unittest.main()
