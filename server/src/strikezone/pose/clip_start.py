"""Suggest a pitcher-motion onset in a single, fixed-camera phone clip."""
import math

import cv2
import numpy as np

from .pitch_start import PitchStartDetector
from .zone import valid_box


def _manual(reason):
    return dict(trigger_frame=None, reason=f'{reason} 투구 시작 프레임을 직접 지정하세요.')


def _scaled_roi(roi, width, height, size):
    if not isinstance(roi, (list, tuple)) or len(roi) != 4:
        return None
    if not all(type(v) in (float, int) and 0 <= v <= max(width, height) for v in roi):
        return None
    if not valid_box(roi, width, height):
        return None
    sx, sy = size[0] / width, size[1] / height
    return [round(v * scale) for v, scale in zip(roi, (sx, sy, sx, sy))]


def select_pitch_start(path, pitcher_roi, batter_roi=None):
    """Return a zero-based motion candidate, never a guessed release time."""
    if pitcher_roi is None:
        return _manual('투수 영역이 지정되지 않았습니다.')

    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            return _manual('영상을 열 수 없습니다.')
        count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        if not math.isfinite(count) or count < 4:
            return _manual('분석할 영상 프레임이 부족합니다.')
        frames = int(count)
        for index in range(frames):
            ok, image = cap.read()
            if not ok or image is None:
                return _manual('영상을 끝까지 읽을 수 없습니다.')
            if index == 0:
                height, width = image.shape[:2]
                # Reduce pixel cost, preserving every original frame and its index.
                scale = min(1.0, 640 / max(width, height))
                size = (max(1, round(width * scale)), max(1, round(height * scale)))
                pitcher = _scaled_roi(pitcher_roi, width, height, size)
                if pitcher is None:
                    return _manual('투수 영역이 올바르지 않습니다.')
                batter = (0, 0, 0, 0)  # Empty slice leaves the background intact.
                if batter_roi is not None:
                    batter = _scaled_roi(batter_roi, width, height, size)
                    if batter is None:
                        return _manual('타자 영역이 올바르지 않습니다.')
                detector = PitchStartDetector(pitcher, batter)
                mask = np.zeros(size[::-1], np.uint8)
            elif image.shape[:2] != (height, width):
                return _manual('영상 도중 화면 크기가 바뀌었습니다.')

            if scale < 1:
                image = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
            # Keep checking the background even after a candidate is confirmed.
            state = detector.update(image, mask, index)
            if state['state'] == 'interrupted':
                if state['reason'] == 'background_change':
                    return _manual('카메라가 움직였거나 배경이 크게 바뀌었습니다.')
                return _manual('투수 움직임과 배경을 비교할 영역이 부족합니다.')
    except cv2.error:
        return _manual('영상 프레임을 처리할 수 없습니다.')
    finally:
        cap.release()

    if detector.event is None:
        return _manual('투수의 준비 자세와 이어지는 움직임을 감지하지 못했습니다.')
    onset = detector.event['onset_frame_index']
    if not 1 <= onset < frames - 2:
        return _manual('투구 시작 후보 전후의 영상이 부족합니다.')
    return dict(trigger_frame=onset, reason='투수 움직임의 시작 후보입니다. 공을 놓은 시점은 확인되지 않았습니다.')
