"""python_link: link the Python running this at argv[1], for the hooks, and print the one to use.

bin/agent-flow starts it, from the home folder, when the link is missing. A hook runs on every tool call, and the
python3 a session's folder resolves to may be a pyenv shim: slow, and picking a project's own older Python.
Prints nothing and exits 1 when this Python will not do: older than 3.11, or a shim. A link that cannot be written
still prints the Python, so the call goes on. The file loads on the system's 3.9, which has to be able to refuse.
"""
import os
from pathlib import Path
import sys


def target():
    """The path to link: the one Python reports, since resolving it can name a folder an upgrade deletes (Homebrew's
    Cellar). A venv's goes with the venv, so there it is the base's."""
    if not sys.executable or sys.prefix == sys.base_prefix:
        return sys.executable
    base = Path(sys.base_prefix, 'bin', 'python%d.%d' % sys.version_info[:2])
    return str(base) if os.access(str(base), os.X_OK) else os.path.realpath(sys.executable)


def usable(python, version=sys.version_info):
    return bool(python) and version >= (3, 11) and not any(
        'shims' in Path(each).parts for each in (python, os.path.realpath(python)))


def link(path, python):
    """Put the link in place in one rename, since two hooks may do this at once. A file that is no link stays."""
    path = Path(path)
    if path.exists() and not path.is_symlink():
        return
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    made = path.with_name('%s.%d' % (path.name, os.getpid()))
    made.symlink_to(python)
    os.replace(str(made), str(path))


def main(argv):
    python = target()
    if not usable(python):
        return 1
    print(python)
    try:
        link(argv[0], python)
    except OSError:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
