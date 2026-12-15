"""Exercise the local recorded-video source without connecting to a phone."""
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import desktop
from practice import interval, Practice


class PracticeTests(unittest.TestCase):
    meta = dict(width=320, height=180, fps=30, frames=300)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.args = SimpleNamespace(port=0, output=self.root/'jobs', ffmpeg='ffmpeg',
                                    pose_model='pose.xml', ball_model='ball.xml', inference=None)
        self.manifest = self.root/'practice.json'
        self.item = dict(file='scene.mp4', label='Court', cues=[dict(start=0, label='1')],
                         plate_points=[[110, 160], [150, 160]])
        self.manifest.write_text(json.dumps(dict(sources=[self.item])))
        (self.root/'scene.mp4').write_bytes(b'clip')
        self.enterContext(patch('practice.metadata', return_value=self.meta))

    def test_interval_keeps_only_present_and_past_frames(self):
        self.assertEqual(interval(self.meta, 1.01), (0, 31))
        self.assertEqual(interval(self.meta, 7.277), (84, 219))
        self.assertEqual(interval(self.meta, 10), (165, 300))
        for time in (0, -1, 11, float('nan'), float('inf'), '5', True, None):
            with self.assertRaises(ValueError):
                interval(self.meta, time)

    def test_manifest_cannot_expose_a_different_folder(self):
        for name in ('../scene.mp4', 'C:/other/file.mp4', 'scene.txt'):
            self.manifest.write_text(json.dumps(dict(sources=[dict(self.item, file=name)])))
            with self.assertRaises(ValueError):
                Practice(self.manifest, self.args)

    def test_no_phone_single_job_and_early_decision(self):
        def call(path, code=200, data=None):
            conn = HTTPConnection(*server.server_address, timeout=4)
            try:
                body = json.dumps(data) if data is not None else None
                conn.request('POST' if body else 'GET', path, body, {'Content-Type':'application/json'})
                with conn.getresponse() as response:
                    payload = response.read()
                    self.assertEqual(response.status, code, payload[:120])
                    return json.loads(payload) if response.headers.get_content_type()=='application/json' else payload
            finally:
                conn.close()

        analyze, render, decided = threading.Event(), threading.Event(), threading.Event()
        def fake_run(clip, config, folder, progress, *, on_decision):
            analyze.wait(5)
            on_decision(dict(preview='BALL_ESTIMATE'))
            decided.set()
            render.wait(5)

        self.enterContext(patch('desktop.resources', return_value=self.args))
        self.enterContext(patch('strikezone.judgment.openvino_backend.DesktopInference'))
        self.enterContext(patch('desktop.compatible_server', side_effect=AssertionError('legacy access')))
        self.enterContext(patch('serve_judgment.PhoneReceiver', side_effect=AssertionError('live TCP')))
        extract = self.enterContext(patch('practice.extract'))
        self.enterContext(patch('practice.VideoPipeline.run', side_effect=fake_run))
        with desktop.running_server(self.args.output, practice=self.manifest) as (server, phone):
            try:
                self.assertIsNone(phone)
                self.assertIn(b'practice.js', call('/'))
                self.assertEqual(call('/practice/0.mp4'), b'clip')
                call('/practice/1.mp4', 404)
                call('/api/phone/capture', 404, {})
                call('/api/practice', 400, dict(source=-1, time=4))
                body = dict(source=0, time=7.277)
                job = call('/api/practice', 202, body)
                call('/api/practice', 409, body)
                self.assertEqual((job['first_frame'], job['last_frame']), (84, 218))
                analyze.set()
                self.assertTrue(decided.wait(4))
                result = call('/api/jobs/'+job['job'])
                self.assertEqual(result['status'], 'done')
                self.assertEqual(result['preview'], 'BALL_ESTIMATE')
                self.assertFalse(result['replay_ready'])
                self.assertTrue(server.is_busy())
                self.assertEqual(extract.call_args.args[3:5], (84, 219))
            finally:
                analyze.set()
                render.set()
