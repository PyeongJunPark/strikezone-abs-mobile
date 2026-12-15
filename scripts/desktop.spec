# -*- mode: python ; coding: utf-8 -*-
"""One-file Windows OpenVINO build. Only include inference models and runtime assets."""
from importlib.util import find_spec
from pathlib import Path

from imageio_ffmpeg import get_ffmpeg_exe
from PyInstaller.utils.hooks import copy_metadata


root = Path(SPECPATH).parent
ui = root / 'server' / 'ui'
scripts = root / 'server' / 'scripts'
ffmpeg = Path(get_ffmpeg_exe())
if not ffmpeg.is_file():
    raise FileNotFoundError(ffmpeg)
libs = Path(find_spec('openvino').origin).parent / 'libs'
plugins = ['openvino.dll', 'openvino_ir_frontend.dll', 'openvino_intel_cpu_plugin.dll',
           'openvino_intel_gpu_plugin.dll', 'tbb12.dll', 'tbbbind_2_5.dll', 'tbbmalloc.dll',
           'tbbmalloc_proxy.dll']
data = [
    (str(ui / 'demo.html'), 'server/ui'),
    (str(ui / 'practice.html'), 'server/ui'),
    (str(ui / 'demo'), 'server/ui/demo'),
    (str(libs / 'cache.json'), 'openvino/libs'),
]
for task in ('pose', 'ball'):
    directory = f'models/{task}_openvino_model'
    for name in (task + '.xml', task + '.bin', 'desktop.json'):
        data.append((str(root / directory / name), directory))
for package in ('openvino', 'numpy', 'opencv-python'):
    data += copy_metadata(package)

a = Analysis(
    [str(scripts / 'desktop.py')],
    pathex=[str(scripts), str(root / 'server' / 'src')],
    binaries=[(str(libs / name), 'openvino/libs') for name in plugins],
    datas=data,
    hiddenimports=[
        'webview.platforms.winforms', 'webview.platforms.edgechromium', 'clr_loader',
        'openvino._pyopenvino',
    ],
    excludes=['imageio_ffmpeg', 'tkinter', 'PyQt5', 'PyQt6', 'PySide6', 'IPython', 'pytest',
              'torch', 'torchvision', 'ultralytics', 'polars', 'matplotlib', 'scipy', 'onnx',
              'openvino.tools', 'openvino.torch', 'openvino.frontend.pytorch'],
)
a.datas.append(('tools/ffmpeg.exe', str(ffmpeg), 'DATA'))
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='StrikeZone',
          icon=str(ui / 'strikezone.ico'), debug=False, strip=False, upx=False, console=False)
