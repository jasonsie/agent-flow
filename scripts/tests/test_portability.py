"""The repo's sources name no machine's paths: config/, lib/ and scripts/ run on any Mac or cloud VM."""
import re
import unittest

from support import ROOT

MACHINE_PATH = re.compile(rb'/Users/[A-Za-z]|/opt/homebrew|/usr/local/Cellar')
FOLDERS = ('config', 'lib', 'scripts')
SKIPPED_FOLDERS = {'tests', '__pycache__'}  # tests hold made-up paths


def sources():
    for top in FOLDERS:
        for path in sorted((ROOT / top).rglob('*')):
            name = path.relative_to(ROOT)
            if path.is_file() and not SKIPPED_FOLDERS & set(name.parts):
                yield name.as_posix(), path.read_bytes()


class Portability(unittest.TestCase):

    def test_no_source_names_a_machine_specific_path(self):
        found = dict(sources())
        self.assertIn('scripts/cloud/setup.sh', found, 'the scan reaches nested folders')
        self.assertEqual([], [name for name, data in found.items() if b'\0' not in data and MACHINE_PATH.search(data)])


if __name__ == '__main__':
    unittest.main()
