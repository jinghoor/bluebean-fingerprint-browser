"""DSH startup, listener and session publication with disposable fixtures."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from contextlib import ExitStack, redirect_stdout
import io
import json
import os
from pathlib import Path
import socket
import sys
from types import SimpleNamespace
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import _dsh_web as web
import _ensure_relays as relays
import _startup_services as startup
import lan_bridge as bridge

try:
    import zstandard
except ImportError:
    zstandard = None


class EnvironmentSnapshotTests(unittest.TestCase):
    def test_contention_retries_only_read_and_reuses_one_snapshot(self):
        proxy = 'socks5://127.0.0.1:1080'
        state = json.dumps({'envs': [{'env_id': 'one', 'proxy': proxy}]})
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            profile = Path(folder)
            settings = stack.enter_context(patch('environment_proxy.ProxySettings')).return_value
            settings.read.return_value = {'one': {'proxy': proxy}}
            probe = stack.enter_context(patch.object(relays, 'listening'))
            sleep = stack.enter_context(patch.object(relays.time, 'sleep'))
            read = stack.enter_context(patch.object(Path, 'read_text',
                side_effect=[PermissionError(), PermissionError(), state]))
            self.assertTrue(relays.ensure_relays(False, profile)['ok'])
            self.assertEqual(read.call_count, 3)
            self.assertEqual(sleep.call_count, 2)
            settings.restore.assert_called_once_with([proxy])
            probe.assert_not_called()

    def test_persistent_permission_error_is_reported(self):
        with patch.object(Path, 'read_text', side_effect=PermissionError()), \
                patch.object(relays.time, 'sleep') as sleep:
            with self.assertRaises(PermissionError):
                relays.dead_envs(Path('fixture'))
            self.assertEqual(sleep.call_count, 4)
            self.assertLess(sum(call.args[0] for call in sleep.call_args_list), .3)

    def test_missing_profile_is_empty_and_invalid_json_is_not_retried(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(relays.time, 'sleep') as sleep:
            profile = Path(folder)
            self.assertTrue(relays.ensure_relays(False, profile)['ok'])
            (profile / 'Default').mkdir()
            (profile / 'Default' / 'envs.json').write_text('{', encoding='utf-8')
            with self.assertRaises(json.JSONDecodeError):
                relays.ensure_relays(False, profile)
            sleep.assert_not_called()


class ListenerTests(unittest.TestCase):
    def test_inner_timeout_is_reported_as_failure(self):
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            profile = Path(folder) / "Profile"
            profile.mkdir()
            stack.enter_context(patch.object(startup, "DATA_ROOT", Path(folder)))
            stack.enter_context(patch.dict(os.environ))
            stack.enter_context(patch.object(sys, "argv", ["startup", "--profile", str(profile)]))
            stack.enter_context(patch("bluebean_paths.PROFILE_DIR"))
            stack.enter_context(patch("bluebean_paths.PROFILE_ROOT"))
            stack.enter_context(patch("_ensure_relays.ensure_relays"))
            stack.enter_context(patch("_ensure_bridge.ensure_bridge", side_effect=TimeoutError()))
            stack.enter_context(redirect_stdout(io.StringIO()))
            self.assertEqual(startup.main(), 1)
            status = json.loads((Path(folder) / ".startup-services.json").read_text())
            self.assertEqual(status["status"], "failed")

    @patch.object(web, "process_identity")
    def test_live_identity_requires_birth_time_and_executable(self, identity):
        state = dict(pid=42, app_root=str(web.APP_ROOT.resolve()), home=str(web.HOME))
        for pid in (None, True, -1, 2**32, "42", []):
            self.assertFalse(web.owns_state({**state, "pid": pid, "process_started": 123}))
        self.assertFalse(web.owns_state(state))
        identity.assert_not_called()
        state["process_started"] = 123
        identity.return_value = {"alive": True, "image": str(web.DSH_EXE), "started": 124}
        self.assertFalse(web.owns_state(state))
        identity.return_value["started"] = 123
        self.assertTrue(web.owns_state(state))

    def test_reuse_is_scoped_and_never_takes_another_listener(self):
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            port = busy.getsockname()[1]
            state = dict(app_root=str(web.APP_ROOT.resolve()), home=str(web.HOME),
                         port=port, url=f"http://127.0.0.1:{port}/?token=test-only")
            self.assertEqual(web.reusable_port(state), 0)
        self.assertEqual(web.reusable_port(state), port)
        self.assertEqual(web.reusable_port({**state, "home": "other"}), 0)
        self.assertEqual(web.reusable_port({**state, "app_root": "other"}), 0)
        self.assertEqual(web.reusable_port({**state, "url": "http://example.com/"}), 0)
        self.assertEqual(web.reusable_port({**state, "port": "bogus"}), 0)

    def test_incomplete_launch_line_ignored(self):
        line = "dsh web: http://127.0.0.1:40001/?token=partial"
        self.assertIsNone(web.URL_PATTERN.search(line))
        self.assertTrue(web.URL_PATTERN.search(line + "-completed\r\n"))

    def test_busy_shutdown_never_replaces_or_forgets_live_service(self):
        with patch.object(web, "load_state", return_value={"pid": 11}), \
             patch.object(web, "owns_state", return_value=True), \
             patch.object(web, "STATE") as state, \
             patch.object(web.time, "monotonic", side_effect=[0, 4]), \
             patch.object(web.subprocess, "run"):
            self.assertFalse(web.stop()["ok"])
            state.unlink.assert_not_called()

    def test_read_only_no_sign_in_no_redirect(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            status = 401

            def do_HEAD(self):
                requests.append((self.command, self.path, self.headers.get("Cookie"),
                                 self.headers.get("Authorization")))
                self.send_response(self.status)
                if self.status == 303:
                    self.send_header("Location", "/should-not-follow")
                self.end_headers()

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/?token=test-only"
        for status in (401, 303, 503, 200):
            Handler.status = status
            ok, detail = web.listener_status(url)
            self.assertEqual(ok, status == 401)
            self.assertNotIn("test-only", detail)
        self.assertEqual(requests, [("HEAD", "/", None, None)] * 4)

    @patch("http.client.HTTPConnection")
    def test_invalid_state_never_opens_a_socket(self, connection):
        for value in ("", "https://127.0.0.1:1/", "http://127.0.0.1:65536/",
                      "http://127.0.0.1:1/redirect", "http://example.com:9/",
                      "http://u@127.0.0.1:9/", "http://["):
            self.assertFalse(web.listener_status(value)[0])
        connection.assert_not_called()

    @patch("env_cli.send")
    def test_attach_waits_for_browser_window_only(self, send):
        with tempfile.TemporaryDirectory() as folder, patch.object(startup.time, "sleep"):
            base = Path(folder)
            (base / "Default").mkdir()
            send.side_effect = [{"ok": False, "error": "no window"},
                                {"ok": True, "visible": False}]
            url = "http://127.0.0.1:1234/?token=fixture"
            self.assertFalse(startup.attach_workbench(base, url)["visible"])
            self.assertEqual(send.call_count, 2)
            for call in send.call_args_list:
                self.assertEqual(call.args[:2], (base / "Default",
                                 {"command": "overlay", "mode": "attach", "url": url}))
            self.assertLessEqual(send.call_args.args[2], send.call_args_list[0].args[2])
            send.reset_mock()
            send.side_effect = [{"ok": False, "error": "channel busy"}]
            self.assertFalse(startup.attach_workbench(base, url)["ok"])
            send.assert_called_once()


class EndWatch(BaseException):
    pass


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home / "sessions"
        self.root.mkdir()
        self.bridge = SimpleNamespace(sessions=SimpleNamespace(list_sessions=Mock(return_value=[])))
        bridge._session_metadata.cache_clear()
        self.addCleanup(bridge._session_metadata.cache_clear)

    def session(self, name):
        log = self.root / "workspace" / name / "session.v4.jsonl.zstd"
        log.parent.mkdir(parents=True, exist_ok=True)
        return log

    @unittest.skipUnless(zstandard, "requires packaged zstandard")
    def test_multiframe_title_split_marker_and_long_line(self):
        log = self.session("real")
        title = b'{"type":"session/title","data":{"title":"First"}}\n'
        # Both a very long tool output and a marker split over two reads.
        payload = b"x" * (65536 - 4) + b'"turn/end"' + b"y" * (4 * 1024 * 1024) + b'\n'
        z = zstandard.ZstdCompressor()
        log.write_bytes(z.compress(title + payload) + z.compress(b'{"type":"turn/end"}\n'))
        snapshot = bridge._session_snapshot(self.bridge, self.root)
        self.assertEqual(snapshot[0]["turns"], 2)
        self.assertEqual(snapshot[0]["title"], "First")
        self.assertFalse(snapshot[0]["live"])
        self.bridge.sessions.list_sessions.return_value = [
            {"session_id": "real", "title": "Live", "turns": 3}]
        entry = bridge._session_snapshot(self.bridge, self.root)[0]
        self.assertEqual((entry["title"], entry["turns"], entry["live"]), ("Live", 3, True))
        self.assertEqual(bridge._session_metadata.cache_info().hits, 1)
        log.write_bytes(z.compress(b'{"type":"turn/end"}\n'))
        self.bridge.sessions.list_sessions.return_value = []
        self.assertEqual(bridge._session_snapshot(self.bridge, self.root)[0]["turns"], 1)
        self.assertEqual(bridge._session_metadata.cache_info().misses, 2)

    @patch.object(bridge, "_session_metadata", return_value=("", 0))
    def test_only_latest_sixty_sessions_are_read(self, decode):
        for i in range(80):
            log = self.session(str(i))
            log.touch()
            os.utime(log, (1700000000 + i, 1700000000 + i))
        self.session("diagnostic-omit").touch()
        result = bridge._session_snapshot(self.bridge, self.root)
        self.assertEqual(len(result), 60)
        self.assertEqual([x["id"] for x in result], list(map(str, range(79, 19, -1))))
        self.assertEqual(decode.call_count, 60)

    def test_no_idle_rewrites_or_transient_empty_snapshots(self):
        target = self.home / "sessions.json"
        first = [{"id": "a", "title": "OK"}]
        second = [{"id": "a", "title": "New"}]
        with patch.object(bridge, "_session_snapshot", side_effect=[
                first, first, OSError(), first, second, second]), \
             patch.object(bridge, "atomic_json", wraps=bridge.atomic_json) as write, \
             patch.object(bridge.time, "sleep", side_effect=[None] * 5 + [EndWatch]), \
             self.assertRaises(EndWatch):
            bridge.watch_sessions(self.bridge, self.home, self.home)
        self.assertEqual(write.call_count, 2)
        self.assertEqual(json.loads(target.read_text(encoding="utf8")), {"sessions": second})


if __name__ == "__main__":
    unittest.main()
