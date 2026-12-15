"""실제 TCP 루프백으로 웹의 단일 스마트폰 연결 수명과 DUMP 요청을 확인한다."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import socket
import struct
import tempfile
import time
import unittest

from strikezone.transport.phone_receiver import PhoneReceiver


class PhoneReceiverTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "upload.mp4"
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(self.pool.shutdown)
        self.receiver = PhoneReceiver("127.0.0.1", port=0, timeout=2)
        self.receiver.start()
        self.addCleanup(self.receiver.close)
        self.address = (self.receiver.host, self.receiver.port)

    def wait_for_connection(self, connected=True):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            state = self.receiver.status()
            if state["connected"] == connected:
                return state
            time.sleep(0.01)
        self.fail(f"접속 상태 변경 지연: {self.receiver.status()}")

    def connect(self):
        phone = socket.create_connection(self.address, timeout=2)
        self.addCleanup(phone.close)
        self.wait_for_connection()
        return phone

    def begin_capture(self, phone):
        future = self.pool.submit(self.receiver.capture, self.path)
        with phone.makefile("rb") as reader:
            self.assertEqual(reader.readline(), b"DUMP 4.5\n")
        return future

    def test_start_binds_immediately_and_requires_phone(self):
        self.assertGreater(self.receiver.port, 0)
        self.assertEqual(self.receiver.status(), dict(
            enabled=True, connected=False, busy=False, host=self.address[0],
            port=self.address[1], peer=None, connection_id=None, error=None,
        ))
        duplicate = PhoneReceiver(*self.address)
        self.addCleanup(duplicate.close)
        with self.assertRaises(OSError):
            duplicate.start()
        with self.assertRaises(RuntimeError):
            self.receiver.capture(self.path)
        self.assertFalse(self.path.exists())

    def test_repeated_dumps_keep_connection_and_replace_complete_files_only(self):
        phone = self.connect()
        state = self.receiver.status()
        self.assertEqual(state["peer"], "127.0.0.1")
        self.assertTrue(state["connection_id"])
        self.path.write_bytes(b"previous")
        for size in (150000, 300):
            previous = self.path.read_bytes()
            future = self.begin_capture(phone)
            payload = b"x" * size
            header = struct.pack("!I", size)
            phone.sendall(header[:1])
            phone.sendall(header[1:] + payload[:-1])
            self.assertEqual(self.path.read_bytes(), previous)
            phone.sendall(payload[-1:])
            stats = future.result(timeout=3)
            self.assertEqual(stats["connection_id"], state["connection_id"])
            self.assertEqual(stats["payload_length"], size)
            self.assertEqual(stats["output_path"], str(self.path))
            self.assertEqual(self.path.read_bytes(), payload)
            self.assertFalse(self.receiver.status()["busy"])
            self.assertEqual(list(self.path.parent.glob("*.part")), [])

    def test_busy_rejects_concurrent_capture_and_another_phone(self):
        phone = self.connect()
        future = self.begin_capture(phone)
        self.assertTrue(self.receiver.status()["busy"])
        with self.assertRaises(RuntimeError):
            self.receiver.capture(self.path)
        with socket.create_connection(self.address, timeout=2) as other:
            try:
                self.assertEqual(other.recv(1), b"")
            except ConnectionResetError:
                pass
        phone.sendall(struct.pack("!I", 3) + b"abc")
        self.assertEqual(future.result(timeout=3)["payload_length"], 3)
        self.assertEqual(self.path.read_bytes(), b"abc")

    def test_idle_disconnect_and_reconnect_change_session(self):
        phone = self.connect()
        original = self.receiver.status()["connection_id"]
        phone.close()
        self.assertIsNone(self.wait_for_connection(False)["connection_id"])
        self.connect()
        latest = self.receiver.status()
        self.assertNotEqual(latest["connection_id"], original)
        self.assertIsNone(latest["error"])

    def test_failed_transfer_drops_socket_and_next_phone_can_capture(self):
        self.path.write_bytes(b"previous")
        phone = self.connect()
        future = self.begin_capture(phone)
        phone.sendall(struct.pack("!I", 400) + b"partial")
        phone.close()
        with self.assertRaises(ConnectionError):
            future.result(timeout=3)
        self.assertTrue(self.receiver.status()["error"])
        self.assertFalse(self.receiver.status()["connected"])
        self.assertEqual(self.path.read_bytes(), b"previous")
        self.assertEqual(list(self.path.parent.glob("*.part")), [])
        phone = self.connect()
        future = self.begin_capture(phone)
        phone.sendall(struct.pack("!I", 2) + b"ok")
        self.assertEqual(future.result(timeout=3)["payload_length"], 2)

    def test_oversized_payload_rejected_before_body(self):
        phone = self.connect()
        future = self.begin_capture(phone)
        phone.sendall(struct.pack("!I", 0xFFFFFFFF))
        with self.assertRaises(ValueError):
            future.result(timeout=3)
        self.assertFalse(self.receiver.status()["connected"])
        self.assertFalse(self.path.exists())

    def test_slow_transfer_has_total_deadline(self):
        self.receiver.timeout = 0.3
        phone = self.connect()
        future = self.begin_capture(phone)
        phone.sendall(struct.pack("!I", 1000))
        for _ in range(15):
            if future.done():
                break
            try:
                phone.sendall(b"x")
            except OSError:
                break
            time.sleep(0.05)
        self.assertTrue(future.done(), "지속적으로 소량을 보내도 전체 수신 시한을 지켜야 합니다.")
        with self.assertRaises(TimeoutError):
            future.result()
        self.assertFalse(self.receiver.status()["connected"])
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_close_interrupts_pending_capture(self):
        phone = self.connect()
        future = self.begin_capture(phone)
        phone.sendall(struct.pack("!I", 1000) + b"partial")
        self.receiver.close()
        with self.assertRaises(OSError):
            future.result(timeout=1)
        self.assertFalse(self.receiver.status()["busy"])
        self.assertFalse(self.receiver.status()["connected"])
        self.assertEqual(list(self.path.parent.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
