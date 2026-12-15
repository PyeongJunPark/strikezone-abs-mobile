# -*- mode: python ; coding: utf-8 -*-
"""One-file Windows CPU build. Never include uploads, settings, or job output."""
import os
from pathlib import Path

from imageio_ffmpeg import get_ffmpeg_exe
from PyInstaller.utils.hooks import collect_dynamic_libs, copy_metadata


root = Path(SPECPATH).parent
ui = root / 'server' / 'ui'
scripts = root / 'server' / 'scripts'
ffmpeg = Path(get_ffmpeg_exe())
if not ffmpeg.is_file():
    raise FileNotFoundError(ffmpeg)
config = root / 'outputs' / 'build-config'
config.mkdir(exist_ok=True, parents=True)
os.environ.update(YOLO_CONFIG_DIR=str(config), YOLO_AUTOINSTALL='false', YOLO_OFFLINE='true')

data = [
    (str(ui / 'demo.html'), 'server/ui'),
    (str(ui / 'demo'), 'server/ui/demo'),
    (str(root / 'models' / 'pose.pt'), 'models'),
    (str(root / 'models' / 'ball.pt'), 'models'),
]
for package in ('torch', 'torchvision', 'ultralytics', 'numpy', 'polars', 'opencv-python'):
    data += copy_metadata(package)

a = Analysis(
    [str(scripts / 'desktop.py')],
    pathex=[str(scripts), str(root / 'server' / 'src')],
    binaries=collect_dynamic_libs('torchvision'),
    datas=data,
    hiddenimports=[
        'webview.platforms.winforms', 'webview.platforms.edgechromium', 'clr_loader',
        'ultralytics.models', 'ultralytics.nn.tasks', 'ultralytics.models.yolo.pose.predict',
        'ultralytics.models.yolo.detect.predict', '_polars_runtime_32._polars_runtime',
    ],
    module_collection_mode={'torchvision': 'pyz+py', 'ultralytics': 'pyz+py'},
    hooksconfig={'matplotlib': {'backends': ['Agg']}},
    excludes=['imageio_ffmpeg', 'tkinter', 'PyQt5', 'PyQt6', 'PySide6', 'IPython', 'pytest'],
)
a.datas.append(('tools/ffmpeg.exe', str(ffmpeg), 'DATA'))
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='StrikeZone',
          icon=str(ui / 'strikezone.ico'), debug=False, strip=False, upx=False, console=False)
