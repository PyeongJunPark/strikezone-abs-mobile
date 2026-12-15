"""Exercise startup and shutdown with temporary servers only."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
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
    def test_reuse_avoids_creating_second_phone(self, _):
        with patch('desktop.local_server', side_effect=AssertionError('must not bind a phone')):
            with desktop.running_server(None) as (server, receiver):
                self.assertIsNone(receiver)
                self.assertEqual(server.upstream_port, 8785)
                conn = HTTPConnection(*server.server_address, timeout=3)
                try:
                    conn.request('GET', '/?desktop=1')
                    with conn.getresponse() as response:
                        self.assertIn(b'desktopLink', response.read())
                finally:
                    conn.close()

    @patch('desktop.compatible_server', side_effect=AssertionError('no access to live server'))
    def test_isolation_and_close(self, _):
        with tempfile.TemporaryDirectory() as folder:
            # No weights, FFmpeg, or real network needed for this lifecycle test.
            from argparse import Namespace
            args = Namespace(port=0, output=Path(folder))
            with patch('desktop.resources', return_value=args), desktop.running_server(
                    Path(folder), check=True) as (server, phone):
                self.assertEqual(phone.host, desktop.LOCAL)
                self.assertNotEqual(phone.port, 9999)
                self.assertFalse(server.is_busy())
            for port in [phone.port, server.server_port]:
                with socket.socket() as sock:
                    sock.bind((desktop.LOCAL, port))


if __name__ == '__main__':
    unittest.main()
