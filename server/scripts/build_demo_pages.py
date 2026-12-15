"""Export the sample-only web UI to a GitHub Pages project directory."""

from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / 'server' / 'ui'
TARGET = ROOT / 'outputs' / 'pages' / 'strikezone-abs-mobile'

# Keep the release independent of the contents of local analysis and upload folders.
ASSETS = (
    'app.js', 'icons.js', 'player.js', 'umpire.js', 'visualization.js', 'style.css',
    'mark.svg', 'field.png',
    'umpire/strike.wav', 'umpire/ball.wav', 'umpire/unknown.wav',
    'fonts/PretendardVariable.woff2', 'fonts/pretendard-license.txt',
    'fonts/barlow-condensed-latin-800-italic.woff2', 'fonts/barlow-license.txt',
)
PUBLIC_HEAD = """<html lang="ko" data-demo-only>
<head>
  <meta charset="utf-8">
  <meta http-equiv="Content-Security-Policy" content="default-src 'self'; connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'">
  <meta name="description" content="스트존 ABS의 가상 투구 시연입니다. 공의 궤적과 스트라이크존을 비교하고 판정 기록을 살펴보세요.">"""


def build(target=TARGET):
    target = Path(target)
    allowed = {'index.html', '.nojekyll'} | {f'demo/{name}' for name in ASSETS}
    for item in target.rglob('*'):
        if item.is_symlink() or (item.is_file() and item.relative_to(target).as_posix() not in allowed):
            raise ValueError(f'Unexpected path in release directory: {item}')

    page = (UI / 'demo.html').read_text(encoding='utf-8')
    header = '<html lang="ko">\n<head>\n  <meta charset="utf-8">'
    local_style = '  <link rel="stylesheet" href="./demo/calibration.css">\n'
    if page.count(header) != 1 or page.count(local_style) != 1:
        raise ValueError('Check public entry point against server/ui/demo.html')
    page = page.replace(header, PUBLIC_HEAD).replace(local_style, '')
    page = page.replace('실시간 판정', '투구 시연').replace('ABS · 투구 판정', 'ABS · 투구 판정 시연')
    for name in ASSETS:
        dest = target / 'demo' / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(UI / 'demo' / name, dest)
    (target / '.nojekyll').write_bytes(b'')
    (target / 'index.html').write_text(page, encoding='utf-8', newline='\n')
    return target


if __name__ == '__main__':
    print(build())
