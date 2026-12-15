"""Exercise startup and shutdown with temporary servers only."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import sys
import tempfile
from threading import Event, Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import desktop


class FakeStatus(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(self.server.status).encode())

    def log_message(self, *args):
        pass


class DesktopTests(unittest.TestCase):
    def fake_resources(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        args = SimpleNamespace(port=0, output=folder / 'judgments', ffmpeg='ffmpeg',
                               pose_model='pose.xml', ball_model='ball.xml')
        self.enterContext(patch('desktop.resources', return_value=args))
        engine = self.enterContext(patch('strikezone.judgment.openvino_backend.DesktopInference'))
        engine.return_value.status.return_value = {'runtime': 'OpenVINO', 'device': 'CPU'}
        return args, engine

    def get(self, server, path):
        conn = HTTPConnection(*server.server_address, timeout=3)
        try:
            conn.request('GET', path)
            with conn.getresponse() as response:
                self.assertEqual(response.status, 200)
                return response.read()
        finally:
            conn.close()

    def test_wifi_selection(self):
        ips = ['10.0.0.7', '10.0.0.8']
        self.assertEqual(desktop.select_host(ips[:1]), (ips[0], None))
        self.assertEqual(desktop.select_host(ips, ips[1]), (ips[1], None))
        for addresses, preferred in (([], None), (ips, None), (ips, '0.0.0.0')):
            host, error = desktop.select_host(addresses, preferred)
            self.assertIsNone(host)
            self.assertTrue(error)

    def test_only_recognize_existing_phone_backend(self):
        with ThreadingHTTPServer((desktop.LOCAL, 0), FakeStatus) as other:
            t = Thread(target=other.serve_forever, args=(.01,), daemon=True)
            t.start()
            try:
                other.status = {'enabled': True}
                self.assertFalse(desktop.compatible_server(other.server_port))
                other.status = dict(enabled=True, host='10.0.0.7', port=9999,
                                    connected=True, busy=False, connection_id='mock', peer='10.0.0.8')
                self.assertTrue(desktop.compatible_server(other.server_port))
                other.status['enabled'] = False
                self.assertFalse(desktop.compatible_server(other.server_port))
            finally:
                other.shutdown()
                t.join()

    @patch('desktop.compatible_server', return_value=True)
    def test_reuse_only_shares_phone_and_keeps_local_inference(self, _):
        args, engine = self.fake_resources()
        plate = dict(width=1080, height=1920, plate_points=[[407, 1510], [481, 1510]], plate_corners=None)
        (args.output.parent / 'plate.json').write_text(json.dumps(plate), encoding='utf-8')
        with patch('legacy_phone.LegacyPhone') as legacy, patch('serve_judgment.PhoneReceiver') as new:
            legacy.return_value.status.return_value = {'legacy': True, 'connected': True}
            with desktop.running_server(args.output, cpu_only=True) as (server, receiver):
                self.assertIs(receiver, legacy.return_value)
                receiver.start.assert_called_once_with()
                new.assert_not_called()
                engine.assert_called_once_with(args.pose_model, args.ball_model, cpu_only=True)
                engine.return_value.validate_models.assert_called_once_with()
                self.assertIn(b'desktopLink', self.get(server, '/?desktop=1'))
                self.assertEqual(json.loads(self.get(server, '/api/phone/status')), receiver.status.return_value)
                self.assertEqual(json.loads(self.get(server, '/api/inference/status')),
                                 engine.return_value.status.return_value)
            receiver.close.assert_called_once_with()
            engine.return_value.warmup.assert_called_once_with(1080, 1920, plate['plate_points'])

    def test_warmup_geometry_respects_corners_and_does_not_save_defaults(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = folder / 'plate.json'
        default = desktop.warmup_geometry(path)
        self.assertEqual(default[:2], (1920, 1080))
        self.assertFalse(path.exists())
        path.write_bytes(b'{')
        self.assertEqual(desktop.warmup_geometry(path), default)
        self.assertEqual(path.read_bytes(), b'{')
        corners = [[120, 140], [200, 140], [200, 100], [160, 60], [120, 100]]
        saved = dict(width=320, height=180, plate_points=None, plate_corners=corners)
        path.write_text(json.dumps(saved), encoding='utf-8')
        self.assertEqual(desktop.warmup_geometry(path), (320, 180, corners[:2]))
        self.assertEqual(json.loads(path.read_text(encoding='utf-8')), saved)

    @patch('desktop.compatible_server', side_effect=AssertionError('practice must stay isolated'))
    def test_warmup_does_not_block_practice_ui_or_mark_analysis_busy(self, _):
        args, engine = self.fake_resources()
        started, release, finished = Event(), Event(), Event()

        def wait_for_ui(*_):
            started.set()
            release.wait(5)
            finished.set()

        engine.return_value.warmup.side_effect = wait_for_ui
        first = dict(width=1080, height=1920, plate_points=[[471, 1488], [511, 1488]])
        with patch('practice.Practice') as practice:
            practice.return_value.sources = [first, dict(width=1920, height=1080)]
            with desktop.running_server(args.output, practice='fixture.json') as (server, phone):
                try:
                    self.assertIsNone(phone)
                    self.assertTrue(started.wait(3))
                    self.assertFalse(server.is_busy())
                    self.assertEqual(json.loads(self.get(server, '/api/inference/status')),
                                     engine.return_value.status.return_value)
                    self.assertFalse(finished.is_set())
                finally:
                    release.set()
        engine.return_value.warmup.assert_called_once_with(1080, 1920, first['plate_points'])

    @patch('desktop.traceback.print_exc')
    def test_warmup_failure_leaves_ordinary_requests_available(self, report):
        args, engine = self.fake_resources()
        failed = Event()
        engine.return_value.warmup.side_effect = RuntimeError('warmup failed')
        report.side_effect = failed.set
        with desktop.running_server(args.output, check=True) as (server, _):
            self.assertTrue(failed.wait(3))
            self.assertEqual(json.loads(self.get(server, '/api/inference/status')),
                             engine.return_value.status.return_value)
            engine.return_value.warmup.assert_called_once_with(320, 180, [[140, 145], [180, 145]])

    @patch('desktop.compatible_server', side_effect=AssertionError('no access to live server'))
    def test_isolation_and_close(self, _):
        args, engine = self.fake_resources()
        with desktop.running_server(args.output, check=True) as (server, phone):
            engine.assert_called_once_with(args.pose_model, args.ball_model, cpu_only=False)
            self.assertEqual(phone.host, desktop.LOCAL)
            self.assertNotEqual(phone.port, 9999)
            self.assertFalse(server.is_busy())
        for port in [phone.port, server.server_port]:
            with socket.socket() as sock:
                sock.bind((desktop.LOCAL, port))

    def test_invalid_models_prevent_receiver_startup(self):
        args, engine = self.fake_resources()
        engine.return_value.validate_models.side_effect = ValueError('bad model')
        with patch('serve_judgment.PhoneReceiver') as phone:
            with self.assertRaisesRegex(ValueError, 'bad model'):
                desktop.local_server(args.output, check=True)
            phone.assert_not_called()


if __name__ == '__main__':
    unittest.main()
