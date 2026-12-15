"""Exercise the web server and phone protocol over two loopback sockets."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
from pathlib import Path
import socket
import struct
import sys
import tempfile
from threading import Thread
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import serve_judgment as web


CAPTURE = '/api/phone/capture'
STATUS = '/api/phone/status'


class PhoneWebTests(unittest.TestCase):
    def start(self, enabled=True):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'clips'
        phone = web.PhoneReceiver('127.0.0.1', port=0, timeout=3) if enabled else None
        self.serve(phone)

    def serve(self, phone):
        args = SimpleNamespace(output=self.root, port=0, pose_model=None, ball_model=None,
                               ffmpeg=None, device='cpu')
        server = self.enterContext(web.create_server(args, phone))
        self.port = server.server_port
        if isinstance(phone, web.PhoneReceiver):
            phone.start()
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def movie(self, shade=0):
        path = self.root.parent / 'sample.mp4'
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'mp4v'), 30, (120, 100))
        self.assertTrue(writer.isOpened())
        try:
            for x in [None] * 4 + [15, 30, 35, 35]:
                frame = np.full((100, 120, 3), shade, np.uint8)
                if x is not None:
                    frame[20:60, x:x+20] = 255
                writer.write(frame)
        finally:
            writer.release()
        return path.read_bytes()

    def request(self, path, body=None, expected=200, origin=None):
        headers = {'Origin': origin or f'http://127.0.0.1:{self.port}',
                   'Content-Type': 'application/octet-stream' if path == '/api/upload' else 'application/json'}
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        conn = HTTPConnection('127.0.0.1', self.port, timeout=5)
        try:
            conn.request('GET' if body is None else 'POST', path, body, headers)
            response = conn.getresponse()
            payload = response.read()
            self.assertEqual(response.status, expected, payload[:250])
            return json.loads(payload) if response.headers.get_content_type() == 'application/json' else payload
        finally:
            conn.close()

    def wait_for(self, path, key, target):
        end = time.monotonic() + 3
        while time.monotonic() < end:
            result = self.request(path)
            if result[key] == target:
                return result
            time.sleep(.01)
        self.fail(f'{path} did not reach {target}: {result}')

    def connect(self):
        status = self.request(STATUS)
        client = self.enterContext(socket.create_connection(('127.0.0.1', status['port']), timeout=3))
        return client, self.wait_for(STATUS, 'connected', True)['connection_id']

    def capture(self, client, data, expected=200):
        with ThreadPoolExecutor(max_workers=1) as pool:
            response = pool.submit(self.request, CAPTURE, b'', expected)
            with client.makefile('rb') as stream:
                self.assertEqual(stream.readline(), b'DUMP 4.5\n')
            client.sendall(struct.pack('!I', len(data)) + data)
            return response.result(timeout=5)

    def test_video_phone_writes_plate_and_capture_in_new_directories(self):
        try:
            from imageio_ffmpeg import get_ffmpeg_exe
        except ImportError:
            self.skipTest('Requires desktop FFmpeg')
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'clips'
        path = self.root.parent / '전체 영상.mp4'
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'mp4v'), 30, (160, 90))
        self.assertTrue(writer.isOpened())
        try:
            for _ in range(180):
                writer.write(np.zeros((90, 160, 3), np.uint8))
        finally:
            writer.release()
        self.serve(web.VideoPhone(path, get_ffmpeg_exe()))
        plate = self.request(CAPTURE, dict(time=0, plate_only=True))
        pitch = self.request(CAPTURE, dict(time=5.1, plate_only=False))
        self.assertNotEqual(plate['id'], pitch['id'])
        for clip, frames in ((plate, 1), (pitch, 135)):
            self.assertEqual((clip['source'], clip['frames']), ('phone', frames))
            jpeg = self.request(f"/api/frame?id={clip['id']}&frame={frames-1}")
            self.assertEqual(cv2.imdecode(np.frombuffer(jpeg, np.uint8), 1).shape, (90, 160, 3))

    def test_phone_clip_reaches_frame_selection_and_analysis(self):
        self.start()
        client, connection = self.connect()
        data = self.movie()
        clip = self.capture(client, data)
        self.assertEqual((clip['source'], clip['connection_id'], clip['bytes']), ('phone', connection, len(data)))
        uid = clip['id']
        jpeg = self.request(f'/api/frame?id={uid}&frame=4')
        self.assertEqual(cv2.imdecode(np.frombuffer(jpeg, np.uint8), 1).shape, (100, 120, 3))
        config = dict(id=uid, pitcher_roi=[10, 10, 60, 90])
        start = self.request('/api/pitch-start', config)
        self.assertEqual(start['trigger_frame'], 4)
        config.update(trigger_frame=start['trigger_frame'], plate_points=[[80, 80], [105, 80]])
        with patch.object(web, 'VideoPipeline') as pipeline:
            run = pipeline.return_value.run
            run.return_value = dict(preview='UNJUDGEABLE', reason='test', zone=None, position=None, zone_session={})
            job = self.request('/api/analyze', config, 202)['job']
            done = self.wait_for('/api/jobs/' + job, 'status', 'done')
            self.assertEqual(done['preview'], 'UNJUDGEABLE')
            self.assertEqual(run.call_args.args[:3], (self.root / uid / 'upload.mp4', config, self.root / job))

    def test_each_capture_is_independent_and_decode_failure_leaves_no_clip(self):
        self.start()
        client, _ = self.connect()
        data = self.movie()
        first = self.capture(client, data)['id']
        second = self.capture(client, self.movie(60))['id']
        self.assertNotEqual(first, second)
        with patch.object(web, 'read_video_frames', side_effect=ValueError('decode failed')):
            self.assertIn('error', self.capture(client, data, 502))
        self.assertEqual({p.name for p in self.root.iterdir()}, {first, second})
        self.assertEqual(self.request(f'/media/{first}/upload.mp4'), data)

    def test_invalid_capture_requests_and_no_connection(self):
        self.start()
        self.assertFalse(self.request(STATUS)['connected'])
        self.request(CAPTURE, b'', 409)
        self.request(CAPTURE, {}, 400)
        self.request(CAPTURE, b'', 403, origin='https://example.org')
        self.assertEqual(list(self.root.iterdir()), [])

    def test_manual_upload_still_works_without_phone_mode(self):
        self.start(enabled=False)
        self.assertFalse(self.request(STATUS)['enabled'])
        self.request(CAPTURE, b'', 409)
        clip = self.request('/api/upload', self.movie())
        self.assertEqual((clip['source'], clip['frames']), ('upload', 8))
        self.assertIsNone(self.request('/api/pitch-start', {'id': clip['id']})['trigger_frame'])
        self.request('/api/analyze', {'id': clip['id']}, 400)
        self.request('/api/pitch-start', {'id': '0' * 32}, 404)


if __name__ == '__main__':
    unittest.main()
