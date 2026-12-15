"""Exercise the desktop adapter against an isolated HTTP receiver without a phone."""
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from legacy_phone import LegacyPhone


STATUS = "/api/phone/status"
CAPTURE = "/api/phone/capture"
CLIP = "a" * 32
MEDIA = f"/media/{CLIP}/upload.mp4"


class ReceiverStub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, data, length=None):
        video = isinstance(data, bytes)
        content = data if video else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(content) if length is None else length))
        self.send_header("Content-Type", "video/mp4" if video else "application/json")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        s = self.server
        s.requests.append(("GET", self.path))
        if self.path == STATUS:
            return self.reply(200, s.state)
        if self.path == MEDIA:
            return self.reply(200, s.video, s.length)
        self.reply(404, {})

    def do_POST(self):
        s = self.server
        s.requests.append(("POST", self.path))
        if (self.path != CAPTURE or self.headers.get("Content-Length") != "0"
                or self.headers.get("Content-Type") != "application/json"
                or self.headers.get("Host") != f"127.0.0.1:{s.server_port}"):
            return self.reply(400, {})
        s.started.set()
        s.release.wait(3)
        if s.status_code is None:
            return  # Simulate a connection loss after the DUMP was sent.
        try:
            self.reply(s.status_code, s.clip)
        except ConnectionError:
            pass


class LegacyPhoneTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "new" / "upload.mp4"
        s = self.server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), ReceiverStub))
        s.state = dict(enabled=True, connected=True, busy=False, host="127.0.0.1", port=9999,
                       peer="127.0.0.1", connection_id="session-1", error=None)
        s.requests = []
        s.video = b"fake clip" * 20000
        s.length = len(s.video)
        s.clip = dict(id=CLIP, source="phone", connection_id="session-1", bytes=s.length)
        s.status_code = 200
        s.started, s.release = threading.Event(), threading.Event()
        s.release.set()
        thread = threading.Thread(target=s.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(s.shutdown)
        self.addCleanup(s.release.set)
        self.phone = LegacyPhone(port=s.server_port, timeout=2)
        self.phone.start()
        self.addCleanup(self.phone.close)

    def test_status_session_and_close_are_local(self):
        s = self.server
        state = self.phone.status()
        self.assertEqual(state["connection_id"], "session-1")
        self.assertEqual(state["epoch"], "session-1")
        self.assertEqual(state["port"], 9999)
        self.assertTrue(state["connected"])
        s.state["connection_id"] = "session-2"
        self.assertEqual(self.phone.status()["epoch"], "session-2")
        self.phone.close()
        self.assertFalse(self.phone.status()["enabled"])
        self.assertEqual(s.requests, [("GET", STATUS)] * 2)
        self.phone.start()
        self.assertTrue(self.phone.status()["connected"])

    def test_only_original_video_is_fetched(self):
        stats = self.phone.capture(self.path)
        self.assertEqual(self.server.requests, [("POST", CAPTURE), ("GET", MEDIA)])
        self.assertEqual(self.path.read_bytes(), self.server.video)
        self.assertEqual(stats["payload_length"], self.server.length)
        self.assertEqual(stats["connection_id"], "session-1")
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_unsafe_id_never_becomes_a_media_request(self):
        self.server.clip["id"] = "../" + CLIP
        with self.assertRaises(ValueError):
            self.phone.capture(self.path)
        self.assertEqual(self.server.requests, [("POST", CAPTURE)])
        self.assertFalse(self.path.exists())

    def test_duplicate_capture_rejected_during_request(self):
        s = self.server
        s.release.clear()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.phone.capture, self.path)
            try:
                self.assertTrue(s.started.wait(2))
                self.assertTrue(self.phone.status()["busy"])
                with self.assertRaises(RuntimeError):
                    self.phone.capture(self.path)
            finally:
                s.release.set()
            future.result(timeout=3)
        self.assertFalse(self.phone.status()["busy"])
        self.assertEqual(s.requests.count(("POST", CAPTURE)), 1)

    def test_no_retry_after_server_error_or_connection_loss(self):
        s = self.server
        s.clip = dict(error="수신 중")
        for code, error in [(409, RuntimeError), (504, TimeoutError), (307, ConnectionError),
                            (None, ConnectionError)]:
            with self.subTest(code=code):
                s.requests.clear()
                s.status_code = code
                with self.assertRaises(error):
                    self.phone.capture(self.path)
                self.assertEqual(s.requests, [("POST", CAPTURE)])

    def test_total_size_and_incomplete_body_preserve_previous_file(self):
        self.path.parent.mkdir()
        self.path.write_bytes(b"previous")
        s = self.server
        s.video = b"partial"
        for length, error in [(0, ValueError), (64 * 1024 * 1024 + 1, ValueError), (95, ConnectionError)]:
            with self.subTest(length=length):
                s.requests.clear()
                s.length = s.clip["bytes"] = length
                with self.assertRaises(error):
                    self.phone.capture(self.path)
                self.assertEqual(s.requests, [("POST", CAPTURE), ("GET", MEDIA)])
                self.assertEqual(self.path.read_bytes(), b"previous")
                self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_capture_timeout_never_repeats_post(self):
        self.server.release.clear()
        self.phone.timeout = 0.25
        with self.assertRaises(TimeoutError):
            self.phone.capture(self.path)
        self.server.release.set()
        self.assertEqual(self.server.requests, [("POST", CAPTURE)])
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
