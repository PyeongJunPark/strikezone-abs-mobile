"""Desktop YOLO11 inference using the same original-frame coordinates as the Python server."""
from collections import deque
import json
from pathlib import Path
import sys
from threading import Lock

import cv2
import numpy as np

from strikezone.pose.detector import ALL_JOINTS


def prepare(image, size, stride=32):
    """Minimal stride-aligned letterbox, BGR to RGB, normalized NCHW."""
    h, w = image.shape[:2]
    gain = size / max(h, w)
    width, height = round(w * gain), round(h * gain)
    dx, dy = (size - width) % stride, (size - height) % stride
    left, top = dx // 2, dy // 2
    image = cv2.resize(image, (width, height), interpolation=cv2.INTER_LINEAR)
    image = cv2.copyMakeBorder(image, top, dy - top, left, dx - left, cv2.BORDER_CONSTANT,
                               value=(114, 114, 114))
    tensor = np.ascontiguousarray(image[None, :, :, ::-1].transpose(0, 3, 1, 2), dtype=np.float32)
    tensor /= 255.0
    return tensor, (gain, left, top, w, h)


def decode(raw, geometry, pose=False):
    """Decode pre-NMS YOLO11 pose (1 class, 17 joints) or the 4-class baseball detector."""
    count, wanted, threshold = (1, 0, .25) if pose else (4, 2, .08)
    if raw.ndim != 3 or raw.shape[:2] != (1, 56 if pose else 8):
        raise ValueError(f'모델 출력 형식을 확인하세요. {raw.shape}')
    scores = raw[0, 4:4+count]
    selected = (scores[wanted] > threshold) & (scores.argmax(axis=0) == wanted)
    if not selected.any():
        return []
    rows = raw[0].T[selected].astype(np.float32, copy=True)
    boxes = rows[:, :4].copy()
    boxes[:, :2] -= boxes[:, 2:] / 2
    # The detector is single-class after the filter, so class offsets are unnecessary.
    keep = cv2.dnn.NMSBoxes(boxes.tolist(), rows[:, 4+wanted].tolist(), threshold, .7)
    boxes[:, 2:] += boxes[:, :2]
    gain, left, top, w, h = geometry
    boxes[:, ::2] = np.clip((boxes[:, ::2] - left) / gain, 0, w)
    boxes[:, 1::2] = np.clip((boxes[:, 1::2] - top) / gain, 0, h)
    result = []
    for i in np.asarray(keep).reshape(-1)[:300]:
        box, score = boxes[i].tolist(), float(rows[i, 4+wanted])
        if not pose:
            result.append((box, score))
            continue
        joints = rows[i, 5:].reshape(17, 3)
        joints[:, 0] = np.clip((joints[:, 0] - left) / gain, 0, w)
        joints[:, 1] = np.clip((joints[:, 1] - top) / gain, 0, h)
        points = {name: dict(xy=joints[n, :2].tolist(), confidence=float(joints[n, 2]))
                  for name, n in ALL_JOINTS.items()}
        result.append(dict(bbox_xyxy=box, confidence=score, keypoints=points))
    return result


