"""Frame-indexed fixtures for the desktop's 2.5 s first pass. No models or codecs."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from strikezone.judgment import video_pipeline as video


class Detector:
    def __init__(self, flight):
        self.flight = flight
        self.balls = []
        self.poses = []

    def detect_balls(self, frames):
        outputs = []
        for frame in frames:
            index = int(frame[0, 0, 0])
            self.balls.append(index)
            if index in self.flight:
                # A smooth approach ending at (100, 64) on the last observation.
                x = 100 - 6 * (self.flight[-1] - index)
                outputs.append([([x-3, 61, x+3, 67], .99)])
            else:
                outputs.append([])
        return outputs

    def detect(self, task, frame):
        assert task == 'pose'
        self.poses.append(int(frame[0, 0, 0]))
        return []  # Use the saved height, without skipping pose sampling.

    def status(self):
        return {'device': 'mock'}


class RecentBallTests(unittest.TestCase):
    def run_clip(self, *, count=135, fps=30, flight=(), cached_track=None, **options):
        meta = dict(width=200, height=130, frames=count, fps=fps)
        config = dict(trigger_frame=0, trigger_source='first_frame', plate_points=[[90, 100], [110, 100]],
                      fallback_height=[30, 80], id='a'*32, source='phone')
        config.update(options)
        engine = Detector(flight)
        pipeline = video.VideoPipeline.for_desktop(engine, 'unused')
        decisions = []

        def images(path, start, stop):
            return {i: np.full((130, 200, 3), i, np.uint8) for i in range(start, stop)}

        with tempfile.TemporaryDirectory() as out, patch.object(video, 'metadata', return_value=meta), \
                patch.object(video, 'read_video_frames', side_effect=images), patch.object(pipeline, 'render') as render:
            result = pipeline.run('input.mp4', config, out, cached_track=cached_track,
                                  on_decision=lambda r: decisions.append(r['preview']))
            rows = json.loads((Path(out) / 'detections.json').read_text(encoding='utf8'))
        self.assertEqual(decisions, [result['preview']])
        render.assert_called_once()
        self.assertEqual(list(render.call_args.args[0]), list(range(count)))
        self.assertEqual(list(result['zone_frames']), list(range(count)))
        self.assertEqual([row['frame_index'] for row in rows], sorted(engine.balls))
        self.assertEqual(engine.poses[0], 0)
        self.assertEqual(engine.poses, sorted(set(engine.poses)))  # Reuse poses when relinking.
        return engine.balls, result

    def test_clear_arrival_uses_only_75_ball_frames_and_original_pose_and_replay(self):
        frames, result = self.run_clip(flight=range(112, 125))
        self.assertEqual(result['zone_session']['height_source'], 'manual_fallback')
        self.assertEqual(result['zone'], [90, 30, 110, 80])
        self.assertEqual(frames, list(range(60, 135)))
        self.assertEqual(result['ball_search']['mode'], 'recent')
        self.assertEqual(result['ball_search']['detected_frames'], 75)
        self.assertEqual(result['ball_search']['first_frame'], 60)
        self.assertEqual(result['position']['frame_index'], 124)
        self.assertEqual(result['preview'], 'STRIKE_ESTIMATE')

    def test_no_batter_uses_plate_from_first_replay_frame_and_keeps_ball_decision(self):
        for y, call in ((100, 'STRIKE_ESTIMATE'), (78, 'BALL_ESTIMATE')):
            with self.subTest(y=y):
                frames, result = self.run_clip(flight=range(112, 125), fallback_height=None,
                                               plate_points=[[110, y+1], [90, y-1]])
                self.assertEqual(frames, list(range(60, 135)))
                self.assertEqual(result['preview'], call)
                self.assertEqual(result['zone'], [90, y-50, 110, y-20])
                state = result['zone_session']
                self.assertEqual((state['height_source'], state['lock_reason']),
                                 ('plate_estimate', 'plate_width_fallback'))
                self.assertIsNone(state['reference_frame'])
                self.assertTrue(all(s['zone'] == result['zone'] for s in result['zone_frames'].values()))
                self.assertIn('zone_estimated_from_plate_width', result['warnings'])
                self.assertEqual(result['confidence'], 'low')

    def test_no_ball_never_becomes_a_call_and_offscreen_estimate_is_rejected(self):
        _, result = self.run_clip(fallback_height=None, plate_points=[[85, 105], [115, 105]])
        self.assertEqual(result['zone'], [85, 30, 115, 75])
        self.assertEqual(result['ball_search']['mode'], 'expanded')
        self.assertEqual((result['preview'], result['reason']), ('UNJUDGEABLE', 'no_ball_observations'))
        _, result = self.run_clip(fallback_height=None, plate_points=[[85, 70], [115, 70]])
        self.assertIsNone(result['zone'])
        self.assertEqual((result['preview'], result['reason']), ('UNJUDGEABLE', 'missing_stable_stance'))

    def test_phone_and_practice_use_forward_suffix_then_only_missing_prefix(self):
        for source in (dict(source='phone'), dict(source=None, practice={})):
            with self.subTest(source=source):
                frames, result = self.run_clip(**source)
                self.assertEqual(frames, list(range(60, 135)) + list(range(60)))
                self.assertEqual(result['ball_search']['mode'], 'expanded')
                self.assertEqual(result['ball_search']['detected_frames'], 135)
                self.assertEqual(result['ball_search']['first_frame'], 0)
                self.assertEqual(result['preview'], 'UNJUDGEABLE')

    def test_first_pass_uses_clip_fps_and_actual_end(self):
        frames, _ = self.run_clip(fps=24, count=106)
        self.assertEqual(frames, list(range(46, 106)) + list(range(46)))

    def test_early_or_cut_off_flight_uses_original_timeline_after_retry(self):
        # Before F60, spanning F60, or just within the linker's 8-frame gap.
        for first in (25, 54, 68):
            with self.subTest(first=first):
                flight = range(first, first + 13)
                frames, result = self.run_clip(flight=flight)
                self.assertEqual(frames, list(range(60, 135)) + list(range(60)))
                self.assertEqual([p['frame_index'] for p in result['track']], list(flight))
                self.assertEqual(result['preview'], 'STRIKE_ESTIMATE')
                self.assertEqual(result['position']['frame_index'], flight[-1])

    def test_missing_confirmation_at_end_cannot_short_circuit(self):
        frames, _ = self.run_clip(flight=range(122, 135))
        self.assertEqual(frames, list(range(60, 135)) + list(range(60)))

    def test_short_clips_uploads_and_manual_triggers_keep_original_windows(self):
        for count, options, first in [(75, {}, 0), (42, {}, 0), (135, dict(source='upload'), 0),
                                      (130, dict(trigger_frame=10, trigger_source='manual'), 10)]:
            with self.subTest(count=count, options=options):
                frames, result = self.run_clip(count=count, **options)
                self.assertEqual(frames, list(range(first, count)))
                self.assertEqual(result['ball_search']['mode'], 'full')

    def test_reviewed_track_never_requests_new_detections(self):
        frames, result = self.run_clip(cached_track=[])
        self.assertEqual(frames, [])
        self.assertEqual(result['track_source'], 'cached_reviewed_track')
        self.assertEqual(result['ball_search']['mode'], 'cached')
