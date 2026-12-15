"""Desktop arms at frame zero without freezing an empty pose history."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from strikezone.judgment import video_pipeline as video
from strikezone.ball.manual_pitch import track_manual_pitch


class PoseEngine:
    def __init__(self, lift_at=12):
        self.lift_at = lift_at
        self.frames = []

    def detect(self, task, image):
        if task != 'pose':
            raise AssertionError('Expected a cached ball track')
        frame = int(image[0, 0, 0])
        self.frames.append(frame)
        lift = 20 if frame >= self.lift_at else 0
        joints = dict(left_shoulder=20, right_shoulder=20, left_hip=40, right_hip=40,
                      left_knee=80-lift, right_knee=80, left_wrist=25, right_wrist=26)
        return [dict(bbox_xyxy=[135, 10, 175, 100], keypoints={
            name: dict(xy=[151, y], confidence=.99) for name, y in joints.items()})]

    def status(self):
        return {'device': 'mock'}


class FirstFrameTests(unittest.TestCase):
    meta = dict(width=200, height=130, frames=135, fps=30)
    config = dict(plate_points=[[90, 100], [110, 100]], trigger_frame=0,
                  trigger_source='first_frame', reference_frame=None)

    def run_clip(self, engine, config=None, track=None):
        def images(path, start, stop):
            return {i: np.full((130, 200, 3), i, dtype=np.uint8) for i in range(start, stop)}
        pipeline = video.VideoPipeline.for_desktop(engine, 'unused')
        with tempfile.TemporaryDirectory() as out, patch.object(video, 'metadata', return_value=self.meta), \
                patch.object(video, 'read_video_frames', side_effect=images), patch.object(pipeline, 'render'):
            return pipeline.run(Path('clip.mp4'), config or self.config, out, cached_track=track or [])

    def test_stance_locks_before_leg_lift_and_never_follows_swing(self):
        engine = PoseEngine()
        result = self.run_clip(engine)
        self.assertEqual(result['clip_end_frame'], 135)
        self.assertFalse(result['manual_pitch_start'])
        self.assertEqual(engine.frames, [0, 3, 6, 9, 12, 15])
        state = result['zone_session']
        self.assertEqual(state['lock_reason'], 'sustained_pose_motion')
        self.assertEqual((state['reference_frame'], state['motion_start_frame'], state['lock_frame']), (9, 12, 15))
        self.assertEqual(state['zone'], [90, 30, 110, 80])
        self.assertEqual(result['zone_frames'][134], state)

    def test_no_motion_stops_before_ball_reaches_plate(self):
        engine = PoseEngine(lift_at=100)
        track = [dict(frame_index=f, center_xy=[100 + (f-24)*4, 70], confidence=.8)
                 for f in range(18, 32)]
        result = self.run_clip(engine, track=track)
        self.assertEqual(result['zone_session']['lock_reason'], 'ball_approach')
        self.assertEqual(engine.frames[-1], 21)
        self.assertEqual(result['zone_session']['zone'], [90, 30, 110, 80])

    def test_manual_and_legacy_modes(self):
        manual = self.run_clip(PoseEngine(), dict(self.config, manual_height=[15, 75]))
        self.assertEqual(manual['zone_session']['zone'], [90, 15, 110, 75])
        self.assertEqual(manual['pose_frames'], {})
        legacy = self.run_clip(PoseEngine(), dict(self.config, trigger_frame=10, trigger_source='manual'))
        self.assertTrue(legacy['manual_pitch_start'])
        self.assertEqual(legacy['zone_session']['lock_reason'], 'pitch_start')
        self.assertEqual(legacy['zone_session']['reference_frame'], 9)

    def test_zero_is_reserved_for_the_first_frame_mode(self):
        video.validate_config(self.config, self.meta)
        for changes in (dict(trigger_source='manual'), dict(trigger_frame=False),
                        dict(trigger_frame=4), dict(reference_frame=0)):
            with self.assertRaises(ValueError):
                video.validate_config(dict(self.config, **changes), self.meta)

    def test_phone_flight_can_begin_after_four_seconds(self):
        rows = [dict(frame_index=i, candidates=[dict(center_xy=[20+(i-122)*9, 70], confidence=.99)]
                     if i >= 122 else []) for i in range(135)]
        args = (rows, 0, [0, 0, 200, 130], [70, 10, 130, 120], 30, 200)
        self.assertFalse(track_manual_pitch(*args, defer_endpoint=True)['track'])
        track = track_manual_pitch(*args, acquisition_seconds=6, window_seconds=6, defer_endpoint=True)['track']
        self.assertEqual([track[0]['frame_index'], track[-1]['frame_index']], [122, 134])
