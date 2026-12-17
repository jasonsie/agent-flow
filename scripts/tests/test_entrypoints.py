"""bin/agent-flow, run through a link such as ~/.local/bin/agent-flow, and the Python it runs the hooks with."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from support import ROOT

sys.path.insert(0, str(ROOT / 'lib'))
import python_link  # noqa: E402


class WrapperTest(unittest.TestCase):
    def test_wrapper_dispatches_through_its_link(self):
        with tempfile.TemporaryDirectory(prefix='entrypoints 空間 ') as folder:
            home = Path(folder).resolve()
            command = home / '.local/bin/agent-flow'
            command.parent.mkdir(parents=True)
            command.symlink_to(ROOT / 'bin/agent-flow')
            env = {**os.environ, 'HOME': str(home), 'PATH': '/usr/bin:/bin', 'PYTHON': sys.executable}

            def run(*words):
                return subprocess.run([str(command), *words], env=env, capture_output=True, text=True)

            for words in ((), ('--help',)):
                self.assertIn('agent-flow statusline', run(*words).stdout, words)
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


class PythonLinkTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='python link 空間 ')
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.link = self.home / '.local/state/agent-flow/python3'
        self.bin = self.home / 'bin'
        self.bin.mkdir()

    def python(self, name, body=None):
        """A `name` on PATH: this Python, or a script with `body`."""
        path = self.bin / name
        path.write_text('#!/bin/sh\n' + (body or f'exec "{sys.executable}" "$@"') + '\n')
        path.chmod(0o755)

    def run_command(self, *words):
        env = {'HOME': str(self.home), 'PATH': f'{self.bin}:/usr/bin:/bin'}
        return subprocess.run([str(ROOT / 'bin/agent-flow'), *words], env=env, capture_output=True, text=True, input='{}')

    def hook(self):
        done = self.run_command('hook', 'stop', '--cli', 'codex')
        self.assertEqual((done.returncode, done.stdout), (0, '{}\n'), done.stderr)

    def test_the_first_hook_links_its_python_and_the_next_uses_the_link(self):
        self.python('python3')
        self.hook()
        self.assertTrue(self.link.is_symlink())
        self.assertTrue(os.path.samefile(self.link, sys.executable))
        self.python('python3', 'exit 9')  # a session folder's own python3 is not asked again
        self.hook()

    def test_a_link_whose_python_is_gone_is_made_again(self):
        self.python('python3')
        self.link.parent.mkdir(parents=True)
        self.link.symlink_to(self.home / 'upgraded-away')
        self.hook()
        self.assertTrue(os.path.samefile(self.link, sys.executable))

    def test_an_unfit_python3_is_passed_over_for_a_named_version(self):
        for name in ('python3', 'python3.14', 'python3.13'):  # the newer ones too: /usr/bin may hold a fit one
            self.python(name, 'exit 1')
        self.python('python3.12')
        self.hook()
        self.assertTrue(os.path.samefile(self.link, sys.executable))

    def test_a_file_that_is_no_link_stays_and_the_hook_still_runs(self):
        self.python('python3')
        self.link.parent.mkdir(parents=True)
        self.link.write_text('mine')
        self.hook()
        self.assertEqual(self.link.read_text(), 'mine')

    def test_other_commands_make_no_link(self):
        self.python('python3')
        self.assertEqual(self.run_command('--help').returncode, 0)
        self.assertFalse(self.link.exists())

    def test_the_first_hook_still_reads_its_event(self):
        self.python('python3')
        env = {'HOME': str(self.home), 'PATH': f'{self.bin}:/usr/bin:/bin'}
        subprocess.run(['git', 'init', '-q', str(self.home / 'repo')], check=True)
        event = {'session_id': 's', 'cwd': str(self.home / 'repo'), 'tool_name': 'Bash',
                 'tool_input': {'command': 'git commit --allow-empty -m bad'}}
        done = subprocess.run([str(ROOT / 'bin/agent-flow'), 'hook', 'pre', '--cli', 'claude'], env=env,
                              input=json.dumps(event), capture_output=True, text=True)
        self.assertIn('small-commits blocked this commit', done.stdout, done.stderr)
        self.assertTrue(self.link.is_symlink())

    def test_a_state_folder_that_cannot_be_written_stops_no_hook(self):
        self.python('python3')
        (self.home / '.local').mkdir(mode=0o500)
        self.addCleanup((self.home / '.local').chmod, 0o700)
        self.hook()

    def target(self, executable, prefix, base):
        with patch.multiple(sys, executable=str(executable), prefix=str(prefix), base_prefix=str(base)):
            return python_link.target()

    def test_the_path_python_reports_is_linked_not_the_versioned_folder_behind_it(self):
        cellar = self.home / 'Cellar/3.12.8/bin/python3.12'
        cellar.parent.mkdir(parents=True)
        cellar.touch()
        stable = self.home / 'opt'
        stable.symlink_to(self.home / 'Cellar/3.12.8')
        self.assertEqual(self.target(stable / 'bin/python3.12', stable, stable), str(stable / 'bin/python3.12'))

    def test_a_venv_links_its_base_python_else_the_resolved_one(self):
        base, venv = self.home / 'base', self.home / 'venv'
        real = base / 'bin' / ('python%d.%d' % sys.version_info[:2])
        real.parent.mkdir(parents=True)
        real.touch(mode=0o755)
        (venv / 'bin').mkdir(parents=True)
        (venv / 'bin/python3').symlink_to(real)
        self.assertEqual(self.target(venv / 'bin/python3', venv, base), str(real))
        self.assertEqual(self.target(venv / 'bin/python3', venv, self.home / 'gone'), str(real))

    def test_an_old_python_or_a_shim_will_not_do(self):
        self.assertFalse(python_link.usable('/usr/bin/python3', (3, 9, 6)))
        self.assertFalse(python_link.usable('/home/x/.pyenv/shims/python3', (3, 12, 1)))
        self.assertTrue(python_link.usable('/usr/bin/python3', (3, 11, 0)))


if __name__ == '__main__':
    unittest.main()
