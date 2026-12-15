"""Check the static export independently of a GitHub account or a phone."""

from pathlib import Path
import re
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from build_demo_pages import UI, build


class DemoPagesTests(unittest.TestCase):
    def test_project_paths_and_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = build(Path(tmp) / 'strikezone-abs-mobile')
            page = (out / 'index.html').read_text(encoding='utf-8')
            self.assertIn('data-demo-only', page)
            self.assertIn("connect-src 'none'", page)
            self.assertNotIn('calibration.css', page)
            self.assertTrue((out / '.nojekyll').is_file())
            for path in re.findall(r'(?:href|src)="([^"#]+)"', page):
                self.assertTrue(path.startswith('./demo/'), path)
                self.assertTrue((out / path).is_file(), path)
            for script in (out / 'demo').glob('*.js'):
                for path in re.findall(r"from '([^']+)'", script.read_text(encoding='utf-8')):
                    self.assertTrue((script.parent / path).is_file(), path)
            self.assertFalse((out / 'demo/api.js').exists())
            self.assertFalse((out / 'demo/calibration.js').exists())
            for name in ('strike.wav', 'ball.wav', 'unknown.wav'):
                path = Path('demo/umpire') / name
                self.assertEqual((out / path).read_bytes(), (UI / path).read_bytes())

    def test_extra_files_never_carry_over(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = build(Path(tmp) / 'site')
            build(out)
            extra = out / 'private.mp4'
            extra.write_bytes(b'private')
            with self.assertRaises(ValueError):
                build(out)
            self.assertEqual(extra.read_bytes(), b'private')
