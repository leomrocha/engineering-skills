"""Check the default configuration file of scripts/package.py."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load_package():
    spec = importlib.util.spec_from_file_location('package_script', ROOT / 'scripts/package.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DefaultConfigTests(unittest.TestCase):
    """Check that option --config defaults to an existing file that git tracks."""

    def test_default_config_is_tracked_file(self):
        default = load_package().DEFAULT_CONFIG
        self.assertTrue(default.is_file(), default)
        name = default.relative_to(ROOT).as_posix()
        tracked = subprocess.run(['git', 'ls-files', '--error-unmatch', name],
                                 cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(tracked.returncode, 0, tracked.stderr)
        manifest = json.loads((ROOT / 'engineering-package.json').read_text())
        self.assertIn(name, manifest['files'])
        config = json.loads(default.read_text())
        self.assertIsInstance(config['projects'], dict)
        self.assertIsInstance(config['collections'], dict)
        run = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/package.py'),
                              'location', 'projects', 'absent'],
                             cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn(f"set projects.absent in {default}", run.stderr)


if __name__ == '__main__':
    unittest.main()
