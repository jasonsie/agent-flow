"""worktree-flow: `/worktree-flow` toggles a repo's worktree flow once the person says yes
(in a dialog on macOS, at the terminal elsewhere)."""
from contextlib import redirect_stderr, redirect_stdout, suppress
import importlib.util
import io
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from support import ROOT

SCRIPT = ROOT / 'features/worktree-guard/worktree-flow/scripts/worktree_flow.py'
SPEC = importlib.util.spec_from_file_location('worktree_flow', SCRIPT)
assert SPEC is not None and SPEC.loader is not None
flow = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(flow)


def git(cwd, *args):
    return subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, text=True)


class ToggleTest(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp()).resolve() / 'zkfy'
        self.repo.mkdir()
        git(self.repo, 'init', '-q', '-b', 'main')
        self.asked = []

    def toggle(self, answer, repo=None):
        """Run the skill's script with the dialog answering `answer`; (status, output)."""
        def ask(question, *seams):
            self.asked.append(question)
            return answer
        out = io.StringIO()
        with patch.object(flow, 'ask', ask), redirect_stdout(out), redirect_stderr(out):
            status = flow.main(['--repo', str(repo or self.repo)], platform='darwin')
        return status, out.getvalue()

    def flow_setting(self):
        return git(self.repo, 'config', '--local', '--get', 'worktree-guard.flow').stdout.strip()

    def test_yes_turns_a_repo_that_is_off_on(self):
        status, output = self.toggle(True)
        self.assertEqual(status, 0)
        self.assertEqual(self.flow_setting(), 'true')
        self.assertEqual(self.asked, ['Turn the worktree flow on in zkfy?'])
        self.assertIn('flow: on', output)

    def test_yes_turns_a_repo_that_is_on_off(self):
        git(self.repo, 'config', '--local', 'worktree-guard.flow', 'true')
        status, output = self.toggle(True)
        self.assertEqual(status, 0)
        self.assertEqual(self.flow_setting(), '')
        self.assertEqual(self.asked, ['Turn the worktree flow off in zkfy?'])
        self.assertIn('flow: off', output)

    def test_cancel_or_no_answer_changes_nothing(self):
        for setting in (None, 'true'):
            if setting:
                git(self.repo, 'config', '--local', 'worktree-guard.flow', setting)
            status, output = self.toggle(False)
            self.assertEqual(status, 1)
            self.assertEqual(self.flow_setting(), setting or '')
            self.assertIn('unchanged, the person said no', output)

    def test_no_dialog_changes_nothing_and_says_why(self):
        status, output = self.toggle(None)
        self.assertEqual(status, 1)
        self.assertEqual(self.flow_setting(), '')
        self.assertIn('no dialog could open', output)

    def test_a_linked_worktree_switches_its_whole_repo(self):
        (self.repo / 'f.txt').write_text('x\n')
        git(self.repo, 'add', '.')
        git(self.repo, '-c', 'user.email=t@example.com', '-c', 'user.name=T', 'commit', '-q', '-m', 'init')
        linked = self.repo / '.claude/worktrees/fix-x'
        git(self.repo, 'worktree', 'add', '-q', '--detach', str(linked))
        self.assertEqual(self.toggle(True, repo=linked)[0], 0)
        self.assertEqual(self.flow_setting(), 'true')
        self.assertEqual(self.asked, ['Turn the worktree flow on in zkfy?'])

    def set_in_place(self, answer, globs):
        def ask(question, *seams):
            self.asked.append(question)
            return answer
        out = io.StringIO()
        with patch.object(flow, 'ask', ask), redirect_stdout(out), redirect_stderr(out):
            status = flow.main(['--repo', str(self.repo), '--in-place', globs], platform='darwin')
        return status, out.getvalue()

    def in_place_setting(self):
        return git(self.repo, 'config', '--local', '--get-all', 'worktree-guard.inPlace').stdout.strip()

    def test_in_place_paths_are_set_replaced_and_cleared_on_yes_only(self):
        self.assertEqual(self.set_in_place(False, '111.cs/*')[0], 1)
        self.assertEqual(self.in_place_setting(), '')
        status, output = self.set_in_place(True, '111.cs/* 222.web/*')
        self.assertEqual(status, 0)
        self.assertEqual(self.in_place_setting(), '111.cs/* 222.web/*')
        self.assertIn('in-place: 111.cs/* 222.web/*', output)
        self.assertEqual(self.set_in_place(True, 'notes/*')[0], 0)
        self.assertEqual(self.in_place_setting(), 'notes/*')
        self.assertEqual(self.set_in_place(True, '')[0], 0)
        self.assertEqual(self.in_place_setting(), '')
        self.assertEqual(self.asked, ['Let agents edit 111.cs/* in place in zkfy?',
                                      'Let agents edit 111.cs/* 222.web/* in place in zkfy?',
                                      'Let agents edit notes/* in place in zkfy?',
                                      'Stop agents editing any file in place in zkfy?'])
        self.assertEqual(git(self.repo, 'config', '--local', '--get', 'worktree-guard.flow').stdout.strip(), '')

    def test_outside_a_repository_says_so(self):
        outside = Path(tempfile.mkdtemp())
        with self.assertRaises(SystemExit):
            self.toggle(True, repo=outside)
        self.assertEqual(self.asked, [])


