#!/usr/bin/env python3
"""worktree-flow: toggle a repo's worktree flow, once the person says yes.

  worktree_flow.py [--repo DIR]   ask "Turn the worktree flow on|off in <repo>?"; on yes, flip it

The flow switch is worktree-guard's: the local git config `worktree-guard.flow`, `true` when on,
unset when off (a repo starts off). An agent runs this when the person invokes /worktree-flow;
the answer is the person's yes, which no agent and no prompt the person did not type can give.
macOS asks in a dialog. Elsewhere (Linux, WSL) it asks at the controlling terminal, /dev/tty and
never stdin, and a yes is the 4-digit code shown there, so that input prepared before the question
cannot be one. No, no answer, or nowhere to ask: nothing changes, exit 1 with the reason.
Python 3.11+, stdlib only.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import secrets
import select
import shlex
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'worktree-guard' / 'scripts'))
import worktree_guard as guard  # noqa: E402  (the flow switch: its key, its reading, the repo's main checkout)

WAIT = 60  # seconds the question stays up before it gives up (a no); under Claude Code's 2-minute shell default
TTY = '/dev/tty'


def ask(question, platform=sys.platform, tty=TTY):
    """True on the person's yes; False on no or no answer; None when there is nowhere to ask."""
    return ask_dialog(question) if platform == 'darwin' else ask_terminal(question, tty)


def ask_terminal(question, tty):
    import termios  # not on Windows, where the guard's other commands still import fine
    try:
        terminal = os.open(tty, os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return None  # no controlling terminal: an agent's detached shell, cron, CI
    try:
        if os.tcgetpgrp(terminal) != os.getpgrp():
            return None  # a background job would be stopped by the read, not answered
        code = f'{secrets.randbelow(10000):04d}'
        termios.tcflush(terminal, termios.TCIFLUSH)  # what was typed ahead answers nothing
        os.write(terminal, f'worktree-flow: {question}\nType {code} to say yes (anything else is no): '.encode())
        if not select.select([terminal], [], [], WAIT)[0]:
            return False
        return os.read(terminal, 1024).decode(errors='replace').strip() == code
    except KeyboardInterrupt:
        return False
    except (OSError, termios.error):
        return None
    finally:
        os.close(terminal)


def ask_dialog(question):
    script = (f'display dialog {applescript(question)} with title "worktree-flow" '
              f'buttons {{"Cancel", "OK"}} default button "Cancel" cancel button "Cancel" giving up after {WAIT}')
    try:
        run = subprocess.run(['osascript', '-e', script], capture_output=True, text=True, timeout=WAIT + 15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if run.returncode:
        return False if '-128' in run.stderr else None  # -128: the person clicked Cancel
    return 'button returned:OK' in run.stdout and 'gave up:true' not in run.stdout


def applescript(text):
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"'


def main(argv=None, platform=sys.platform, tty=TTY):
    parser = argparse.ArgumentParser(prog='worktree_flow.py', description="toggle the repo's worktree flow, after the person's yes")
    parser.add_argument('--repo', help='a folder in the repository (default: here)')
    args = parser.parse_args(argv)
    main_checkout = guard.repo_main(args.repo)
    turn = 'off' if guard.flow_on(main_checkout) else 'on'
    answer = ask(f'Turn the worktree flow {turn} in {main_checkout.name}?', platform, tty)
    if not answer:
        if answer is False:
            why = 'the person said no'
        elif platform == 'darwin':
            why = 'no dialog could open (no GUI?)'
        else:
            command = shlex.join(['python3', str(Path(__file__).resolve()), '--repo', str(main_checkout)])
            why = f'no terminal to ask at (the person runs `{command}` in a terminal of their own)'
        print(f'worktree-flow: unchanged, {why}: flow stays {"on" if turn == "off" else "off"} '
              f'in {main_checkout}', file=sys.stderr)
        return 1
    if turn == 'on':
        guard.git(main_checkout, 'config', '--local', guard.FLOW_KEY, 'true')
    else:
        guard.git(main_checkout, 'config', '--local', '--unset', guard.FLOW_KEY, check=False)
    print(f'worktree-flow: flow: {turn} in {main_checkout}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
