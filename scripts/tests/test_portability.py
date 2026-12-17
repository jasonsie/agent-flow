"""The repo's shipped sources name no machine's paths: they run on any Mac or cloud VM."""
import re
import unittest

from support import ROOT

MACHINE_PATH = re.compile(rb'/Users/[A-Za-z]|/opt/homebrew|/usr/local/Cellar')
FOLDERS = ('bin', 'extensions', 'features', 'lib', 'scripts', 'skills')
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
        for name in ('bin/agent-flow', 'extensions/hooks.ts', 'skills/approve/SKILL.md'):
            self.assertIn(name, found, 'the scan reaches what ships')
        self.assertEqual([], [name for name, data in found.items() if b'\0' not in data and MACHINE_PATH.search(data)])


if __name__ == '__main__':
    unittest.main()
