"""DSH response contracts, safe verification gates and endpoint publication."""
from __future__ import annotations

from contextlib import nullcontext
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lan_bridge
import _runtime_state
from browser_backend import BackgroundTabInUse, BrowserBackend, BrowserControlUnavailable, Observation
from browser_results import COMPACT_LIMIT, compact_defaults, compact_result
from lan_bridge import Bridge
from page_readiness import wait_for


class CompactResults(unittest.TestCase):
    def setUp(self):
        self.row = dict(id="abc:e1", tag="input", role="checkbox", name="选择", checked=False,
                        selector="#box", disabled=False, required=True, in_viewport=False,
                        clickable=False, bbox=[1, 2, 30, 20], point=[12, 5], readonly=True,
                        context_path=[["shadow", "#form"]], row="42")
        self.observation = dict(step="observe", title="Fixture", elements=[self.row],
                                epoch=123, document_token="token", next_offset=15)

    def compact(self, result):
        raw = {"ok": True, "mode": "parallel", "per_page": {"tab": {"env": "A", "results": [result]}}}
        before = json.dumps(raw)
        compact = compact_result(raw)
        self.assertEqual(json.dumps(raw), before)
        return compact["per_page"]["tab"]["results"][0]

    def test_only_model_calls_get_smaller_windows(self):
        payload = {"steps": [{"observe": {}}, {"scroll": {"delta_y": 110}}],
                   "pages": [{"env": "A"}, {"env": "B", "steps": [{"observe": {"limit": 183}}]}]}
        model = compact_defaults(payload)
        self.assertEqual(model['steps'][0]['observe']['limit'], COMPACT_LIMIT)
        self.assertTrue(model['steps'][1]['scroll']['viewport_only'])
        self.assertEqual(model['pages'][1]['steps'][0]['observe']['limit'], 183)
        self.assertNotIn('limit', payload['steps'][0]['observe'])
        bridge = Bridge.__new__(Bridge)
        bridge._dispatch_task = Mock(return_value={'ok': True})
        bridge.run_task(payload, session_id="client")
        bridge._dispatch_task.assert_called_once_with(payload, "client")

    def test_invalid_format_never_executes(self):
        bridge = Bridge.__new__(Bridge)
        bridge._dispatch_task = Mock()
        self.assertFalse(bridge.run_task({"response_format": "invalid"})["ok"])
        bridge._dispatch_task.assert_not_called()

    def test_compact_keeps_false_states_and_opaque_ids(self):
        observation = self.compact(self.observation)
        item = observation['elements'][0]
        for name in ('id', 'selector', 'tag', 'role', 'checked', 'in_viewport', 'clickable',
                     'row', 'required', 'readonly', 'context_path'):
            self.assertEqual(item[name], self.row[name])
        self.assertNotIn("bbox", item)
        self.assertEqual(observation["next_offset"], 15)
        self.assertNotIn("document_token", observation)

    def test_scroll_visual_and_aria_evidence_remain_available(self):
        obs = {**self.observation, 'visual': {'data': 'frame', 'mimeType': 'image/jpeg'},
               'visual_status': 'captured', 'viewport': [800, 600], 'accessibility': [
                   {'role': {'value': 'button'}, 'name': {'value': 'Save'}, 'backendDOMNodeId': 3,
                    'properties': [{'name': 'pressed', 'value': {'value': False}}]}]}
        nested = self.compact({'step': 'scroll', 'observation': obs})['observation']
        self.assertEqual(nested['visual'], obs['visual'])
        self.assertEqual(nested['viewport'], [800, 600])
        self.assertEqual(nested['elements'][0]['bbox'], self.row['bbox'])
        self.assertEqual(nested['accessibility'], [{'role': 'button', 'name': 'Save', 'pressed': False}])

    def test_error_and_no_replay_evidence_survive_compaction(self):
        result = dict(ok=False, step="type", typed="do-not-echo", verified=False,
                      action_sent=True, outcome_unknown=True, error_code="EDIT_NOT_VERIFIED",
                      next_action="observe", error="field mismatch")
        compact = self.compact(result)
        self.assertNotIn("do-not-echo", json.dumps(compact))
        self.assertEqual(compact["typed_length"], len(result.pop("typed")))
        self.assertEqual({k: compact[k] for k in result}, result)
        self.assertEqual(self.compact({'step': 'act', 'snapshot_warning': 'lost'})['snapshot_warning'], 'lost')

    def test_choice_preview_announces_remaining_options(self):
        self.row.update(options=[dict(value=str(i), label="item", selected=False, disabled=False)
                                 for i in range(120)], option_count=800, selected_values=["892"])
        row = self.compact(self.observation)['elements'][0]
        self.assertEqual(row['option_count'], 800)
        self.assertEqual(row['next_option_offset'], len(row['options']))
        self.assertEqual(row['selected_values'], ["892"])

    def test_does_not_duplicate_password_or_long_values(self):
        self.row.update(input_type="password", value="fixture-secret")
        self.assertNotIn("fixture-secret", json.dumps(self.compact(self.observation)))
        self.row.update(input_type="text", value="x" * 450)
        row = self.compact(self.observation)['elements'][0]
        self.assertEqual(row['value_length'], 450)
        self.assertLess(len(row['value']), 450)


