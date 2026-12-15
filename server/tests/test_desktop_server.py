"""Single-origin desktop UI over ephemeral loopback with no real phone or models."""
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
import tempfile
from threading import Thread, Event
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER / 'scripts'))
import serve_judgment as web


class DesktopServerTests(unittest.TestCase):
    def start(self, ui=SERVER / 'ui', phone=None, error=None):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        args = SimpleNamespace(output=self.root, port=0, pose_model=None, ball_model=None,
                               ffmpeg=None, device='cpu')
        self.server = self.enterContext(web.create_server(args, phone, demo_ui=ui, phone_error=error))
        thread = Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def request(self, path, status=200, headers=None, data=None):
        port = self.server.server_port
        conn = HTTPConnection('127.0.0.1', port, timeout=4)
        try:
            conn.request('GET' if data is None else 'POST', path, data, headers or {})
            resp = conn.getresponse()
            body = resp.read()
            self.assertEqual(resp.status, status, body[:100])
            return resp.headers.get_content_type(), body
        finally:
            conn.close()

    def test_desktop_ui_and_existing_api(self):
        self.start(error='수신 포트 사용 중')
        for path in ('/', '/?desktop=1'):
            self.assertEqual(self.request(path), ('text/html', (SERVER / 'ui/demo.html').read_bytes()))
        for path, mime in (('app.js?x=1', 'text/javascript'), ('style.css', 'text/css'),
                           ('field.png', 'image/png'), ('mark.svg', 'image/svg+xml'),
                           ('fonts/PretendardVariable.woff2', 'font/woff2')):
            self.assertEqual(self.request('/demo/' + path)[0], mime)
        self.assertEqual(json.loads(self.request('/api/history')[1]), [])
        status = json.loads(self.request('/api/phone/status')[1])
        self.assertEqual(status, dict(enabled=False, connected=False, busy=False, error='수신 포트 사용 중'))
        uid = '1' * 32
        (self.root / uid).mkdir()
        (self.root / uid / 'analysis.mp4').write_bytes(b'abcdef')
        self.assertEqual(self.request(f'/media/{uid}/analysis.mp4', 206, {'Range': 'bytes=2-3'}),
                         ('video/mp4', b'cd'))

    def test_umpire_audio(self):
        ui = Path(self.enterContext(tempfile.TemporaryDirectory()))
        sounds = ui / 'demo' / 'umpire'
        sounds.mkdir(parents=True)
        self.start(ui=ui)
        for name in ('strike.wav', 'ball.wav', 'unknown.wav'):
            (sounds / name).write_bytes(b'RIFF' + name.encode())
            self.assertEqual(self.request('/demo/umpire/' + name, 206, {'Range': 'bytes=0-3'}),
                             ('audio/wav', b'RIFF'))

    def test_legacy_ui(self):
        self.start(ui=None)
        self.assertEqual(self.request('/')[1], (SERVER / 'ui/judgment.html').read_bytes())
        self.request('/demo/app.js', 404)
        self.assertNotIn('error', json.loads(self.request('/api/phone/status')[1]))

    def test_invalid_paths_and_foreign_requests(self):
        self.start()
        for path in ('../judgment.js', '%2e%2e%2fjudgment.js', '..%5cjudgment.js',
                     'app.js:stream.js', '/app.js', 'C:%5capp.js', '%00.png'):
            self.request('/demo/' + path, 404)
        for headers in ({'Host': 'example.org'}, {'Origin': 'null'},
                        {'Origin': 'https://example.org'}, {'Sec-Fetch-Site': 'cross-site'}):
            self.request('/', 403, headers)
            self.request('/api/history', 403, headers)
            self.request('/api/phone/capture', 403, headers, b'')

    def test_phone_timing_requires_a_registered_capture(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assertEqual(web.clip_source(folder), 'upload')
        for raw in ['null', '[]', '{', '{"source":"upload"}', '{}']:
            (folder / 'metadata.json').write_text(raw)
            self.assertEqual(web.clip_source(folder), 'upload')
        (folder / 'metadata.json').write_text('{"source":"phone"}')
        self.assertEqual(web.clip_source(folder), 'phone')

    def test_busy_covers_phone_and_running_analysis(self):
        phone = Mock()
        self.start(phone=phone)
        phone.status.return_value = {'enabled': True, 'busy': True}
        self.assertTrue(self.server.is_busy())
        phone.status.return_value = {'enabled': True, 'busy': False}
        self.assertFalse(self.server.is_busy())
        uid = 'a' * 32
        (self.root / uid).mkdir()
        (self.root / uid / 'upload.mp4').touch()
        started, finish = Event(), Event()

        def blocked(*args, on_decision):
            started.set()
            finish.wait(4)
            raise ValueError('mock failure')

        config = dict(id=uid, plate_points=[[80, 80], [105, 80]], trigger_frame=4)
        with patch.object(web, 'metadata', return_value=dict(width=120, height=100, frames=8, fps=30)), \
                patch.object(web, 'VideoPipeline') as pipeline:
            pipeline.return_value.run.side_effect = blocked
            job = json.loads(self.request('/api/analyze', 202, data=json.dumps(config))[1])['job']
            try:
                self.assertTrue(started.wait(2))
                self.assertTrue(self.server.is_busy())
            finally:
                finish.set()
            deadline = time.monotonic() + 2
            while self.server.is_busy() and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertFalse(self.server.is_busy())
            self.assertEqual(json.loads(self.request('/api/jobs/' + job)[1])['status'], 'error')

    def test_early_call_survives_encoding_and_history_waits_for_validation(self):
        self.start()
        uid = 'a' * 32
        (self.root / uid).mkdir()
        (self.root / uid / 'upload.mp4').touch()
        config = dict(id=uid, plate_points=[[80, 80], [105, 80]], trigger_frame=4)
        zone = [80, 17.5, 105, 55]
        result = dict(preview='STRIKE_ESTIMATE', reason='test', zone=zone, position=None,
                      zone_session=dict(height_source='plate_estimate', zone=zone))
        encoding, release = Event(), Event()

        def render(source, data, folder, progress, *, on_decision):
            on_decision(result)
            (folder / 'result.json').write_text(json.dumps(result), encoding='utf8')
            progress('결과 영상 인코딩')
            encoding.set()
            if not release.wait(5):
                raise TimeoutError()
            (folder / 'analysis.mp4').write_bytes(b'video')
            (folder / 'validation.json').write_text('{}')
            return result

        with patch.object(web, 'metadata', return_value=dict(width=120, height=100, frames=8, fps=30)), \
                patch.object(web, 'VideoPipeline') as pipeline:
            pipeline.return_value.run.side_effect = render
            job = json.loads(self.request('/api/analyze', 202, data=json.dumps(config))[1])['job']
            path = '/api/jobs/' + job
            try:
                self.assertTrue(encoding.wait(2))
                state = json.loads(self.request(path)[1])
                self.assertEqual(state['status'], 'running')
                self.assertEqual(state['preview'], result['preview'])
                self.assertEqual(state['zone_session'], result['zone_session'])
                self.assertEqual(state['message'], '결과 영상 인코딩')
                self.assertTrue(self.server.is_busy())
                self.assertEqual(json.loads(self.request('/api/history')[1]), [])
                self.request(f'/media/{job}/analysis.mp4', 404)
            finally:
                release.set()
            done = json.loads(self.request(f"{path}?after={state['revision']}")[1])
            self.assertGreater(done['revision'], state['revision'])
            self.assertEqual(done['status'], 'done')
            self.assertEqual(done['preview'], result['preview'])
            entry = json.loads(self.request('/api/history')[1])[0]
            self.assertEqual(entry['id'], job)
            self.assertEqual(entry['zone_session'], result['zone_session'])
            self.assertEqual(self.request(f'/media/{job}/analysis.mp4')[1], b'video')


if __name__ == '__main__':
    unittest.main()
