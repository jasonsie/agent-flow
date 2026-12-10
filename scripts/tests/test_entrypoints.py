"""The ai-dotfiles wrapper, run through a link as the installer places it."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from support import ROOT


class WrapperTest(unittest.TestCase):
    def test_wrapper_dispatches_through_its_link(self):
        with tempfile.TemporaryDirectory(prefix='entrypoints 空間 ') as folder:
            home = Path(folder).resolve()
            command = home / '.local/bin/ai-dotfiles'
            command.parent.mkdir(parents=True)
            command.symlink_to(ROOT / 'scripts/ai-dotfiles')
            env = {**os.environ, 'HOME': str(home), 'PATH': '/usr/bin:/bin', 'PYTHON': sys.executable}

            def run(*words):
                return subprocess.run([str(command), *words], env=env, capture_output=True, text=True)

            for words in ((), ('--help',)):
                self.assertIn('ai-dotfiles statusline', run(*words).stdout, words)
            shown = subprocess.run([str(command), 'statusline'], env=env, capture_output=True, text=True,
                                   input='{"model": {"display_name": "Opus"}, "version": "1", "cwd": "/"}')
            self.assertEqual(shown.returncode, 0, shown.stderr)
            self.assertIn('Opus', shown.stdout)
            bare = {k: v for k, v in env.items() if k not in ('HOME', 'PYTHON')}  # the door falls back to python3
            for one in (env, {**bare, 'PATH': f'{Path(sys.executable).parent}:{bare["PATH"]}'}):
                door = subprocess.run([str(command), 'hook', 'stop', '--cli', 'codex'], env=one, capture_output=True,
                                      text=True, input='{}')  # what the hook entries run
                self.assertEqual((door.returncode, door.stdout), (0, '{}\n'), door.stderr)
            bad = run('bogus')
            self.assertEqual(bad.returncode, 1)
            self.assertIn('Unknown command', bad.stderr)


if __name__ == '__main__':
    unittest.main()
