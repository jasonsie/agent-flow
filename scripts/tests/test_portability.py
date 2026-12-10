"""The repo's shipped sources name no machine's paths: they run on any Mac or cloud VM."""
import re
import unittest

from support import ROOT

MACHINE_PATH = re.compile(rb'/Users/[A-Za-z]|/opt/homebrew|/usr/local/Cellar')
FOLDERS = ('bin', 'config', 'features', 'lib', 'scripts', 'starter')
FILES = ('install.sh',)
SKIPPED_FOLDERS = {'tests', '__pycache__'}  # tests hold made-up paths


def sources():
    for name in FILES:
        yield name, (ROOT / name).read_bytes()
    for top in FOLDERS:
        for path in sorted((ROOT / top).rglob('*')):
            name = path.relative_to(ROOT)
            if path.is_file() and not SKIPPED_FOLDERS & set(name.parts):
                yield name.as_posix(), path.read_bytes()


class Portability(unittest.TestCase):

    def test_no_source_names_a_machine_specific_path(self):
        found = dict(sources())
        for name in ('scripts/cloud/setup.sh', 'install.sh', 'bin/pack.js', 'starter/config.json'):
            self.assertIn(name, found, 'the scan reaches what ships')
        self.assertEqual([], [name for name, data in found.items() if b'\0' not in data and MACHINE_PATH.search(data)])


if __name__ == '__main__':
    unittest.main()
