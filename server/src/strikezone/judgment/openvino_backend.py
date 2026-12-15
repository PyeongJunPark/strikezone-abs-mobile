"""Desktop YOLO11 inference using the same original-frame coordinates as the Python server."""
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
        try:
            available = core.available_devices
        except RuntimeError:
            available = ['CPU']
        self.device = 'CPU' if cpu_only else next(
            (gpu for gpu in available if gpu.split('.')[0] == 'GPU'), 'CPU')
        self.name = self.device_name(self.device)

    def device_name(self, device):
        try:
            return str(self.core.get_property(device, 'FULL_DEVICE_NAME'))
        except RuntimeError:
            return device

    def status(self):
        with self.lock:
            return dict(runtime='OpenVINO', device=self.device, name=self.name,
                        executed=self.executed.copy(), fallback=self.fallback)

    def _infer(self, task, tensor):
        current = self.compiled.get(task)
        if current is None or current[0] != tensor.shape:
            # Use the actual letterbox dimensions. Keep only the most recent shape per task.
            model = self.core.read_model(str(self.models[task]))
            model.reshape({0: list(tensor.shape)})
            compiled = self.core.compile_model(model, self.device, {'PERFORMANCE_HINT': 'LATENCY'})
            used = ', '.join(compiled.get_property('EXECUTION_DEVICES'))
            current = tensor.shape, compiled.create_infer_request(), used
            self.compiled[task] = current
        _, request, used = current
        result = request.infer({0: tensor}, share_inputs=True)[0]
        with self.lock:
            self.executed[task] = used
        return result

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
                self.device, self.name, self.fallback = 'CPU', self.device_name('CPU'), True
            raw = self._infer(task, tensor)
        return decode(raw, geometry, pose)

    def validate_models(self):
        for task, path in self.models.items():
            data = json.loads((path.parent / 'desktop.json').read_text(encoding='utf-8'))
            if (data['stride'] != 32 or data['source']['size'] != (960 if task == 'pose' else 1280)
                    or (task == 'ball' and 'ball' not in data['names']['2'].lower())):
                raise ValueError(f'{task} 모델을 다시 변환하세요.')
