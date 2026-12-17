#!/usr/bin/env python3
"""write_hooks: write each CLI's hook file from what the features want (their feature.json, lib/features.py).

  write_hooks.py [--check]    write the files; --check writes nothing and exits 1 when one is out of date

Every CLI reaches the features through one door, `agent-flow hook <kind> --cli <cli>` (lib/door.py), which runs
every feature that wants the event. A hook file holds one entry per event some feature wants in that CLI:
  matcher   the union of the features' tools for that event, or none when one wants every call
  timeout   the door's time for that event in that CLI (scripts/agent_hooks.py TIMEOUTS), within the CLI's cap,
            never a feature's budget
  command   the door, `|| true`: a missing command or bad arguments exit 127 or 2, which the CLIs act on (the error
            goes to the model; at Stop it keeps the turn going). All run it in a shell.

  hooks/claude.json   Claude Code, named by .claude-plugin/plugin.json. The command is the plugin's own.
  hooks.json          Antigravity, read from the plugin's root, which is also the folder its commands run in.
  hooks/codex.json    Codex, for ~/.codex/hooks.json: agent-setup merges it there. Codex ties its trust in a plugin's
                      hooks to the plugin's version, so each update would switch them off until the person trusts them
                      again. A hook in its own file is trusted by the hash of its entry, so the entry names the fixed
                      link ~/.local/bin/agent-flow and changes only when the events or tools do.
There is no hooks/hooks.json: Claude Code would load it beside its own file and run every hook twice.
Pi has no hook file: extensions/hooks.ts sends each event to the door.
Python 3.11+, stdlib only.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'lib'))
import features as declared  # noqa: E402  (feature.json, found by folder; it puts scripts/ on the path)
import agent_hooks  # noqa: E402  (the CLIs' hook formats)

TOOL_EVENTS = ('PreToolUse', 'PostToolUse')  # Antigravity: these take matcher groups, the rest bare handlers
NAME = 'agent-flow'  # Antigravity: the named entry that holds the events
# {cli: (the file, the command that runs the door there)}
FILES = {'claude': ('hooks/claude.json', '"${CLAUDE_PLUGIN_ROOT}/bin/agent-flow"'),
         'codex': ('hooks/codex.json', '~/.local/bin/agent-flow'),
         'agy': ('hooks.json', 'bash ./bin/agent-flow')}  # its Marketplace bundles drop the run bit outside scripts/


def entries(cli, features):
    """((native event, kind, matcher, timeout), ...) for `cli`: one per kind a feature wants there. No entry when
    none of the tools wanted has a matcher in this CLI, not one for every tool."""
    found = []
    for kind in agent_hooks.KINDS[cli]:
        tools = [feature.tools(cli, kind) for feature in features if kind in feature.wants.get(cli, {})]
        if not tools:
            continue
        matcher = None
        if all(tool is not None for tool in tools):
            union = set().union(*tools)
            matcher = '|'.join(m for action, m in agent_hooks.MATCHERS[cli].items() if action in union)
            if not matcher:
                continue
        found.append((agent_hooks.NATIVE[kind], kind, matcher, agent_hooks.timeout(cli, kind)))
    return tuple(found)


def hooks(cli, features):
    """The content of the hook file of `cli`."""
    events = {}
    for event, kind, matcher, timeout in entries(cli, features):
        handler = {'type': 'command', 'command': f'{FILES[cli][1]} hook {kind} --cli {cli} || true', 'timeout': timeout}
        group = {'matcher': matcher, 'hooks': [handler]} if matcher else {'hooks': [handler]}
        events[event] = [handler if cli == 'agy' and event not in TOOL_EVENTS else group]
    return {NAME: events} if cli == 'agy' else {'hooks': events}


def files(features):
    """{path in the repo: text} of every hook file."""
    return {name: json.dumps(hooks(cli, features), indent=2) + '\n' for cli, (name, _) in FILES.items()}


def main(argv=None, root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--check', action='store_true', help='write nothing; exit 1 when a file is out of date')
    check = parser.parse_args(argv).check
    wanted = files(declared.find(root))
    stale = [name for name, text in wanted.items() if not (root / name).is_file() or (root / name).read_text() != text]
    for name in stale:
        print(f'{name}: {"out of date; run scripts/write_hooks.py" if check else "written"}')
        if not check:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(wanted[name])
    return 1 if check and stale else 0


if __name__ == '__main__':
    sys.exit(main())