class DesktopInference:
    """A single analysis worker owns the model requests. HTTP readers only see snapshots."""

    def __init__(self, pose, ball, *, cpu_only=False, core=None):
        if core is None:
            from openvino import Core
            core = Core()
        self.core = core
        self.models = {'pose': Path(pose), 'ball': Path(ball)}
        self.compiled = {}
        self.lock = Lock()
        self.executed = {}
        self.fallback = False
        self.warmup_state = None
        try:
            available = core.available_devices
        except RuntimeError:
            available = ['CPU']
        self.device = 'CPU' if cpu_only else next(
            (gpu for gpu in available if gpu.split('.')[0] == 'GPU'), 'CPU')
        self.name = self.device_name(self.device)
        self.parallel = self.device.startswith('GPU')

    def device_name(self, device):
        try:
            return str(self.core.get_property(device, 'FULL_DEVICE_NAME'))
        except RuntimeError:
            return device

    def status(self):
        with self.lock:
            state = dict(runtime='OpenVINO', device=self.device, name=self.name,
                         executed=self.executed.copy(), fallback=self.fallback)
            if self.warmup_state is not None:
                state.update(warmup=self.warmup_state, ball_requests=2 if self.parallel else 1)
            return state

    def warmup(self, width, height, plate_points):
        """Run both models on blank crops once, on the same worker as real jobs."""
        from .video_pipeline import input_crops, plate_geometry
        with self.lock:
            if self.warmup_state is not None:
                return
            self.warmup_state = 'running'
        try:
            if width > 16384 or height > 16384 or width * height > 34_000_000:
                raise ValueError('Invalid warm-up resolution')
            top, (x, y, r, b) = input_crops(width, height, plate_geometry(plate_points))
            blank = np.zeros((height, width, 3), np.uint8)
            self.detect_balls([blank[top:], blank[top:]] if self.parallel else [blank[top:]])
            self.detect('pose', blank[y:b, x:r])
        except Exception:
            with self.lock:
                self.warmup_state = 'failed'
            raise
        with self.lock:
            self.warmup_state = 'ready'

    def _requests(self, task, shape):
        current = self.compiled.get(task)
        if current is None or current[0] != shape:
            # Use the actual letterbox dimensions. Keep only the most recent shape per task.
            model = self.core.read_model(str(self.models[task]))
            model.reshape({0: list(shape)})
            parallel = task == 'ball' and self.parallel
            options = {'PERFORMANCE_HINT': 'LATENCY'}
            if parallel:
                options['NUM_STREAMS'] = '2'
            compiled = self.core.compile_model(model, self.device, options)
            used = ', '.join(compiled.get_property('EXECUTION_DEVICES'))
            current = shape, [compiled.create_infer_request() for _ in range(2 if parallel else 1)], used
            self.compiled[task] = current
        return current[1], current[2]

    def _infer(self, task, tensor):
        requests, used = self._requests(task, tensor.shape)
        result = requests[0].infer({0: tensor}, share_inputs=True)[0]
        with self.lock:
            self.executed[task] = used
        return result

    def _parallel_balls(self, frames):
        # Two independent requests may finish out of order. Keep each shared
        # input alive until its wait, and read outputs before reusing a request.
        pending = deque()
        results = []
        def collect():
            request, tensor, geometry = pending.popleft()
            request.wait()
            results.append(decode(request.get_output_tensor().data, geometry))
        try:
            for i, frame in enumerate(frames):
                if len(pending) == 2:
                    collect()
                tensor, geometry = prepare(frame, 1280)
                if i == 0:
                    requests, used = self._requests('ball', tensor.shape)
                request = requests[i % 2]
                request.start_async({0: tensor}, share_inputs=True)
                pending.append((request, tensor, geometry))
            while pending:
                collect()
        finally:
            # Drain work before discarding a failed batch or switching devices.
            for request, tensor, _ in pending:
                try:
                    request.wait()
                except (RuntimeError, MemoryError):
                    pass
        with self.lock:
            self.executed['ball'] = used
        return results

    def detect_balls(self, frames):
        """One fixed-size batch, in capture order. Never emit partial retries."""
        if self.parallel and len(frames) > 1:
            try:
                return self._parallel_balls(frames)
            except (RuntimeError, MemoryError) as exc:
                print(f'Parallel inference failed, retrying serially: {exc}', file=sys.stderr)
                self.compiled.pop('ball', None)
                with self.lock:
                    self.parallel = False
        return [self.detect('ball', frame) for frame in frames]

    def detect(self, task, frame):
        pose = task == 'pose'
        tensor, geometry = prepare(frame, 960 if pose else 1280)
        try:
            raw = self._infer(task, tensor)
        except (RuntimeError, MemoryError) as exc:
            if not self.device.startswith('GPU'):
                raise
            print(f'GPU unavailable, retrying on CPU: {exc}', file=sys.stderr)
            self.compiled.clear()
            with self.lock:
                self.parallel = False
                self.device, self.name, self.fallback = 'CPU', self.device_name('CPU'), True
            raw = self._infer(task, tensor)
        return decode(raw, geometry, pose)

    def validate_models(self):
        for task, path in self.models.items():
            data = json.loads((path.parent / 'desktop.json').read_text(encoding='utf-8'))
            if (data['stride'] != 32 or data['source']['size'] != (960 if task == 'pose' else 1280)
                    or (task == 'ball' and 'ball' not in data['names']['2'].lower())):
                raise ValueError(f'{task} 모델을 다시 변환하세요.')