class SafeActions(unittest.TestCase):
    def setUp(self):
        self.bridge = Bridge.__new__(Bridge)
        self.bridge.execution_lock = lan_bridge.BrowserExecutionLock()
        self.bridge.permissions = {"preset": "full"}
        self.bridge.backend = Mock()
        self.bridge.backend.step_context.side_effect = nullcontext
        self.bridge.backend.pending_dialog.return_value = None
        self.bridge.snapshots = {}
        self.bridge.ensure_live = Mock()
        self.audit = patch("lan_bridge.audit")
        self.audit.start()
        self.addCleanup(self.audit.stop)

    def test_edit_mismatch_stops_dependents_in_foreground(self):
        for verified in (False, None):
            self.bridge.backend.type_text.return_value = {'verified': verified, 'typed': 'text'}
            task = {"env": "A", "steps": [{"type": {"id": "field", "text": "text"}}, {"act": {"id": "go"}}]}
            result = self.bridge.run_task(task)
            self.assertFalse(result["ok"])
            step = result["per_env"]["A"]["results"][0]
            self.assertEqual(step['error_code'], "EDIT_NOT_VERIFIED")
            self.assertTrue(step["outcome_unknown"])
            self.bridge.backend.act.assert_not_called()
            self.bridge.backend.snapshot.assert_not_called()

    def test_dialog_does_not_snapshot_or_advance(self):
        self.bridge.backend.act.return_value = {'trusted': True}
        self.bridge.backend.pending_dialog.return_value = {'dialog_open': True, 'message': 'confirm?'}
        result = self.bridge.run_task({"env": "A", "steps": [{"act": {"id": "go"}}, {"read": {}}]})
        self.assertFalse(result["ok"])
        self.bridge.backend.snapshot.assert_not_called()
        self.bridge.backend.read.assert_not_called()

    def test_wait_cannot_request_an_internal_mutation(self):
        with self.assertRaises(ValueError):
            self.bridge.run_step("A", {"wait_for": {"selector": ".x", "auto_scroll": True}})
        self.bridge.backend.wait_for.assert_not_called()

    def test_bad_boolean_does_not_click(self):
        with self.assertRaises(ValueError):
            self.bridge.run_step("A", {"check": {"id": "box", "checked": "false"}})
        self.bridge.backend.set_checked.assert_not_called()

    def test_pinned_reuse_rechecks_ownership_even_without_listing_all_pages(self):
        backend = BrowserBackend(port=9000)
        client = Mock()
        backend.targets = Mock()
        backend._owned_background_tab = Mock(side_effect=[{"target_id": "tab"}, None])
        with backend.background_page("chat", "A", "tab", lambda: None):
            backend._sessions[backend.background_key()] = ("tab", client)
            with backend.step_context():
                self.assertIs(backend._cdp("A"), client)
            with backend.step_context(), self.assertRaises(BrowserControlUnavailable):
                backend._cdp("A")
        client.close.assert_called_once()
        backend.targets.assert_not_called()

    def test_preview_change_or_frame_timeout_stops_before_scroll(self):
        viewport = dict(width=1000, height=800, token="doc", hidden=False)
        for after in (None, dict(viewport, token="next"), dict(viewport, width=850),
                      dict(viewport, hidden=True)):
            with self.subTest(after=after):
                backend = BrowserBackend(port=9000)
                client = Mock()
                client.evaluate.side_effect = [viewport, after]
                backend._cdp = Mock(return_value=client)
                backend.cursor_event = Mock()
                backend._owned_background_tab = Mock(return_value={"selected": False})
                authorize = Mock()
                with backend.background_page("chat", "A", "tab", authorize):
                    result = backend.scroll("A")
                self.assertEqual(result["error_code"], "SCROLL_VIEW_CHANGED")
                self.assertFalse(result["action_sent"])
                self.assertEqual(result["next_action"], "observe")
                authorize.assert_called_once()
                client.send.assert_not_called()
                backend.cursor_event.assert_not_called()

    def test_field_wait_requires_a_real_target(self):
        for field, value in (("checked", False), ("expanded", True), ("selected", []), ("value", "text")):
            with self.assertRaises(ValueError):
                wait_for(Mock(), {field: value})

    def test_replaced_target_identity_is_never_dropped(self):
        backend = BrowserBackend(port=9000)
        client = Mock()
        client.evaluate.return_value = {"stale_target": True, "reason": "target_changed"}
        backend._cdp = Mock(return_value=client)
        backend.observations["A"] = Observation("A", 1, [dict(id="old", tag="button", name="Old",
            selector="#target", href="", bbox=[0, 0, 40, 20])], "doc")
        reply = backend.act("A", "old")
        self.assertEqual(reply["error_code"], "STALE_OBSERVATION")
        self.assertEqual(client.evaluate.call_count, 1)
        client.send.assert_not_called()

    def test_unchanged_document_is_not_polled_again_for_no_match(self):
        backend = BrowserBackend(port=9000)
        client = Mock()
        client.evaluate.return_value = json.dumps({"elements": [], "ready": "complete", "document_token": "d"})
        backend._cdp = Mock(return_value=client)
        self.assertEqual(backend.observe("A", query="missing")["elements"], [])
        client.evaluate.assert_called_once()

    def test_observe_retries_only_loading_or_destroyed_context(self):
        backend = BrowserBackend(port=9000)
        client = Mock()
        client.evaluate.side_effect = [RuntimeError("Execution context was destroyed"),
                                       '{"elements":[],"ready":"loading"}',
                                       '{"elements":[{"id":"e0"}],"ready":"interactive"}']
        backend._cdp = Mock(return_value=client)
        with patch("browser_backend.time.sleep"):
            self.assertEqual(len(backend.observe("A")["elements"]), 1)
        self.assertEqual(client.evaluate.call_count, 3)
        client.send.assert_not_called()


