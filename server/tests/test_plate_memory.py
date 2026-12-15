"""Isolated persistence and status requests on the app and the legacy-server proxy."""
from contextlib import contextmanager
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
import tempfile
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import serve_demo
import serve_judgment


PLATE = '/api/plate-memory'
STATUS = '/api/inference/status'
EDGE = dict(width=320, height=180, plate_points=[[120.5, 140], [200, 140]], plate_corners=None)
CORNERS = dict(width=320, height=180, plate_points=None,
               plate_corners=[[120, 140], [200, 140], [200, 100], [160, 60], [120, 100]])


class PlateMemoryTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plate = self.folder / 'settings' / 'plate.json'
        self.status = Mock(return_value={'device': 'cpu', 'ready': True})
        # An accidental proxy call must not reach any existing service.
        self.proxy = self.enterContext(patch.object(serve_demo.DemoHandler, 'proxy',
                                                    side_effect=AssertionError('unexpected proxy')))

    @contextmanager
    def running(self, proxy=False):
        settings = dict(plate_memory=self.plate, inference_status=self.status)
        if proxy:
            server = serve_demo.create_server(0, **settings)
        else:
            args = SimpleNamespace(output=self.folder / 'results', port=0)
            server = serve_judgment.create_server(args, **settings)
        with server:
            self.port = server.server_port
            thread = Thread(target=server.serve_forever, args=(.01,), daemon=True)
            thread.start()
            try:
                yield
            finally:
                server.shutdown()
                thread.join()

    def call(self, path=PLATE, data=None, status=200, **headers):
        conn = HTTPConnection('127.0.0.1', self.port, timeout=4)
        try:
            headers.setdefault('Content-Type', 'application/json; charset=utf-8')
            if isinstance(data, dict):
                data = json.dumps(data).encode()
            conn.request('GET' if data is None else 'POST', path, data, headers)
            with conn.getresponse() as resp:
                value = json.loads(resp.read())
                self.assertEqual(resp.status, status, value)
                return value
        finally:
            conn.close()

    def test_persists_across_server_changes_and_clears(self):
        with self.running():
            self.assertIsNone(self.call())
            self.assertEqual(self.call(data=EDGE), {'ok': True})
        with self.running(proxy=True):
            self.assertEqual(self.call(), EDGE)
            self.assertEqual(self.call(data=CORNERS), {'ok': True})
            self.assertEqual(self.call(), CORNERS)
            self.assertEqual(self.call(data=b'null'), {'ok': True})
        with self.running():
            self.assertIsNone(self.call())
        self.proxy.assert_not_called()

    def test_status_is_fresh_and_cross_origin_is_denied(self):
        for proxy in (False, True):
            with self.running(proxy):
                self.status.return_value = {'device': 'cpu'}
                self.assertEqual(self.call(STATUS), self.status.return_value)
                self.status.return_value = {'device': 'cuda'}
                self.assertEqual(self.call(STATUS), self.status.return_value)
                self.call(STATUS, b'null', 405)
                for headers in [{'Origin': 'https://example.org'}, {'Host': 'example.org'},
                                {'Sec-Fetch-Site': 'cross-site'}]:
                    self.call(STATUS, status=403, **headers)
                    self.call(status=403, **headers)
                    self.call(data=EDGE, status=403, **headers)
        self.assertFalse(self.plate.exists())
        self.proxy.assert_not_called()

    def test_validation_preserves_previous_calibration(self):
        with self.running():
            self.call(data=EDGE)
            for invalid in [
                b'[]', b'{', b'', dict(EDGE, extra='unused'), dict(EDGE, width=True),
                dict(EDGE, height=0), dict(EDGE, height=180.5), dict(EDGE, plate_points=None),
                dict(EDGE, plate_corners=CORNERS['plate_corners']),
                dict(CORNERS, plate_corners=CORNERS['plate_corners'][:4]),
                dict(CORNERS, plate_corners=CORNERS['plate_corners'][::-1]),
                *(dict(EDGE, plate_points=pts) for pts in [
                    [[3, 1]], [[1, 2], [3, 2]], [[1, 2], [10, 180]], [[-1, 2], [10, 2]],
                    [[320, 2], [10, 2]], [[True, 2], [10, 2]], [[1, 2], [10, float('nan')]],
                    [[1, 2], [10, float('inf')]], [[1, 2], [10, '2']], [[1, 2, 3], [10, 2]],
                ]),
            ]:
                with self.subTest(invalid=invalid):
                    self.assertTrue(self.call(data=invalid, status=400)['error'])
            self.call(data=b' ' * 4097, status=413)
            self.call(data=b'null', status=415, **{'Content-Type': 'text/plain'})
            self.call(data=b'null', status=400, **{'Transfer-Encoding': 'chunked'})
            self.assertEqual(self.call(), EDGE)

    def test_failed_atomic_write_keeps_previous_file(self):
        with self.running(proxy=True):
            self.call(data=EDGE)
            with patch.object(Path, 'replace', side_effect=OSError('disk full')):
                self.call(data=CORNERS, status=500)
            self.assertEqual(self.call(), EDGE)
            self.assertEqual(list(self.plate.parent.iterdir()), [self.plate])


if __name__ == '__main__':
    unittest.main()
