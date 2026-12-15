"""Demo web ↔ judgment server compatibility on loopback, without models or a phone."""
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import sys
import tempfile
from threading import Thread
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from serve_demo import CHUNK, HOST, create_server


@contextmanager
def running(server):
    with server:
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


class Upstream(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/media/clip/analysis.mp4' and self.headers.get('Range') == 'bytes=1-2':
            self.send_response(206)
            self.send_header('Content-Type', 'video/mp4')
            self.send_header('Content-Range', 'bytes 1-2/4')
            self.send_header('Content-Length', '2')
            self.end_headers()
            self.wfile.write(b'bc')
            return
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps({'path': self.path}).encode())

    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        self.server.received = self.path, self.headers, body
        self.send_response(409 if self.path == '/api/phone/capture' else 202)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(b'{"received":true}')


class DemoServerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ui = Path(folder.name)
        (self.ui / 'demo.html').write_bytes(b'preview')
        (self.ui / 'demo').mkdir()
        (self.ui / 'demo' / 'demo.js').write_bytes(b'let pitch;')
        (self.ui / 'demo' / 'video.mp4').write_bytes(b'abcdef')

    def call(self, port, path, body=None, headers=None, method=None):
        conn = HTTPConnection(HOST, port, timeout=3)
        try:
            conn.request(method or ('GET' if body is None else 'POST'), path, body, headers or {})
            with conn.getresponse() as res:
                return res.status, res.headers, res.read()
        finally:
            conn.close()

    def test_demo_without_upstream(self):
        # Reserve an unlistened port for a deterministic offline upstream.
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            with running(create_server(0, sock.getsockname()[1], self.ui)) as port:
                self.assertEqual(self.call(port, '/')[2], b'preview')
                self.assertEqual(self.call(port, '/demo/demo.js?v=1')[1]['Content-Type'], 'text/javascript')
                self.assertEqual(self.call(port, '/demo/%2e%2e/demo.html')[0], 404)
                self.assertEqual(self.call(port, '/demo/..%5cdemo.html')[0], 404)
                self.assertFalse(json.loads(self.call(port, '/api/demo/status')[2])['online'])
                self.assertEqual(self.call(port, '/api/history')[0], 503)

    def test_umpire_audio(self):
        sounds = self.ui / 'demo' / 'umpire'
        sounds.mkdir()
        with running(create_server(0, ui=self.ui)) as port:
            for name in ('strike.wav', 'ball.wav', 'unknown.wav'):
                (sounds / name).write_bytes(b'RIFF' + name.encode())
                status, headers, data = self.call(port, '/demo/umpire/' + name, headers={'Range': 'bytes=0-3'})
                self.assertEqual((status, headers['Content-Type'], data), (206, 'audio/wav', b'RIFF'))

    def test_video_ranges(self):
        with running(ThreadingHTTPServer((HOST, 0), Upstream)) as up, running(create_server(0, up, self.ui)) as port:
            for url in ('/media/clip/analysis.mp4', '/demo/video.mp4'):
                status, headers, body = self.call(port, url, headers={'Range': 'bytes=1-2'})
                self.assertEqual((status, body), (206, b'bc'))
                self.assertTrue(headers['Content-Range'].startswith('bytes 1-2/'))
                self.assertEqual(headers['Content-Type'], 'video/mp4')
            self.assertEqual(self.call(port, '/demo/video.mp4', headers={'Range': 'bytes=-2'})[2], b'ef')
            self.assertEqual(self.call(port, '/demo/video.mp4', headers={'Range': 'bytes=10-'})[0], 416)
            self.assertEqual(self.call(port, '/demo/video.mp4', method='HEAD')[2], b'')
            path = '/api/frame?id=a&frame=101'
            self.assertEqual(json.loads(self.call(port, path)[2])['path'], path)

    def test_phone_and_upload(self):
        upstream = ThreadingHTTPServer((HOST, 0), Upstream)
        with running(upstream) as up, running(create_server(0, up, self.ui)) as port:
            status = json.loads(self.call(port, '/api/demo/status')[2])
            self.assertEqual(status, {'online': True, 'upstream_port': up})
            for path, body, mime, status in [
                    ('/api/phone/capture', b'', 'application/json', 409),
                    ('/api/pitch-start', b'{}', 'application/json', 202),
                    ('/api/upload', b'x' * (2 * CHUNK + 20), 'application/octet-stream', 202)]:
                headers = {'Origin': f'http://localhost:{port}', 'Host': f'localhost:{port}',
                           'Content-Type': mime, 'Cookie': 'local-only=1'}
                result = self.call(port, path, body, headers)
                self.assertEqual(result[0], status)
                self.assertTrue(json.loads(result[2])['received'])
                endpoint, forwarded, data = upstream.received
                self.assertEqual((endpoint, data), (path, body))
                self.assertEqual(forwarded['Host'], f'{HOST}:{up}')
                self.assertEqual(forwarded['Origin'], f'http://{HOST}:{up}')
                self.assertEqual(forwarded['Content-Type'], mime)
                self.assertEqual(forwarded['Content-Length'], str(len(body)))
                self.assertNotIn('Cookie', forwarded)

    def test_external_or_oversized_requests_do_not_reach_upstream(self):
        upstream = ThreadingHTTPServer((HOST, 0), Upstream)
        with running(upstream) as up, running(create_server(0, up, self.ui)) as port:
            for headers in ({'Host': 'untrusted.example'}, {'Origin': 'null'},
                            {'Origin': 'https://untrusted.example'}, {'Sec-Fetch-Site': 'cross-site'}):
                self.assertEqual(self.call(port, '/api/phone/capture', b'', headers)[0], 403)
            self.assertEqual(self.call(port, '/api/upload', b'', {'Content-Length': str(1024**3+1)})[0], 413)
            self.assertEqual(self.call(port, '/api/upload', b'', {'Transfer-Encoding': 'chunked'})[0], 400)
            self.assertFalse(hasattr(upstream, 'received'))


if __name__ == '__main__':
    unittest.main()