class ExactTargetTests(unittest.TestCase):
    def setUp(self):
        self.backend = BrowserBackend(port=9000)
        self.status = dict(ok=True, tab_status_version=1, env='A', target_id='tab',
                           owned=True, selected=False, shared_agent_input=True)
        self.native = dict(envs=[dict(env_id='A', tabs=[dict(target_id='tab', selected=True)])],
                           shared_agent_input=True)
        self.backend._live_cache = (0, {**self.native, 'tab_status_version': 1, 'tab_status_port': 9234})
        self.request = self.backend._kernel_request = Mock(return_value=self.status)
        self.list = self.backend.live_state = Mock(return_value=self.native)

    def test_every_event_checks_the_exact_current_owner(self):
        authorize = Mock()
        self.request.side_effect = [self.status, {**self.status, 'selected': True},
                                    {**self.status, 'owned': False}]
        with self.backend.background_page('session', 'A', 'tab', authorize):
            self.assertFalse(self.backend.require_background_input('A', 'tab')['selected'])
            self.assertTrue(self.backend.require_background_input('A', 'tab')['selected'])
            with self.assertRaises(BrowserControlUnavailable):
                self.backend.require_background_input('A', 'tab')
        self.assertEqual(authorize.call_count, 3)
        self.assertEqual(self.request.call_count, 3)
        for call in self.request.call_args_list:
            self.assertEqual(call.args, ({'env': 'A', 'tab_status': 'tab'},))
            self.assertEqual(call.kwargs['expected_port'], 9234)
        self.list.assert_not_called()

    def test_revoked_scope_and_unavailable_shared_input_stop_before_action(self):
        authorize = Mock(side_effect=[None, PermissionError('revoked')])
        self.request.return_value = {**self.status, 'selected': True, 'shared_agent_input': False}
        with self.backend.background_page('session', 'A', 'tab', authorize):
            with self.assertRaises(BackgroundTabInUse):
                self.backend.require_background_input('A', 'tab')
            with self.assertRaises(PermissionError):
                self.backend.require_background_input('A', 'tab')
        self.assertEqual(self.request.call_count, 1)
        self.list.assert_not_called()

    def test_bad_reply_cannot_authorize_or_redirect_input(self):
        for key, value in [('env', 'B'), ('target_id', 'other'), ('selected', 0), ('owned', 1),
                           ('ok', False), ('tab_status_version', True), ('shared_agent_input', 'yes')]:
            with self.subTest(key=key):
                self.request.return_value = {**self.status, key: value}
                with self.assertRaises(BrowserControlUnavailable):
                    self.backend._owned_background_tab('A', 'tab')
        self.list.assert_not_called()

    def test_selected_tab_also_requires_native_shared_input_capability(self):
        self.backend._live_cache[1]["shared_agent_input"] = False
        self.request.return_value = {**self.status, 'selected': True}
        with self.backend.background_page('session', 'A', 'tab', lambda: None):
            with self.assertRaises(BackgroundTabInUse):
                self.backend.require_background_input('A', 'tab')
        self.list.assert_not_called()

    def test_transport_failure_and_old_protocol_use_fresh_native_data(self):
        self.request.side_effect = TimeoutError()
        self.list.side_effect = [self.native, {'envs': []}, self.native]
        self.assertTrue(self.backend._owned_background_tab('A', 'tab')['selected'])
        self.assertIsNone(self.backend._owned_background_tab('A', 'tab'))
        self.backend._status_retry_after = 0
        self.backend._live_cache = (0, self.native)
        self.assertTrue(self.backend._owned_background_tab('A', 'tab')['selected'])
        self.assertEqual(self.request.call_count, 1)
        self.assertEqual(self.list.call_count, 3)
        self.assertTrue(all(c.kwargs == {'max_age': 0} for c in self.list.call_args_list))

    def test_changed_port_is_rejected_before_connection(self):
        backend = BrowserBackend(port=9000)
        backend.KERNEL_PORT_FILE = Mock()
        backend.KERNEL_PORT_FILE.read_text.return_value = '4444'
        backend.KERNEL_TOKEN_FILE = Mock()
        with patch('socket.create_connection') as connect, self.assertRaises(ConnectionError):
            backend._kernel_request({'env': 'A', 'tab_status': 'tab'}, timeout=1, expected_port=9234)
        connect.assert_not_called()
        backend.KERNEL_TOKEN_FILE.read_text.assert_not_called()

    def test_validated_connection_stays_in_its_environment(self):
        with self.backend.background_page('session', 'A', 'tab', lambda: None):
            with self.backend.step_context():
                self.backend._step_local.connections[self.backend.background_key()] = Mock()
                with self.assertRaises(BrowserControlUnavailable):
                    self.backend._cdp('B')

    def test_explicit_only_planning_revalidates_the_bound_account(self):
        bridge = Bridge.__new__(Bridge)
        bridge.backend = self.backend
        bridge._session_environment = Mock(return_value='A')
        self.backend.targets = Mock(return_value=[dict(id='tab', title='local')])
        explicit = [{'env': 'parent', 'tab_id': 'tab'}]
        catalog = bridge._task_pages('session', ['parent'], explicit)
        self.assertEqual(catalog['parent'][0], 'A')
        self.assertEqual(catalog['parent'][1][0]['title'], 'local')
        self.list.assert_not_called()
        bridge._task_pages('session', ['parent'], [dict(env='parent')])
        self.list.assert_called_once_with(max_age=0)
        self.request.return_value = {**self.status, 'owned': False}
        with self.assertRaises(BrowserControlUnavailable):
            bridge._task_pages('session', ['parent'], explicit)


