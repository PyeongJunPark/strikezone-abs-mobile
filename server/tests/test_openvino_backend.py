"""Synthetic tensors and an injected core keep these tests independent of OpenVINO hardware."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from strikezone.judgment.openvino_backend import DesktopInference, decode, prepare


class GeometryTests(unittest.TestCase):
    def test_letterbox_rgb_and_ball_filtering(self):
        image = np.full((7, 32, 3), [0, 51, 255], dtype=np.uint8)
        tensor, geometry = prepare(image, 64)
        self.assertEqual(geometry, (2, 0, 9, 32, 7))
        self.assertEqual(tensor.shape, (1, 3, 32, 64))
        self.assertTrue(tensor.flags.c_contiguous)
        self.assertEqual(tensor.dtype, np.float32)
        np.testing.assert_allclose(tensor[0, :, 9, 0], [1, .2, 0])
        np.testing.assert_allclose(tensor[0, :, 8, 0], 114 / 255)

        # cx, cy, width, height, then class scores. Only class 2 is the ball.
        raw = np.array([
            [20, 15, 8, 4, 0, 0, .90, 0],
            [20, 15, 8, 4, 0, 0, .80, 0],   # overlapping duplicate
            [40, 15, 8, 4, 0, .9, .85, 0],  # another class wins
            [50, 15, 8, 4, 0, 0, .07, 0],   # low score
        ], dtype=np.float32).T[None]
        (box, score), = decode(raw, geometry)
        self.assertEqual(box, [8, 2, 12, 4])
        self.assertAlmostEqual(score, .9)

    def test_portrait_pose_restores_and_clips_joints(self):
        _, geometry = prepare(np.zeros((32, 7, 3), np.uint8), 64)
        raw = np.zeros((1, 56, 1), np.float32)
        raw[0, :5, 0] = [16, 32, 20, 60, .8]
        joints = raw[0, 5:, 0].reshape(17, 3)
        joints[5] = [13, 20, .75]  # COCO left shoulder
        joints[16] = [26, 70, .5]  # right ankle outside the frame
        person, = decode(raw, geometry, pose=True)
        self.assertEqual(person['bbox_xyxy'], [0, 1, 7, 31])
        self.assertAlmostEqual(person['confidence'], .8)
        self.assertEqual(person['keypoints']['left_shoulder'], {'xy': [2, 10], 'confidence': .75})
        self.assertEqual(person['keypoints']['right_ankle'], {'xy': [7, 32], 'confidence': .5})

    def test_rejects_incompatible_output_shape(self):
        for pose, channels in [(False, 56), (True, 8)]:
            with self.assertRaises(ValueError):
                decode(np.zeros((1, channels, 1)), (1, 0, 0, 32, 32), pose=pose)


class InferenceTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((8, 64, 3), np.uint8)
        self.core = Mock(available_devices=['CPU', 'GPU.0'])
        self.core.get_property.side_effect = lambda device, key: 'Fake ' + device
        self.compiled = self.core.compile_model.return_value
        self.compiled.get_property.return_value = ['CPU']
        self.request = self.compiled.create_infer_request.return_value
        self.empty = [np.zeros((1, 8, 1), np.float32)]
        self.request.infer.return_value = self.empty

    def engine(self, **kwargs):
        return DesktopInference('pose.xml', 'ball.xml', core=self.core, **kwargs)

    def test_gpu_failure_retries_on_cpu_and_stays_there(self):
        engine = self.engine()
        self.assertEqual(engine.status()['device'], 'GPU.0')
        self.request.infer.side_effect = [RuntimeError('GPU failed'), self.empty, self.empty]
        with patch('sys.stderr'):
            self.assertEqual(engine.detect('ball', self.frame), [])
        self.assertEqual(engine.detect('ball', self.frame), [])
        self.assertEqual([call.args[1] for call in self.core.compile_model.call_args_list],
                         ['GPU.0', 'CPU'])
        self.assertEqual(engine.status(), dict(runtime='OpenVINO', device='CPU', name='Fake CPU',
                                               fallback=True, executed={'ball': 'CPU'}))

    def test_forced_cpu_reuses_matching_shape_and_propagates_errors(self):
        engine = self.engine(cpu_only=True)
        for frame in [self.frame, self.frame, self.frame.transpose(1, 0, 2)]:
            engine.detect('ball', frame)
        self.assertFalse(engine.status()['fallback'])
        self.assertEqual([call.args[1] for call in self.core.compile_model.call_args_list],
                         ['CPU', 'CPU'])
        shapes = self.core.read_model.return_value.reshape.call_args_list
        self.assertEqual([call.args[0][0] for call in shapes], [[1, 3, 160, 1280], [1, 3, 1280, 160]])
        self.request.infer.side_effect = RuntimeError('CPU failed')
        with self.assertRaisesRegex(RuntimeError, 'CPU failed'):
            engine.detect('ball', self.frame.transpose(1, 0, 2))

    def test_pose_uses_gpu_and_reports_executed_device(self):
        self.request.infer.return_value = [np.zeros((1, 56, 1), np.float32)]
        self.compiled.get_property.return_value = ['GPU.0']
        engine = self.engine()
        before = engine.status()
        self.assertEqual(engine.detect('pose', self.frame), [])
        self.core.read_model.assert_called_once_with('pose.xml')
        self.assertEqual(self.request.infer.call_args.args[0][0].shape, (1, 3, 128, 960))
        self.assertEqual(before['executed'], {})
        self.assertEqual(engine.status()['executed'], {'pose': 'GPU.0'})

    def test_async_pair_keeps_order_and_reuses_requests(self):
        engine = self.engine()
        events = []
        def slot(name):
            request = Mock()
            request.infer.return_value = self.empty
            def start(inputs, share_inputs):
                self.assertTrue(share_inputs)
                events.append(name + '+')
                value = inputs[0][0, 0, 0, 0]
                raw = np.array([640, 80, 80, 40, 0, 0, value, 0], np.float32)
                request.get_output_tensor.return_value.data = raw.reshape(1, 8, 1)
            request.start_async.side_effect = start
            request.wait.side_effect = lambda: events.append(name + '-')
            return request
        self.compiled.create_infer_request.side_effect = [slot('A'), slot('B')]
        values = [168, 102, 204]
        frames = [np.full_like(self.frame, i) for i in values]
        result = engine.detect_balls(frames)
        self.assertEqual([round(row[0][1] * 255) for row in result], values)
        self.assertEqual(events, ['A+', 'B+', 'A-', 'A+', 'B-', 'A-'])
        self.assertEqual(self.core.compile_model.call_args.args[2]['NUM_STREAMS'], '2')
        self.assertEqual(engine.detect_balls([]), [])
        engine.detect_balls(frames[:1])
        self.core.compile_model.assert_called_once()

    def test_failed_async_batch_drains_and_retries_entire_group_on_gpu(self):
        engine = self.engine()
        a, b = Mock(), Mock()
        self.compiled.create_infer_request.side_effect = [a, b, self.request]
        a.wait.side_effect = RuntimeError('driver error')
        with patch('sys.stderr'):
            self.assertEqual(engine.detect_balls([self.frame] * 3), [[], [], []])
        b.wait.assert_called_once()
        self.assertFalse(engine.parallel)
        self.assertEqual(self.request.infer.call_count, 3)
        self.assertEqual([c.args[1] for c in self.core.compile_model.call_args_list], ['GPU.0'] * 2)
        self.assertNotIn('NUM_STREAMS', self.core.compile_model.call_args.args[2])

    def test_unsupported_streams_then_gpu_failure_falls_back_to_cpu(self):
        engine = self.engine()
        self.core.compile_model.side_effect = [RuntimeError('streams'), RuntimeError('device'), self.compiled]
        with patch('sys.stderr'):
            self.assertEqual(engine.detect_balls([self.frame] * 2), [[], []])
        self.assertTrue(engine.status()['fallback'])
        self.assertEqual(engine.status()['device'], 'CPU')
        self.assertEqual(self.request.infer.call_count, 2)

    def test_startup_warms_exact_portrait_crops_once(self):
        engine = self.engine()
        self.request.get_output_tensor.return_value.data = self.empty[0]
        self.request.infer.return_value = [np.zeros((1, 56, 1), np.float32)]
        source = (1080, 1920, [[471, 1488], [511, 1488]])
        for _ in range(2):
            engine.warmup(*source)
        self.assertEqual(engine.status()['warmup'], 'ready')
        self.assertEqual(engine.status()['ball_requests'], 2)
        self.assertEqual(self.request.start_async.call_count, 2)
        self.assertEqual(self.request.infer.call_count, 1)
        image = np.zeros((1920, 1080, 3), np.uint8)
        engine.detect_balls([image[848:]] * 2)
        engine.detect('pose', image[1008:1568, 271:711])
        self.assertEqual(self.core.compile_model.call_count, 2)

    def test_invalid_warmup_never_prevents_later_inference(self):
        engine = self.engine(cpu_only=True)
        with self.assertRaises(ValueError):
            engine.warmup(999999, 999999, [[10, 50], [60, 50]])
        self.assertEqual(engine.status()['warmup'], 'failed')
        self.assertEqual(engine.detect_balls([self.frame]), [[]])


if __name__ == '__main__':
    unittest.main()
