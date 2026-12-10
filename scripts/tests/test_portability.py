"""The repo's sources name no machine's paths: config/, lib/ and scripts/ run on any Mac or cloud VM."""
import re
import unittest

from support import ROOT

MACHINE_PATH = re.compile(rb'/Users/[A-Za-z]|/opt/homebrew|/usr/local/Cellar')
FOLDERS = ('config', 'lib', 'scripts')
# Tests hold made-up paths; healthcheck.sh holds the pattern itself and goes with the old installer (#214).
SKIPPED_FOLDERS, SKIPPED_FILES = {'tests', '__pycache__'}, {'scripts/healthcheck.sh'}


def sources():
    for top in FOLDERS:
        for path in sorted((ROOT / top).rglob('*')):
            name = path.relative_to(ROOT)
            if path.is_file() and not SKIPPED_FOLDERS & set(name.parts) and name.as_posix() not in SKIPPED_FILES:
                yield name.as_posix(), path.read_bytes()


class Portability(unittest.TestCase):

    def test_no_source_names_a_machine_specific_path(self):
        found = dict(sources())
        self.assertIn('scripts/cloud/setup.sh', found, 'the scan reaches nested folders')
        self.assertEqual([], [name for name, data in found.items() if b'\0' not in data and MACHINE_PATH.search(data)])


if __name__ == '__main__':
    unittest.main()
