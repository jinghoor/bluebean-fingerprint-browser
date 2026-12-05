"""Scope enforcement tests: no browser activation is allowed before authorization."""
import json
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from session_browser_scope import SessionBrowserScopes
from lan_bridge import Bridge, BrowserExecutionLock
from browser_backend import BrowserBackend


class Backend:
    strict_resolution = False

    def live_state(self, **kwargs):
        return {"active": "fb-012", "envs": [{"env_id": f"fb-{i:03}"} for i in range(12, 23)]}

    def env_state(self):
        return self.live_state()


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.scopes = SessionBrowserScopes(Path(self.tmp.name) / 'grants.json')
        self.known = {f"fb-{i:03}" for i in range(12, 23)}
        self.bridge = Bridge.__new__(Bridge)
        self.bridge.browser_scopes = self.scopes
        self.bridge.execution_lock = BrowserExecutionLock()
        self.bridge._background_open_lock = threading.Lock()
        self.bridge.udd = Path(self.tmp.name)
        self.bridge._page_activity_lock = threading.Lock()
        self.bridge._page_activity = {}
        self.bridge._page_waiting = set()
        self.bridge.backend = Backend()
        self.bridge.permissions = {}
        self.calls = []
        self.bridge.ensure_live = lambda env: self.calls.append(('activate', env))
        self.bridge.run_step = lambda env, step, sid=None: self.calls.append(('step', env)) or {'step': 'read'}
        self.audit = patch('lan_bridge.audit')
        self.audit.start()

    def tearDown(self):
        self.audit.stop()
        self.tmp.cleanup()

    def grant(self, ids, sid='A'):
        return self.scopes.set(sid, ids, self.known)

    def task(self, **args):
        return self.bridge.run_task({'steps': [{'read': {}}], **args}, session_id='A')

    def test_empty_scope_denies_default(self):
        self.assertFalse(self.task()['ok'])
        self.assertEqual(self.calls, [])

    def test_account_bindings_persist_per_chat_and_drop_on_revoke(self):
        self.grant(['fb-020']); self.grant(['fb-020'], 'B')
        self.scopes.bind_account('A','fb-020','account-a')
        self.scopes.bind_account('B','fb-020','account-b')
        loaded=SessionBrowserScopes(self.scopes.path)
        self.assertEqual(loaded.selected_account('A','fb-020'),'account-a')
        self.assertEqual(loaded.selected_account('B','fb-020'),'account-b')
        self.grant(['fb-020','fb-021'])
        self.assertEqual(self.scopes.selected_account('A','fb-020'),'account-a')
        self.grant([]); self.grant(['fb-020'])
        self.assertIsNone(self.scopes.selected_account('A','fb-020'))
        with self.assertRaises(PermissionError): self.scopes.bind_account('A','fb-021','foreign')

    def test_empty_scope_denies_explicit(self):
        self.assertTrue(self.task(env='fb-020')['scope_denied'])
        self.assertEqual(self.calls, [])

    def test_single_uses_grant_not_active(self):
        self.grant(['fb-020'])
        self.assertTrue(self.task()['ok'])
        self.assertEqual(self.calls, [('activate', 'fb-020'), ('step', 'fb-020')])

    def test_granted_environment_maps_to_its_selected_isolated_account_session(self):
        self.grant(['fb-020'])
        self.bridge.env_management=type('Workspace',(),{'selected_session':lambda _self,env:'acct-unique-session' if env=='fb-020' else env})()
        self.assertTrue(self.task()['ok'])
        self.assertEqual(self.calls,[('activate','acct-unique-session'),('step','acct-unique-session')])

    def test_denies_unselected_before_activation(self):
        self.grant(['fb-020'])
        self.assertTrue(self.task(env='fb-012')['scope_denied'])
        self.assertEqual(self.calls, [])

    def test_mixed_targets_rejected_atomically(self):
        self.grant(['fb-020'])
        self.assertFalse(self.task(targets=['fb-020', 'fb-012'])['ok'])
        self.assertEqual(self.calls, [])

    def test_wildcard_means_selection(self):
        self.grant(['fb-020', 'fb-021'])
        self.assertEqual(list(self.task(targets=['*'])['per_env']), ['fb-020', 'fb-021'])
        self.assertNotIn(('activate', 'fb-012'), self.calls)

    def test_multiselect_above_parallel_limit_is_not_truncated(self):
        ids = [f'fb-{i:03}' for i in range(16, 23)]
        self.grant(ids)
        result = self.task()
        self.assertEqual(list(result['per_env']), ids)
        self.assertEqual(result['mode'], 'sequential')

    def test_sessions_are_independent(self):
        self.grant(['fb-020'])
        self.grant(['fb-021'], 'B')
        result = self.bridge.run_task({'steps': [{'read': {}}]}, session_id='B')
        self.assertEqual(list(result['per_env']), ['fb-021'])
        self.assertEqual(self.scopes.get('A')['env_ids'], ['fb-020'])

    def test_persists_across_restart(self):
        self.grant(['fb-020', 'fb-021'])
        self.assertEqual(SessionBrowserScopes(self.scopes.path).get('A')['env_ids'], ['fb-020', 'fb-021'])

    def test_unknown_and_wildcard_cannot_be_granted(self):
        for ids in [['fb-missing'], ['*'], 'fb-020', [None]]:
            with self.assertRaises(ValueError):
                self.grant(ids)

    def test_clear_revokes_access(self):
        self.grant(['fb-020'])
        self.grant([])
        self.assertFalse(self.task()['ok'])
        self.assertEqual(self.calls, [])

    def test_revoke_between_steps_stops_subsequent_step(self):
        self.grant(['fb-020'])
        def step(env, value, sid):
            self.calls.append(('step', env))
            self.grant([])
            return {'step': 'read'}
        self.bridge.run_step = step
        result = self.task(steps=[{'read': {}}, {'read': {}}])
        self.assertFalse(result['ok'])
        self.assertEqual(self.calls.count(('step', 'fb-020')), 1)

    def test_conflicting_or_invalid_targets_have_no_side_effect(self):
        self.grant(['fb-020'])
        for args in [{'env': 'fb-020', 'targets': ['fb-021']}, {'targets': '*'}, {'targets': [None]}]:
            self.assertFalse(self.task(**args)['ok'])
        self.assertEqual(self.calls, [])

    def test_failed_activation_does_not_run_step(self):
        self.grant(['fb-020'])
        def fail(env):
            raise RuntimeError('cannot activate')
        self.bridge.ensure_live = fail
        self.assertFalse(self.task()['ok'])
        self.assertEqual(self.calls, [])

    def test_denied_or_failed_step_stops_dependent_steps(self):
        self.grant(['fb-020'])
        for outcome in [{'denied': True, 'error': 'approval deny'}, {'ok': False, 'error': 'navigation failed'}]:
            self.calls.clear()
            self.bridge.run_step = lambda *args: self.calls.append('run') or outcome
            result = self.task(steps=[{'goto': {}}, {'read': {}}])
            self.assertFalse(result['ok'])
            self.assertEqual(self.calls.count('run'), 1)

    def test_malformed_steps_rejected_before_activation(self):
        self.grant(['fb-020'])
        for steps in [[{'unknown': {}}], [{'goto': 'https://example.com'}], [{'read': {}, 'wait': {}}]]:
            self.assertFalse(self.task(steps=steps)['ok'])
        self.assertEqual(self.calls, [])

    def test_read_sequence_activates_once_but_mutation_rechecks(self):
        self.grant(['fb-020'])
        result = self.task(steps=[{'read': {}}, {'observe': {}}, {'read': {}}, {'act': {'id': 'e0'}}, {'read': {}}])
        self.assertTrue(result['ok'])
        self.assertEqual(self.calls.count(('activate', 'fb-020')), 2)
        self.assertEqual(self.calls.count(('step', 'fb-020')), 5)

    def test_target_waits_do_not_repeat_activation(self):
        self.grant(['fb-020'])
        result=self.task(steps=[{'observe':{}},{'wait_for':{'selector':'#ready'}},
                                {'wait_for':{'text':'Done'}},{'read':{}}])
        self.assertTrue(result['ok'])
        self.assertEqual(self.calls.count(('activate','fb-020')),1)

    def test_target_wait_cannot_access_unselected_environment(self):
        self.grant(['fb-020'])
        result=self.task(env='fb-012',steps=[{'wait_for':{'selector':'#ready'}}])
        self.assertTrue(result['scope_denied'])
        self.assertEqual(self.calls,[])

    def test_failed_target_wait_stops_click_without_retry(self):
        self.grant(['fb-020'])
        self.bridge.run_step=lambda *args:self.calls.append('run') or {
            'ok':False,'action_sent':False,'error_code':'PAGE_CONDITION_TIMEOUT'}
        result=self.task(steps=[{'wait_for':{'selector':'#ready'}},{'act':{'id':'e0'}}])
        self.assertFalse(result['ok'])
        self.assertEqual(self.calls.count('run'),1)

    def test_scope_can_be_revoked_while_a_step_is_in_flight(self):
        self.grant(['fb-020'])
        entered, release = threading.Event(), threading.Event()
        output = []
        def slow(*args):
            entered.set()
            release.wait(2)
            return {'step': 'wait'}
        self.bridge.run_step = slow
        worker = threading.Thread(target=lambda: output.append(self.task(steps=[{'wait': {}}, {'read': {}}])))
        worker.start()
        saved = threading.Event()
        saver = threading.Thread(target=lambda: (self.grant([]), saved.set()))
        try:
            self.assertTrue(entered.wait(1))
            saver.start()
            self.assertTrue(saved.wait(.3), 'grant save blocked behind browser I/O')
        finally:
            release.set()
            worker.join(3)
            if saver.ident is not None:
                saver.join(3)
        self.assertFalse(output[0]['ok'])
        self.assertEqual(len(output[0]['per_env']['fb-020']['results']), 2)
        self.assertIn('请先', output[0]['per_env']['fb-020']['error'])

    def test_mutation_exception_marks_unknown_outcome_and_stops(self):
        self.grant(['fb-020'])
        def fail(*args):
            raise TimeoutError('lost click reply')
        self.bridge.run_step = fail
        result = self.task(steps=[{'act': {'id': 'e0'}}, {'read': {}}])
        self.assertFalse(result['ok'])
        steps = result['per_env']['fb-020']['results']
        self.assertEqual(len(steps), 1)
        self.assertTrue(steps[0]['outcome_unknown'])

    def test_strict_resolution_does_not_guess_from_url(self):
        backend = BrowserBackend.__new__(BrowserBackend)
        backend.strict_resolution = True
        backend.live_state = lambda: {'active': 'fb-020', 'envs': [{'env_id': 'fb-020', 'tabs': []}]}
        backend.targets = lambda: [{'id': 'foreign', 'url': 'https://example.org/?e=fb-020'}]
        with self.assertRaisesRegex(RuntimeError, 'authoritative'):
            backend.target_for_env('fb-020')

    def test_strict_resolution_uses_authoritative_target(self):
        backend = BrowserBackend.__new__(BrowserBackend)
        backend.strict_resolution = True
        backend.live_state = lambda: {'envs': [{'env_id': 'fb-020', 'tabs': [{'target_id': 'right'}]}]}
        backend.targets = lambda: [{'id': 'wrong'}, {'id': 'right'}]
        self.assertEqual(backend.target_for_env('fb-020')['id'], 'right')

    def test_native_selected_tab_wins_over_first_tab_and_visibility(self):
        backend = BrowserBackend()
        backend.live_state = lambda: {'active': 'fb-020', 'envs': [{
            'env_id': 'fb-020', 'tabs': [
                {'target_id': 'first', 'selected': False},
                {'target_id': 'second', 'selected': True},
            ],
        }]}
        backend.targets = lambda: [{'id': 'first'}, {'id': 'second'}]
        with patch.object(backend, '_visibility', side_effect=AssertionError):
            self.assertEqual(backend.target_for_env('fb-020')['id'], 'second')

    def test_duplicate_existing_urls_return_choices_without_opening_tab(self):
        self.grant(['fb-020'])
        tabs = [{'target_id': name, 'url': 'https://example.org/'}
                for name in ('one', 'two')]
        with patch.object(self.bridge, '_session_pages', return_value={'fb-020': ('fb-020', tabs)}):
            result = self.task(pages=[{'env': 'fb-020', 'url': 'https://example.org:443'}])
        self.assertEqual(result['error_code'], 'TAB_SELECTION_REQUIRED')
        self.assertEqual([tab['tab_id'] for tab in result['candidates']], ['one', 'two'])
        self.assertEqual(self.calls, [])

    def test_no_background_creation_on_old_kernel(self):
        backend = BrowserBackend()
        with patch.object(backend, 'live_state', return_value={}), patch('env_cli.send') as send:
            with self.assertRaises(RuntimeError):
                backend.open_background_tab('fb-020', 'https://example.org/')
        send.assert_not_called()

    def test_page_request_prefers_selected_reuses_url_and_opens_missing_url(self):
        self.grant(['fb-020'])
        backend = self.bridge.backend
        tabs = [
            {'target_id': 'first', 'url': 'https://example.org/', 'selected': False},
            {'target_id': 'second', 'url': 'https://example.org/orders', 'selected': True},
        ]
        backend.background_page = Mock(return_value=nullcontext())
        backend.step_context = nullcontext
        backend._cdp = Mock()
        backend.open_background_tab = Mock(return_value='new')
        self.bridge._run_step = Mock(return_value={'ok': True})
        with patch.object(self.bridge, '_session_pages', return_value={'fb-020': ('fb-020', tabs)}):
            selected = self.task(pages=[{'env': 'fb-020'}])
            matched = self.task(pages=[{'env': 'fb-020', 'url': 'https://example.org:443'}])
            opened = self.task(pages=[{'env': 'fb-020', 'url': 'https://example.org/cart'}])
        self.assertEqual(list(selected['per_page']), ['second'])
        self.assertEqual(list(matched['per_page']), ['first'])
        self.assertEqual(list(opened['per_page']), ['new'])
        backend.open_background_tab.assert_called_once_with('fb-020', 'https://example.org/cart')

    def test_pinned_tasks_only_resolve_tabs_from_the_bound_account(self):
        self.grant(['fb-020'])
        self.grant(['fb-020'], 'B')
        self.scopes.bind_account('A', 'fb-020', 'account-a')
        self.scopes.bind_account('B', 'fb-020', 'account-b')
        self.bridge.env_management = Mock()
        self.bridge.env_management.agent_session.side_effect = (
            lambda scopes, session, parent: scopes.selected_account(session, parent)
        )
        backend = self.bridge.backend
        backend.live_state = Mock(return_value={'envs': [
            {'env_id': f'account-{account}', 'tabs': [{
                'target_id': f'tab-{account}', 'url': 'https://example.org/orders', 'selected': True,
            }]} for account in ('a', 'b')
        ]})
        backend.background_page = Mock(return_value=nullcontext())
        backend.step_context = nullcontext
        backend._cdp = Mock()
        self.bridge._run_step = Mock(return_value={'ok': True})
        candidate = {'env': 'fb-020', 'url': 'https://example.org/orders'}
        args = {'pages': [candidate], 'steps': [{'observe': {}}]}
        self.assertEqual(list(self.bridge.run_task(args, session_id='A')['per_page']), ['tab-a'])
        self.assertEqual(list(self.bridge.run_task(args, session_id='B')['per_page']), ['tab-b'])
        mismatched = self.task(pages=[{'env': 'fb-020', 'tab_id': 'tab-b'}])
        self.assertFalse(mismatched['ok'])
        self.assertEqual(self.bridge._run_step.call_count, 2)

    def test_page_activity_stop_is_bound_to_the_requested_session_and_tab(self):
        stop_a = threading.Event()
        stop_b = threading.Event()
        self.bridge._page_activity.update({
            ('A', 'tab-a'): ('fb-020', 'Orders', stop_a),
            ('B', 'tab-b'): ('fb-021', 'Inventory', stop_b),
        })
        self.assertEqual(self.bridge.page_activity('A', 'tab-b')[0]['state'], 'running')
        self.assertFalse(stop_b.is_set())
        self.assertEqual(self.bridge.page_activity('A', 'tab-a')[0]['state'], 'stopping')
        self.assertTrue(stop_a.is_set())

    def test_independent_requests_overlap_with_same_tab_serialized_across_sessions(self):
        self.grant(['fb-020'])
        self.grant(['fb-020'], 'B')
        self.bridge.permissions['max_parallel'] = 2
        backend = self.bridge.backend
        backend.background_page = Mock(return_value=nullcontext())
        backend.step_context = nullcontext
        backend._cdp = Mock()
        tabs = [{'target_id': target, 'url': f'https://example.org/{target}'}
                for target in ('one', 'two', 'three')]
        started = {label: threading.Event() for label in ('first', 'same', 'other', 'limit')}
        release = threading.Event()

        def step(env, step, session):
            label = step['type']['text']
            started[label].set()
            if label in ('first', 'other') and not release.wait(4):
                raise TimeoutError('test did not release the running actions')
            return {'ok': True}

        def submit(tab_id, label, session):
            return self.bridge.run_task({'pages': [{'env': 'fb-020', 'tab_id': tab_id,
                'steps': [{'type': {'id': 'e0', 'text': label}}]}]}, session_id=session)

        self.bridge._run_step = step
        with patch.object(self.bridge, '_session_pages', return_value={'fb-020': ('fb-020', tabs)}):
            with ThreadPoolExecutor(max_workers=4) as workers:
                first = workers.submit(submit, 'one', 'first', 'A')
                try:
                    self.assertTrue(started['first'].wait(2))
                    same = workers.submit(submit, 'one', 'same', 'B')
                    other = workers.submit(submit, 'two', 'other', 'B')
                    self.assertTrue(started['other'].wait(2))
                    limited = workers.submit(submit, 'three', 'limit', 'B')
                    self.assertFalse(started['limit'].wait(.1))
                    self.assertFalse(started['same'].is_set())
                    self.assertTrue(self.bridge.execution_busy())
                    self.assertEqual([item['tab_id'] for item in self.bridge.page_activity('A')], ['one'])
                    self.assertEqual([item['tab_id'] for item in self.bridge.page_activity('B')], ['two'])
                finally:
                    release.set()
                self.assertTrue(all(job.result(timeout=3)['ok'] for job in (first, same, other, limited)))
        self.assertTrue(started['same'].is_set())
        self.assertEqual(self.bridge.page_activity('B'), [])
        self.assertFalse(self.bridge.execution_busy())

    def test_independent_requests_reuse_a_tab_opened_during_planning(self):
        self.grant(['fb-020'])
        backend = self.bridge.backend
        backend.background_page = Mock(return_value=nullcontext())
        backend.step_context = nullcontext
        backend._cdp = Mock()
        self.bridge._run_step = Mock(return_value={'ok': True})
        both_planned = threading.Barrier(2, timeout=3)
        url = 'https://example.org/shared'
        tabs = []

        def catalog(session, environments):
            snapshot = list(tabs)
            if not self.bridge._background_open_lock.locked():
                both_planned.wait()
            return {'fb-020': ('fb-020', snapshot)}

        def open_tab(owner, url):
            tabs.append({'target_id': 'new', 'url': url})
            return 'new'

        backend.open_background_tab = Mock(side_effect=open_tab)
        with patch.object(self.bridge, '_session_pages', side_effect=catalog):
            with ThreadPoolExecutor(max_workers=2) as workers:
                results = list(workers.map(lambda _: self.task(
                    pages=[{'env': 'fb-020', 'url': url}]), range(2)))
        self.assertTrue(all(result['ok'] and list(result['per_page']) == ['new'] for result in results))
        backend.open_background_tab.assert_called_once_with('fb-020', url)

    def test_closing_a_tab_during_a_wait_clears_activity_and_skips_later_steps(self):
        self.grant(['fb-020'])
        backend = self.bridge.backend
        backend.background_page = Mock(return_value=nullcontext())
        backend._owned_background_tab = Mock(return_value=None)
        self.bridge._run_step = Mock()
        tab = {'target_id': 'closed-tab', 'url': 'https://example.org/', 'selected': True}
        with patch.object(self.bridge, '_session_pages', return_value={'fb-020': ('fb-020', [tab])}):
            reply = self.task(pages=[{'env': 'fb-020', 'steps': [
                {'wait': {'ms': 0}}, {'observe': {}},
            ]}])
        self.assertFalse(reply['ok'])
        self.assertIn('已关闭', reply['per_page']['closed-tab']['error'])
        self.assertEqual(self.bridge.page_activity('A'), [])
        self.bridge._run_step.assert_not_called()

    def test_stopping_a_tab_dismisses_its_pending_approval(self):
        self.grant(['fb-020'])
        backend = self.bridge.backend = BrowserBackend()
        backend._cdp = Mock()
        backend._owned_background_tab = Mock(return_value={'selected': True})
        self.bridge._approval_lock = threading.Lock()
        self.bridge.approval_seq = 0
        self.bridge.permissions.update(preset='workspace', approval_timeout_s=4)
        tab = {'target_id': 'tab', 'url': 'https://example.org/', 'selected': True}
        request = self.bridge.udd / 'approval-request.json'
        with patch.object(self.bridge, '_session_pages', return_value={'fb-020': ('fb-020', [tab])}):
            with ThreadPoolExecutor(max_workers=1) as workers:
                pending = workers.submit(self.task, pages=[{'env': 'fb-020', 'steps': [
                    {'type': {'id': 'e0', 'text': 'should not be written'}},
                ]}])
                deadline = time.monotonic() + 2
                while not request.exists() and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertTrue(request.exists())
                self.assertEqual(self.bridge.page_activity('A')[0]['state'], 'waiting')
                self.bridge.page_activity('A', 'tab')
                result = pending.result(timeout=2)['per_page']['tab']
        self.assertEqual(result['error_code'], 'TAB_TASK_CANCELLED')
        self.assertFalse(request.exists())
        self.assertEqual(self.bridge.page_activity('A'), [])
        backend._cdp.return_value.send.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