class StartTests(unittest.TestCase):
    def test_config_is_only_published_after_bind(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(lan_bridge, 'TOKEN_FILE', Path(tmp)/'state.json'):
            port, token = lan_bridge.load_token(0)
            self.assertEqual(port, 0)
            self.assertFalse(lan_bridge.TOKEN_FILE.exists())
            lan_bridge.publish_endpoint(12345, token)
            self.assertEqual(lan_bridge.load_token(12345), (12345, token))

    def test_transient_file_contention_only_retries_publication(self):
        original = os.replace
        for code in (5, 32, 33):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'state.json'
                path.write_text('original', encoding='utf8')
                error = PermissionError()
                error.winerror = code
                def replace(src, dst):
                    if save.call_count == 1:
                        raise error
                    self.assertEqual(path.read_text(encoding='utf8'), 'original')
                    original(src, dst)
                with patch('lan_bridge.TOKEN_FILE', path), patch('_runtime_state.time.sleep') as sleep, \
                     patch('_runtime_state.os.replace', side_effect=replace) as save:
                    lan_bridge.publish_endpoint(1234, "test-only")
                    self.assertEqual(save.call_count, 2)
                    self.assertEqual(save.call_args_list[0], save.call_args_list[1])
                    sleep.assert_called_once()
                    self.assertEqual(lan_bridge.load_token(1234), (1234, "test-only"))
                self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_locked_or_unwritable_state_is_preserved_and_caller_gets_error(self):
        for code, attempts in ((5, 5), (32, 5), (33, 5), (112, 1), (None, 1)):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / '.startup-browser.json'
                path.write_text('original', encoding='utf8')
                error = PermissionError()
                error.winerror = code
                with patch('_runtime_state.os.replace', side_effect=error) as save, \
                     patch('_runtime_state.time.sleep') as sleep, self.assertRaises(PermissionError):
                    _runtime_state.atomic_json(path, {"reused": True})
                self.assertEqual(save.call_count, attempts)
                self.assertEqual(sleep.call_count, attempts - 1)
                self.assertEqual(path.read_text(encoding='utf8'), 'original')
                self.assertEqual(list(Path(tmp).iterdir()), [path])

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_shortcut_state_replaced_when_real_windows_reader_releases(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '.startup-browser.json'
            path.write_text('original', encoding='utf8')
            with path.open('r', encoding='utf8') as reader, \
                 patch('_runtime_state.time.sleep', side_effect=lambda _: reader.close()) as sleep:
                _runtime_state.atomic_json(path, {"reused": True})
            self.assertGreaterEqual(sleep.call_count, 1)
            self.assertTrue(json.loads(path.read_text(encoding='utf8'))["reused"])
            self.assertEqual(list(Path(tmp).iterdir()), [path])


if __name__ == '__main__':
    unittest.main()
