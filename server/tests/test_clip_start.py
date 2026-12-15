import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from strikezone.pose.clip_start import select_pitch_start


class ClipStartTests(unittest.TestCase):
    pitcher = [10, 10, 60, 90]

    def setUp(self):
        self.still = np.zeros((100, 120, 3), np.uint8)
        self.clip = [self.still] * 4
        for x in (15, 30, 35):
            image = self.still.copy()
            image[20:60, x:x+20] = 255
            self.clip.append(image)

    def detect(self, images, pitcher=pitcher, batter=None, count=None):
        with patch('strikezone.pose.clip_start.cv2.VideoCapture') as capture:
            cap = capture.return_value
            cap.isOpened.return_value = True
            cap.get.return_value = len(images) if count is None else count
            cap.read.side_effect = [(True, image) for image in images] + [(False, None)]
            result = select_pitch_start('phone.mp4', pitcher, batter)
            cap.set.assert_not_called()
            cap.release.assert_called_once()
        self.assertTrue(result['reason'])
        return result

    def test_uses_onset_not_confirmation_at_last_allowed_frame(self):
        self.assertEqual(self.detect(self.clip)['trigger_frame'], 4)
        self.assertIsNone(self.detect(self.clip[:-1])['trigger_frame'])

    def test_no_pitcher_does_not_open_video_or_guess(self):
        with patch('strikezone.pose.clip_start.cv2.VideoCapture') as capture:
            result = select_pitch_start('phone.mp4', None)
            capture.assert_not_called()
        self.assertIsNone(result['trigger_frame'])
        self.assertIn('직접 지정', result['reason'])

    def test_invalid_regions_never_produce_a_trigger(self):
        for roi in ([], [10, 5, 10, 90], [0, 1, 121, 30], [1, 1, 3, 3],
                    [10, 10, float('nan'), 90], [True, 10, 60, 90], 'abcd'):
            with self.subTest(roi=roi):
                self.assertIsNone(self.detect(self.clip, pitcher=roi)['trigger_frame'])
        self.assertIsNone(self.detect(self.clip, batter=[-1, 0, 40, 70])['trigger_frame'])

    def test_no_motion_and_one_frame_flash_require_manual_review(self):
        self.assertIsNone(self.detect([self.still] * 12)['trigger_frame'])
        self.assertIsNone(self.detect(self.clip[:5] + [self.still] * 3)['trigger_frame'])

    def test_camera_change_after_candidate_cancels_it(self):
        result = self.detect(self.clip + [np.full_like(self.still, 255)])
        self.assertIsNone(result['trigger_frame'])
        self.assertIn('배경', result['reason'])

    def test_batter_motion_excluded_only_when_marked(self):
        self.clip[4][:, 80:] = 255
        self.assertIsNone(self.detect(self.clip)['trigger_frame'])
        self.assertEqual(self.detect(self.clip, batter=[75, 0, 120, 100])['trigger_frame'], 4)

    def test_resizing_preserves_original_indices_and_both_rois(self):
        self.clip[4][:, 80:] = 255
        images = [cv2.resize(image, (1920, 1080)) for image in self.clip]
        result = self.detect(images, [160, 108, 960, 972], [1200, 0, 1920, 1080])
        self.assertEqual(result['trigger_frame'], 4)

    def test_decode_failure_or_resolution_change_cancels_candidate(self):
        self.assertIsNone(self.detect(self.clip, count=len(self.clip) + 1)['trigger_frame'])
        self.assertIsNone(self.detect(self.clip + [self.still[:-1]])['trigger_frame'])


if __name__ == '__main__':
    unittest.main()
