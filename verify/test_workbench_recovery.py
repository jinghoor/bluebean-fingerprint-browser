"""Regression checks for isolated DSH failures without starting a live service."""
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

import _dsh_web as dsh
import lan_bridge


class EndLoop(BaseException):
    pass


class WorkbenchRecoveryTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(dsh, "DATA_ROOT", root))
        self.state = dict(pid=100, url="http://127.0.0.1:4321/", plugin_signature="plugins",
                          bridge_signature="bridge", runtime_environment_version=dsh.DSH_ENVIRONMENT_VERSION)
        stack.enter_context(patch.object(dsh, "load_state", return_value=self.state))
        stack.enter_context(patch.object(dsh, "plugin_signature", return_value="plugins"))
        stack.enter_context(patch.object(dsh, "bridge_signature", return_value="bridge"))
        self.owned = stack.enter_context(patch.object(dsh, "owns_state", return_value=True))
        self.probe = stack.enter_context(patch.object(dsh, "probe", side_effect=AssertionError("unexpected login")))
        self.listener = stack.enter_context(patch.object(dsh, "listener_status", return_value=(False, "TimeoutError")))
        self.start = stack.enter_context(patch.object(dsh, "start", return_value={"ok": True, "url": self.state["url"]}))
        self.stop = stack.enter_context(patch.object(dsh, "stop", return_value={"ok": True}))
        self.bind = stack.enter_context(patch.object(dsh, "bind_overlay", return_value={"ok": True}))
        self.send = stack.enter_context(patch("env_cli.send"))
        stack.enter_context(patch("env_cli.resolve_profile_dir", return_value=root))
        self.bridge = SimpleNamespace(udd=root, sessions=SimpleNamespace(turn_started=None),
                                      execution_busy=Mock(return_value=False))

    def run_loop(self, iterations):
        with patch.object(lan_bridge.time, "sleep", side_effect=[None] * iterations + [EndLoop]), \
             self.assertRaises(EndLoop):
            lan_bridge.workbench_watchdog(self.bridge)

    def test_live_unresponsive_dsh_is_preserved_without_bridge_activity(self):
        self.run_loop(8)
        self.stop.assert_not_called()
        self.start.assert_not_called()
        self.send.assert_not_called()
        self.listener.assert_not_called()
        self.probe.assert_not_called()

    def test_startup_timeout_then_reuse(self):
        self.assertTrue(dsh.ensure()["deferred"])
        self.listener.return_value = True, "listener HTTP 401"
        self.assertTrue(dsh.ensure()["reused"])
        self.stop.assert_not_called()
        self.start.assert_not_called()

    def test_startup_worker_owns_the_single_attachment(self):
        self.listener.return_value = True, "listener HTTP 401"
        self.assertTrue(dsh.ensure(attach=False)["reused"])
        self.bind.assert_not_called()
        self.probe.assert_not_called()
        self.owned.return_value = False
        self.assertTrue(dsh.ensure(attach=False)["ok"])
        self.start.assert_called_once()
        self.bind.assert_not_called()
        self.probe.assert_not_called()

    def test_slow_service_survives_startup_with_changed_bridge(self):
        self.state["bridge_signature"] = "outdated"
        self.assertTrue(dsh.ensure()["deferred"])
        self.stop.assert_not_called()
        self.start.assert_not_called()

    def test_healthy_incompatible_service_can_upgrade(self):
        self.state["plugin_signature"] = "outdated"
        self.listener.return_value = True, "listener HTTP 401"
        self.assertTrue(dsh.ensure()["ok"])
        self.stop.assert_called_once()
        self.start.assert_called_once()

    def test_dead_service_refreshes_once_without_opening_hidden_panel(self):
        self.owned.return_value = False
        self.run_loop(3)
        self.start.assert_called_once()
        self.stop.assert_not_called()
        self.bind.assert_not_called()
        self.send.assert_called_once_with(self.bridge.udd, {"command": "overlay", "mode": "refresh",
                                                          "url": self.state["url"]}, 3)

    def test_failed_shutdown_does_not_launch_a_second_service(self):
        self.state["plugin_signature"] = "outdated"
        self.listener.return_value = True, "listener HTTP 401"
        self.stop.return_value = {"ok": False}
        self.assertTrue(dsh.ensure()["deferred"])
        self.start.assert_not_called()

    def test_concurrent_recovery_wins_even_with_changed_signature(self):
        self.owned.side_effect = [False, False, False, True]
        self.state["bridge_signature"] = "changed"
        self.run_loop(3)
        self.stop.assert_not_called()
        self.start.assert_not_called()

    def test_busy_browser_blocks_recovery(self):
        self.owned.return_value = False
        self.bridge.execution_busy.return_value = True
        self.run_loop(4)
        self.start.assert_not_called()

    def test_live_probe_failure_does_not_count_as_process_death(self):
        self.owned.side_effect = [False, False, True, False, False]
        self.run_loop(5)
        self.start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
