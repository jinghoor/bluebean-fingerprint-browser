"""Control-plane and targeting regressions. All transports are fake or loopback."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import socket
import struct
import sys
import threading
import time
import unittest
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _env_driver import Cdp
from browser_backend import BrowserBackend, BrowserCdp, BrowserControlUnavailable
from browser_task_control import BrowserJob, BrowserJobs
from lan_bridge import Bridge, BrowserExecutionLock, audit, page_steps
from page_readiness import wait_for


def catalog():
    return {"ok": True, "tab_catalog_version": 1, "envs": [
        {"env_id": "b", "tabs": []},
        {"env_id": "a", "tabs": [
            {"target_id": "a1", "selected": True, "url": "https://example.invalid/", "title": "测试"},
            {"target_id": "a2", "selected": False, "url": "https://example.invalid/", "title": "测试"},
        ]},
    ]}


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.backend = b = BrowserBackend(port=7000)
        b._live_cache = (time.monotonic(), {"tab_status_version": 1, "tab_status_port": 9000,
                                             "tab_catalog_version": 1})
        b._kernel_request = Mock(return_value=catalog())
        b.live_state = Mock(return_value=catalog())

    def test_reads_every_time_and_reconciles_selected_account(self):
        b = self.backend
        bridge = Bridge.__new__(Bridge)
        bridge.backend = b
        bridge._session_environment = Mock(side_effect=lambda session, env: "b" if env == "z" else "a")
        first = bridge._session_pages("test", ["x", "y", "z"])
        second_data = catalog()
        second_data["envs"][1]["tabs"].pop(0)
        b._kernel_request.return_value = second_data
        second = bridge._session_pages("test", ["x", "y", "z"])
        self.assertEqual([len(first["x"][1]), len(second["x"][1])], [2, 1])
        self.assertEqual(first["x"], first["y"])
        self.assertEqual(first["z"], ("b", []))
        self.assertEqual(bridge._session_environment.call_count, 6)
        self.assertEqual(b._kernel_request.call_count, 2)
        self.assertEqual(b._kernel_request.call_args.args, ({"tab_catalog": ["a", "b"]},))
        self.assertEqual(b._kernel_request.call_args.kwargs["expected_port"], 9000)
        b.live_state.assert_not_called()

    def test_no_grants_no_native_request(self):
        b = self.backend
        self.assertEqual(b.tab_catalog([]), {})
        bridge = Bridge.__new__(Bridge)
        bridge.backend = b
        bridge._session_environment = Mock(side_effect=PermissionError)
        with self.assertRaises(PermissionError):
            bridge._session_pages("test", ["a"])
        b._kernel_request.assert_not_called()
        b.live_state.assert_not_called()

    def test_unsupported_or_large_requests_get_fresh_file_state(self):
        for version, ids in ((None, ["a"]), (True, ["a"]), (1, [str(i) for i in range(33)]),
                             (1, ["测"*200])):
            b = self.backend
            b._live_cache[1]["tab_catalog_version"] = version
            rows = b.tab_catalog(ids)
            self.assertNotIn("b", rows)
            b.live_state.assert_called_with(max_age=0)
        b._kernel_request.assert_not_called()

    def test_too_large_is_never_truncated(self):
        self.backend._kernel_request.return_value = {"ok": False, "error": "tab catalog too large"}
        self.assertEqual(len(self.backend.tab_catalog(["a"])["a"]), 2)
        self.backend.live_state.assert_called_once_with(max_age=0)

    def test_transient_read_failure_does_not_disable_per_event_checks(self):
        b = self.backend
        b._kernel_request.side_effect = TimeoutError
        for _ in range(2):
            self.assertEqual(len(b.tab_catalog(["a"])["a"]), 2)
        self.assertEqual(b.tab_status_port, 9000)
        self.assertEqual(b.live_state.call_count, 2)
        b._kernel_request.assert_called_once()

    def test_malformed_or_partial_catalog_does_not_grant_access_or_open_a_page(self):
        for mutate in (
            lambda r: r.update(ok=1), lambda r: r.update(tab_catalog_version=True),
            lambda r: r.update(envs=None), lambda r: r["envs"].pop(0),
            lambda r: r["envs"][0].update(env_id="other"),
            lambda r: r["envs"][0].update(env_id="a"),
            lambda r: r["envs"][0].update(tabs={}),
            lambda r: r["envs"][0]["tabs"].append(r["envs"][1]["tabs"][0]),
            *(lambda r, k=k, v=v: r["envs"][1]["tabs"][0].update({k:v})
              for k, v in (("title", 1), ("url", []), ("selected", None),
                           ("selected", 1), ("target_id", ""), ("target_id", "a2"))),
        ):
            result = catalog()
            mutate(result)
            self.backend._kernel_request.return_value = result
            with self.assertRaises(BrowserControlUnavailable):
                self.backend.tab_catalog(["a", "b"])
        self.backend.live_state.assert_not_called()

    def test_windows_releases_only_completed_read_only_status_sockets(self):
        b = BrowserBackend(port=7000)
        b.KERNEL_PORT_FILE = Mock()
        b.KERNEL_TOKEN_FILE = Mock()
        b.KERNEL_PORT_FILE.read_text.return_value = "9000"
        b.KERNEL_TOKEN_FILE.read_text.return_value = "fixture"
        with patch("browser_backend.sys.platform", "win32"), patch("socket.create_connection") as opened:
            conn = opened.return_value.__enter__.return_value
            for req in ({"env":"a","tab_status":"t"}, {"tab_catalog":["a"]}):
                conn.reset_mock()
                conn.recv.side_effect = [b'{"ok"', b':true}\n']
                self.assertTrue(b._kernel_request(req, 1, expected_port=9000)["ok"])
                conn.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_LINGER,
                                                        struct.pack("HH", 1, 0))
                self.assertEqual(conn.recv.call_count, 2)
                self.assertEqual(conn.method_calls[-1][0], "setsockopt")
            for req in ({"env":"a","ops":[]}, {"tab_catalog":["a"],"ops":[]}):
                conn.reset_mock()
                conn.recv.side_effect = [b'{"ok":true}\n']
                self.assertTrue(b._kernel_request(req, 1, expected_port=9000)["ok"])
                conn.setsockopt.assert_not_called()
            conn.reset_mock()
            conn.recv.side_effect = [b'{"ok":', b'']
            with self.assertRaises(ConnectionError):
                b._kernel_request({"tab_catalog":["a"]}, 1, expected_port=9000)
            conn.setsockopt.assert_not_called()
            conn.reset_mock()
            conn.recv.side_effect = [b'{"ok":true}\n']
            conn.setsockopt.side_effect = OSError()
            self.assertTrue(b._kernel_request({"tab_catalog":["a"]}, 1, expected_port=9000)["ok"])
            conn.sendall.assert_called_once()

    def test_endpoint_hint_must_be_exact_fresh_and_still_owned(self):
        b = self.backend
        target = {"id":"T", "webSocketDebuggerUrl":"ws://127.0.0.1:7000/devtools/page/T"}
        b.targets = Mock(return_value=[{"id":"T", "fresh":True}])
        b._owned_background_tab = Mock(return_value={"selected":False})
        with b.background_page("s", "a", "T", Mock(), endpoint=(time.monotonic(), target)):
            self.assertEqual(b._background_target("a", "T"), target)
            b.targets.assert_not_called()
            self.assertTrue(b._background_target("a", "T")["fresh"])
        for age, entry in ((1, target), (0, {**target, "id":"B"}),
                           (0, {**target, "webSocketDebuggerUrl":"ws://127.0.0.1:7000/devtools/page/B"})):
            with b.background_page("s","a","T",Mock(),endpoint=(time.monotonic()-age,entry)):
                self.assertTrue(b._background_target("a", "T")["fresh"])
        b._owned_background_tab.return_value = None
        with b.background_page("s","a","T",Mock(),endpoint=(time.monotonic(),target)):
            with self.assertRaises(BrowserControlUnavailable):
                b._background_target("a", "T")


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.now = 1.
        self.jobs = BrowserJobs(maximum=2, ttl=60, clock=lambda: self.now)
        self.ticket = {"call_id":"a"*64, "attempt_id":"b"*32, "task":{"test":"not retained"}}

    def test_active_and_completed_duplicate_cannot_repeat_an_action(self):
        started, release = threading.Event(), threading.Event()
        parent = []
        def run(task, *, session_id, job):
            parent.append(job)
            started.set()
            return {"ok":release.wait(3)}
        duplicate = {**self.ticket, "attempt_id":"c"*32}
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.jobs.dispatch, "chat", self.ticket, run)
            self.assertTrue(started.wait(1))
            try:
                result = self.jobs.dispatch("chat", duplicate, run)
                self.assertEqual(result["error_code"], "TASK_ALREADY_RECEIVED")
                self.assertTrue(result["running"])
                self.jobs.dispatch("chat", duplicate, run, cancel=True)
                self.jobs.dispatch("other-chat", self.ticket, run, cancel=True)
                self.assertFalse(parent[0].stop.is_set())
            finally:
                release.set()
            self.assertTrue(future.result(2)["ok"])
        result = self.jobs.dispatch("chat", duplicate, run)
        self.assertFalse(result["running"])
        self.assertTrue(result["outcome_unknown"])
        self.assertEqual(len(parent), 1)
        self.assertNotIn("not retained", str(vars(self.jobs)))

    def test_cancel_before_delivery_and_scope(self):
        run = Mock(return_value={"ok":True})
        self.jobs.dispatch("s", self.ticket, run, cancel=True)
        self.assertEqual(self.jobs.dispatch("s", self.ticket, run)["error_code"], "TASK_CANCELLED")
        run.assert_not_called()
        self.assertTrue(self.jobs.dispatch("other", self.ticket, run)["ok"])

    def test_cancel_fans_out_only_within_the_request(self):
        def run(task, *, session_id, job):
            page, sibling = job.page_stop(), job.page_stop()
            page.set()
            self.assertFalse(sibling.is_set())
            self.assertTrue(self.jobs.dispatch(session_id, self.ticket, None, cancel=True)["stopping"])
            self.assertTrue(sibling.is_set() and job.page_stop().is_set())
            job.check()
        reply = self.jobs.dispatch("s", self.ticket, run)
        self.assertEqual(reply["error_code"], "TASK_CANCELLED")
        self.assertTrue(reply["outcome_unknown"])
        self.assertFalse(self.jobs._active)

    def test_stopping_a_queued_page_releases_the_queue(self):
        gate = BrowserExecutionLock()
        job = BrowserJob("request")
        def run():
            with gate.tab("t", 1, job):
                self.fail("cancelled task ran")
        with ThreadPoolExecutor(1) as pool:
            with gate.tab("t", 1):
                future = pool.submit(run)
                job.cancel()
                with self.assertRaises(InterruptedError):
                    future.result(1)
            self.assertFalse(gate._queued_tabs)
            with gate.tab("t", 1):
                self.assertEqual(gate._active_tabs, {"t"})

    def test_cancelled_foreground_job_never_activates_an_environment(self):
        gate = BrowserExecutionLock()
        job = BrowserJob("foreground")
        def run():
            with gate.foreground(job):
                self.fail("cancelled foreground job ran")
        with ThreadPoolExecutor(1) as pool:
            with gate.background():
                future = pool.submit(run)
                job.cancel()
                with self.assertRaises(InterruptedError):
                    future.result(1)
                self.assertEqual(gate._exclusive_waiters, 0)
                self.assertEqual(gate._background_requests, 1)
        self.assertTrue(gate.acquire(blocking=False))
        gate.release()

    def test_cancelled_background_job_does_not_wait_for_a_long_foreground_task(self):
        gate = BrowserExecutionLock()
        job = BrowserJob("background")
        started = threading.Event()
        def run():
            started.set()
            with gate.background(job):
                self.fail("cancelled background job ran")
        with ThreadPoolExecutor(1) as pool:
            with gate:
                future = pool.submit(run)
                self.assertTrue(started.wait(1))
                job.cancel()
                with self.assertRaises(InterruptedError):
                    future.result(1)
            self.assertEqual(gate._background_requests, 0)

    def test_cancel_between_environments_keeps_receipt_without_reporting_success(self):
        receipt = {"first": {"ok": True}}
        def run(task, *, session_id, job):
            self.jobs.dispatch(session_id, self.ticket, None, cancel=True)
            return {"ok": True, "per_env": receipt}
        reply = self.jobs.dispatch("chat", self.ticket, run)
        self.assertFalse(reply["ok"])
        self.assertEqual(reply["error_code"], "TASK_CANCELLED")
        self.assertTrue(reply["outcome_unknown"])
        self.assertEqual(reply["per_env"], receipt)

    def test_failed_dispatch_is_remembered_without_caching_results(self):
        execute = Mock(side_effect=RuntimeError("unknown outcome"))
        with self.assertRaises(RuntimeError):
            self.jobs.dispatch("s", self.ticket, execute)
        self.assertEqual(self.jobs.dispatch("s", self.ticket, execute)["error_code"], "TASK_ALREADY_RECEIVED")
        execute.assert_called_once()
        self.assertFalse(self.jobs._active)

    def test_registry_is_bounded_and_expires(self):
        run = Mock(return_value={"ok": True})
        for i in range(6):
            self.jobs.dispatch("s", {**self.ticket, "call_id":str(i)*64}, run)
            self.jobs.dispatch("z", {**self.ticket, "attempt_id":str(i)*32}, run, cancel=True)
        self.assertEqual((len(self.jobs._done), len(self.jobs._cancelled)), (2, 2))
        self.now += 61
        self.assertTrue(self.jobs.dispatch("s", {**self.ticket, "call_id":"5"*64}, run)["ok"])
        self.assertEqual((len(self.jobs._done), len(self.jobs._cancelled)), (1, 0))

    def test_invalid_ids_never_dispatch(self):
        run = Mock()
        for patch_data in ({"call_id":None}, {"call_id":1}, {"attempt_id":"invalid"}, {"attempt_id":""}):
            result = self.jobs.dispatch("s", {**self.ticket, **patch_data}, run)
            self.assertFalse(result["action_sent"])
        run.assert_not_called()

    def test_foreground_stop_detaches_at_task_end(self):
        b = BrowserBackend()
        conn = Mock()
        job = BrowserJob("test")
        with b.foreground_task(job.stop):
            b._attach_task(conn)
            self.assertIs(conn.stop, job.stop)
            job.cancel()
            with self.assertRaises(InterruptedError):
                b._attach_task(Mock())
        self.assertIsNone(conn.stop)
        self.assertIsNone(b._step_local.verified_fields)


class AuditTests(unittest.TestCase):
    def test_reader_lock_only_retries_open_and_writes_each_record_once(self):
        handle = MagicMock()
        with patch("lan_bridge.AUDIT_FILE") as path, patch("lan_bridge.time.sleep"):
            path.open.side_effect = [PermissionError(), PermissionError(), handle]
            audit([{"step": "type", "args": {"text": "private-test"}},
                   {"step": "wait_for", "args": {"value": "private-test"}}])
            self.assertEqual(path.open.call_count, 3)
        write = handle.__enter__.return_value.writelines
        write.assert_called_once()
        lines = write.call_args.args[0]
        self.assertEqual(len(lines), 2)
        self.assertNotIn("private-test", str(lines))
        self.assertIn("text_length", lines[0])
        self.assertIn("value_length", lines[1])

    def test_permanent_denial_stops_and_partial_write_is_never_replayed(self):
        with patch("lan_bridge.AUDIT_FILE") as path, patch("lan_bridge.time.sleep"):
            path.open.side_effect = PermissionError()
            with self.assertRaises(PermissionError):
                audit({"step": "act"})
            self.assertEqual(path.open.call_count, 5)
        with patch("lan_bridge.AUDIT_FILE") as path:
            write = path.open.return_value.__enter__.return_value.writelines
            write.side_effect = PermissionError()
            with self.assertRaises(PermissionError):
                audit({"step": "act"})
            write.assert_called_once()
            path.open.assert_called_once()


class InputTests(unittest.TestCase):
    def setUp(self):
        self.cdp = cdp = BrowserCdp.__new__(BrowserCdp)
        cdp.stop = threading.Event()
        cdp.background = True
        cdp.before_input = Mock(return_value={"selected":False})

    def move(self):
        self.cdp.send("Input.dispatchMouseEvent", {"type":"mouseMoved","x":1,"y":2})

    def test_only_background_moves_request_unbuffered_input_once(self):
        with patch.object(Cdp, "send", return_value={"result":{}}) as send:
            self.move()
            self.move()
            self.assertEqual([c.args[0] for c in send.call_args_list],
                             ["DOM.enable","Overlay.enable","Input.dispatchMouseEvent","Input.dispatchMouseEvent"])
            self.assertEqual(self.cdp.before_input.call_count, 3)

    def test_foreground_input_does_not_change_rendering(self):
        self.cdp.before_input.return_value = {"selected":True}
        with patch.object(Cdp,"send",return_value={"result":{}}) as send:
            self.move()
            self.assertEqual([c.args[0] for c in send.call_args_list], ["Input.dispatchMouseEvent"])

    def test_lost_grant_or_cancel_during_setup_prevents_input(self):
        for outcome in (PermissionError, InterruptedError):
            self.setUp()
            self.cdp.before_input.side_effect = [{"selected":False}, outcome]
            with patch.object(Cdp,"send",return_value={"result":{}}) as send:
                with self.assertRaises(outcome):
                    self.move()
                self.assertEqual(send.call_count, 2)

    def test_unavailable_domain_is_compatible_but_transport_failure_is_not_replayed(self):
        with patch.object(Cdp, "send", side_effect=[{"error":{"message":"method not found"}},{"result":{}}]) as send:
            self.move()
            self.assertEqual(send.call_count, 2)
        self.setUp()
        with patch.object(Cdp, "send", return_value={}) as send:
            with self.assertRaises(RuntimeError):
                self.move()
            send.assert_called_once()

    def test_page_cache_excludes_active_tabs_and_releases_stale_slots(self):
        bridge = Bridge.__new__(Bridge)
        bridge.backend = BrowserBackend()
        bridge.snapshots = {}
        active = ("session", "env", "live")
        bridge.snapshots[active] = {}
        bridge._track_page_cache(active, False)
        bridge._track_page_cache(active, True)
        for i in range(140):
            key = "s", "e", i
            bridge.snapshots[key] = {}
            bridge.backend.observations[key] = object()
            bridge._track_page_cache(key, False)
        self.assertEqual(len(bridge.backend.observations), 128)
        self.assertEqual(len(bridge.snapshots), 129)
        with patch("lan_bridge.time.monotonic", return_value=time.monotonic()+1900):
            bridge._track_page_cache(("s","e",0), True)
        self.assertEqual(bridge.snapshots, {active:{}})
        self.assertFalse(bridge.backend.observations)

    def test_foreground_switch_drops_previous_observations_and_socket(self):
        bridge = Bridge.__new__(Bridge)
        bridge.backend = BrowserBackend()
        bridge.snapshots = {}
        bridge._enter_foreground("a", "env")
        old = Mock()
        bridge.backend._sessions["env"] = ("id", old)
        bridge.snapshots["env"] = {}
        bridge.backend.observations["env"] = object()
        bridge._enter_foreground("a", "env")
        old.close.assert_not_called()
        self.assertIn("env", bridge.backend.observations)
        bridge._enter_foreground("b", "env")
        old.close.assert_called_once()
        self.assertFalse(bridge.backend.observations)
        self.assertFalse(bridge.snapshots)

    def test_two_selected_windows_in_strict_mode_do_not_guess(self):
        b = BrowserBackend()
        b.strict_resolution = True
        tabs = catalog()
        tabs["active"] = "a"
        tabs["envs"][1]["tabs"][1]["selected"] = True
        b.live_state = Mock(return_value=tabs)
        b.targets = Mock(return_value=[{"id":"a1"},{"id":"a2"}])
        with self.assertRaises(BrowserControlUnavailable):
            b.target_for_env("a")

    def test_read_groups_never_absorb_another_step(self):
        simple = {"read":{"selector":"article h2"}}
        special = [{"read":{"selector":"b","limit":3000}}, {"read":{"id":"control"}},
                   {"read":{"selector":"input","options":True}}, {"read":{"target":"X"}},
                   {"read":{"selector":"article","context_id":"anchor"}},
                   {"observe":{}}, {"wait_for":{"text":"OK"}}, {"act":{"target":"按钮"}}]
        steps = [simple]*129 + special + [simple]*2
        groups = list(page_steps(steps))
        self.assertEqual(len(groups[0][1]), 128)
        self.assertEqual(groups[1], ("read", simple["read"]))
        self.assertEqual(groups[2:-1], [next(iter(s.items())) for s in special])
        self.assertEqual(len(groups[-1][1]), 2)

    def test_scoped_read_rejects_an_unknown_context_before_reading_the_outer_page(self):
        b = BrowserBackend()
        b._cdp = Mock(side_effect=AssertionError("unexpected browser access"))
        for context_id in ("", False, [], 1):
            with self.assertRaises(ValueError):
                b.read("a", ".card", context_id=context_id)
        with self.assertRaises(ValueError):
            b.read("a", ".card", element_id="other", context_id="anchor")
        for kw in ({}, {"fields": {"值":"b"}}, {"rows":True}):
            result = b.read("a", ".card", context_id="unknown", **kw)
            self.assertEqual(result["error_code"], "STALE_OBSERVATION")
        b._cdp.assert_not_called()

    def test_original_value_is_used_only_for_regular_edits(self):
        plain = {"tag":"input", "name":"name", "value":"start"}
        sensitive = {**plain, "_sensitive":True}
        self.assertEqual(BrowserBackend._identity(plain, editing=True)["original_value"], "start")
        self.assertNotIn("original_value", BrowserBackend._identity(sensitive, editing=True))
        self.assertNotIn("original_value", BrowserBackend._identity(plain))

    def test_fields_validation_precedes_renderer_access(self):
        b = BrowserBackend()
        b._cdp = Mock(side_effect=AssertionError("unexpected browser access"))
        for fields in ([], {}, {"":"p"}, {"name":" "}, {"bad":12}, {str(i):"a" for i in range(17)}):
            with self.assertRaises(ValueError):
                b.read("a", ".card", fields=fields)
        for kw in ({"element_id":"x"}, {"links":True}, {"rows":True}, {"options":True}):
            with self.assertRaises(ValueError):
                b.read("a", ".card",fields={"x":"span"}, **kw)
        b._cdp.assert_not_called()


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.current = {"document_token":"d", "url":"page", "matched":True,
                        "point":[5,10], "box":[1,2,8,16], "checked":False, "ready":"complete"}
        self.signature = ("d","page",[1,2,8,16],[5,10],False)

    def probe(self, previous, sample=None, **condition):
        now = [2.]
        cdp = Mock()
        cdp.evaluate.side_effect = [sample or self.current] + [self.current]*10
        with patch("page_readiness.time.monotonic",side_effect=lambda:now[0]), \
             patch("page_readiness.time.sleep",side_effect=lambda d:now.__setitem__(0,now[0]+d)):
            res = wait_for(cdp, {"identity":{"name":"OK"},"selector":"#x",**condition},
                           previous=previous, scroll_target=Mock())
        self.assertTrue(res["ok"])
        return res["waited_ms"], cdp.evaluate.call_count

    def test_only_matching_recent_internal_observation_earns_time(self):
        self.assertEqual(self.probe((1.8,self.signature)), (0,1))
        self.assertGreaterEqual(self.probe((.5,self.signature))[1], 2)
        self.assertGreaterEqual(self.probe((1.8,self.signature),stable_ms=120)[0],120)
        for i, value in enumerate(("other","changed",[1,2,3,4],[2,8], True)):
            sig = list(deepcopy(self.signature))
            sig[i] = value
            self.assertGreaterEqual(self.probe((1.8,tuple(sig)))[0],100)

    def test_moving_and_disabled_targets_require_full_settling(self):
        for update in ({"moving":True}, {"matched":False, "reason":"target_disabled"}):
            self.assertGreaterEqual(self.probe((1.8,self.signature), {**self.current, **update})[0],150)


if __name__ == "__main__":
    unittest.main()