# The script run as on Linux, in a session of its own; given a terminal's path, that terminal becomes its own.
LINUX = '''
import fcntl, importlib.util, os, sys, termios
if sys.argv[3]:
    fcntl.ioctl(os.open(sys.argv[3], os.O_RDWR), termios.TIOCSCTTY, 0)
spec = importlib.util.spec_from_file_location('worktree_flow', sys.argv[1])
flow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(flow)
flow.WAIT = float(sys.argv[4])
sys.exit(flow.main(['--repo', sys.argv[2]], platform='linux'))
'''


class TerminalTest(unittest.TestCase):
    """On Linux the question is asked at the controlling terminal (/dev/tty), and only answered there."""

    def setUp(self):
        self.repo = Path(tempfile.mkdtemp()).resolve() / 'zkfy'
        self.repo.mkdir()
        git(self.repo, 'init', '-q', '-b', 'main')

    def flow_setting(self):
        return git(self.repo, 'config', '--local', '--get', 'worktree-guard.flow').stdout.strip()

    def start(self, terminal='', wait=20):
        child = subprocess.Popen([sys.executable, '-c', LINUX, str(SCRIPT), str(self.repo), terminal, str(wait)],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, start_new_session=True)
        self.addCleanup(child.kill)
        return child

    def at_a_terminal(self, answer, stdin='', wait=20):
        """Run with a pseudo-terminal; the person types answer(code) there. (status, output, what was shown)."""
        person, terminal = os.openpty()
        self.addCleanup(os.close, person)
        self.addCleanup(os.close, terminal)
        child = self.start(os.ttyname(terminal), wait)
        child.stdin.write(stdin)
        child.stdin.flush()
        shown, deadline = '', time.monotonic() + 20
        while not (asked := re.search(r'Type (\d{4}) .*: ', shown)):
            self.assertLess(time.monotonic(), deadline, f'no question was shown: {shown!r}')
            if select.select([person], [], [], 0.1)[0]:
                shown += os.read(person, 1024).decode()
        reply = answer(asked[1])
        if reply is not None:
            os.write(person, f'{reply}\n'.encode())
        while child.poll() is None:  # read on, as a terminal does: macOS holds an exit until the echo is read
            self.assertLess(time.monotonic(), deadline, 'the script did not end')
            if select.select([person], [], [], 0.1)[0]:
                with suppress(OSError):  # Linux may fail the read once the session that had the terminal ends
                    os.read(person, 1024)
        out, err = child.communicate(timeout=30)
        return child.returncode, out + err, shown

    def test_typing_the_code_at_the_terminal_flips_the_switch(self):
        status, output, shown = self.at_a_terminal(lambda code: code)
        self.assertEqual((status, self.flow_setting()), (0, 'true'), output)
        self.assertIn('Turn the worktree flow on in zkfy?', shown)

    def test_any_other_answer_is_a_no(self):
        for reply in ('', 'y', 'yes'):
            status, output, _ = self.at_a_terminal(lambda code: reply)
            self.assertEqual((status, self.flow_setting()), (1, ''), reply)
            self.assertIn('the person said no', output)

    def test_no_answer_in_time_is_a_no(self):
        status, output, _ = self.at_a_terminal(lambda code: None, wait=0.2)
        self.assertEqual((status, self.flow_setting()), (1, ''), output)

    def test_what_is_on_stdin_answers_nothing(self):
        status, _, shown = self.at_a_terminal(lambda code: 'n', stdin=''.join(f'{n:04d}\n' for n in range(10000)))
        self.assertEqual((status, self.flow_setting()), (1, ''), shown)

    def test_with_no_terminal_it_refuses_and_names_the_command_to_run(self):
        child = self.start()
        out, err = child.communicate('y\nyes\n', timeout=30)
        self.assertEqual((child.returncode, self.flow_setting()), (1, ''), out + err)
        self.assertIn('no terminal to ask at', err)
        self.assertIn(f'python3 {SCRIPT} --repo {self.repo}', err)


if __name__ == '__main__':
    unittest.main()
