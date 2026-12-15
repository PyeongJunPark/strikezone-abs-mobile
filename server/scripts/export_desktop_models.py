"""Export the two local YOLO checkpoints for offline, rectangular OpenVINO inference."""
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def export():
    cache = ROOT / 'outputs' / 'build-config'
    cache.mkdir(parents=True, exist_ok=True)
    os.environ.update(YOLO_CONFIG_DIR=str(cache), YOLO_AUTOINSTALL='false', YOLO_OFFLINE='true')
    from ultralytics import YOLO
    import openvino as ov
    from ultralytics import __version__ as yolo_version

    for stem, task, size in [('pose', 'pose', 960), ('ball', 'detect', 1280)]:
        source = ROOT / 'models' / f'{stem}.pt'
        target = source.parent / f'{stem}_openvino_model'
        manifest = target / 'desktop.json'
        signature = {'sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
                     'openvino': ov.__version__, 'ultralytics': yolo_version, 'size': size}
        if (manifest.exists() and json.loads(manifest.read_text(encoding='utf-8')).get('source') == signature
                and all((target / f'{stem}.{ext}').is_file() for ext in ('xml', 'bin'))):
            continue
        model = YOLO(str(source))
        labels = model.names
        if model.task != task or (task == 'detect' and 'ball' not in labels.get(2, '').lower()):
            raise ValueError(f'Unexpected {stem} checkpoint: {model.task}, {labels}')
        print(stem, labels, flush=True)
        model.export(format='openvino', imgsz=size, dynamic=True, device='cpu',
                     batch=1, quantize=16, nms=False)
        data = dict(source=signature, names=labels, stride=int(max(model.model.stride)))
        manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    export()
