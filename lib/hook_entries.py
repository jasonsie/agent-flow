"""The door's entries in a CLI's hook file: which events and tools, and how each shape of file takes them.

Every CLI reaches the features through one door, `ai-dotfiles hook <kind> --cli <cli>` (lib/door.py), which
runs every feature that wants the event. Each feature says what it wants in its feature.json (lib/features.py);
a CLI with a hook file gets one entry per event a chosen feature wants there (lib/installer/core.py writes them):
  matcher   the union of the features' tools for that event, or none when one wants every call
  timeout   the door's time for that event in that CLI (scripts/agent_hooks.py TIMEOUTS), within the CLI's cap,
            never a feature's budget: a budget changes no entry
  command   ~/.local/bin/ai-dotfiles hook <kind> --cli <cli> || true, which names no file in the repo: a feature
            that moves changes no entry. `|| true`: a missing command or bad arguments exit 127 or 2, which the
            CLIs act on (the error goes to the model; at Stop it keeps the turn going). All run it in a shell.
Codex trusts a hook by the hash of its entry and runs no new or changed one until the person approves it in
/hooks, so it asks again only when the events or tools the door listens to change.
  Claude Code   ~/.claude/settings.json      "hooks": event -> [{matcher, hooks: [handler]}]
  Codex         ~/.codex/hooks.json          the same shape
  Antigravity   ~/.gemini/config/hooks.json  a named entry per event (ai-dotfiles-hook-pre)
Pi has no hook file: the installer links scripts/agent_hooks.ts as its extension, which sends each event to the
door.

An entry counts as ours when its command runs the door; anything else in its place is refused. An event no
feature wants any more loses its entry. Hooks written before the door (each feature's own entries, found by its
script's path; the door's group takes the place of the first) and daily-log's Stop nudge are taken out wherever
they are found.
"""
from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import agent_hooks  # noqa: E402  (the CLIs' hook formats)
import adapters  # noqa: E402  (what differs between the CLIs)

TOOL_EVENTS = ('PreToolUse', 'PostToolUse')  # Antigravity: these take matcher groups, the rest bare handlers
DOOR = '~/.local/bin/ai-dotfiles'  # where the installer links scripts/ai-dotfiles
MARK = f'{DOOR} hook '  # how an entry of ours is known
# Retired, wherever found: each feature's own entries from before the door (November 2026), and the
# daily-log Stop nudge (PostToolUse + Stop in every CLI), replaced by the daily pass that month.
RETIRED_MARKS = ('skills/daily-log/scripts/daily_log.py', 'skills/worktree-guard/scripts/worktree_guard.py',
                 'skills/small-commits/scripts/small_commits.py', 'skills/herdr-title/scripts/herdr_title.py')
OURS = (MARK, *RETIRED_MARKS)


def entries(cli, chosen):
    """((native event, kind, matcher, timeout), ...) for `cli`: one per kind a chosen feature wants
    there. No entry when none of the tools wanted has a matcher in this CLI, not one for every tool;
    none at all for a CLI without a hook file (Pi's extension asks the door itself)."""
    if cli not in agent_hooks.HOOK_FILE_CLIS:
        return ()
    found = []
    for kind in agent_hooks.KINDS[cli]:
        tools = [feature.tools(cli, kind) for feature in chosen if kind in feature.wants.get(cli, {})]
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


def handler(cli, kind, timeout):
    return {'type': 'command', 'command': f'{MARK}{kind} --cli {cli} || true', 'timeout': timeout}


def group(handlers, matcher):
    """A matcher group; Stop and the like take no matcher, so the key is left out."""
    return {'matcher': matcher, 'hooks': handlers} if matcher else {'hooks': handlers}


def is_ours(entry, marks=OURS):
    return isinstance(entry, dict) and any(mark in str(entry.get('command', '')) for mark in marks)


def holds_ours(item, marks=OURS):
    inner = item.get('hooks') if isinstance(item, dict) else None
    return isinstance(inner, list) and any(is_ours(h, marks) for h in inner)


def strip_ours(groups, marks=OURS):
    """(groups without our handlers, where the first group that held one stood, or None).
    A foreign handler that shares a group with ours stays, in a group of its own."""
    kept, at = [], None
    for item in groups:
        if not holds_ours(item, marks):
            kept.append(item)
            continue
        if at is None:
            at = len(kept)
        rest = [h for h in item['hooks'] if not is_ours(h, marks)]
        if rest:
            kept.append({**item, 'hooks': rest})
    return kept, at


def hook_table(data):
    hooks = data.setdefault('hooks', {})
    if not isinstance(hooks, dict):
        raise ValueError('"hooks" is not an object')
    return hooks


def merge_events(data, cli, wanted):
    """Claude Code and Codex: event -> [{matcher, hooks: [handler]}]. The door's group takes the
    place of the first one that held ours (the door's, or a retired entry's), or is appended; every
    other group and handler stays."""
    if not wanted:
        return
    hooks = hook_table(data)
    for event, kind, matcher, timeout in wanted:
        groups = hooks.get(event)
        if groups is None:
            groups = []
        if not isinstance(groups, list):
            raise ValueError(f'"hooks.{event}" is not a list')
        kept, at = strip_ours(groups)
        kept.insert(len(kept) if at is None else at, group([handler(cli, kind, timeout)], matcher))
        hooks[event] = kept


def named_handlers(entry):
    """Every handler in a named entry, under any event, whether in a matcher group or bare."""
    found = []
    for value in entry.values():
        if isinstance(value, list):
            for item in value:
                inner = item.get('hooks') if isinstance(item, dict) else None
                found.extend(inner if isinstance(inner, list) else [item])
    return found


def check_named_entry(data, name, marks=(MARK,)):
    current = data.get(name)
    if current is not None:
        handlers = named_handlers(current) if isinstance(current, dict) else []
        if not handlers or not all(is_ours(h, marks) for h in handlers):
            raise ValueError(f'Not created by this script; refusing to replace hook entry {name!r}')


def merge_named(data, cli, wanted):
    """Named top-level entries, one event each (the adapter's `hook_shape`; Antigravity's): the entry
    is named by the adapter's prefix and the kind; keys that are not lists (its `enabled` switch) are kept."""
    for event, kind, matcher, timeout in wanted:
        name = adapters.get(cli).hook_entry_prefix + kind
        check_named_entry(data, name)
        door = handler(cli, kind, timeout)
        kept = {key: value for key, value in (data.get(name) or {}).items() if not isinstance(value, list)}
        data[name] = {**kept, event: [group([door], matcher)] if event in TOOL_EVENTS else [door]}


def drop_emptied(data, hooks, changed):
    if changed and not hooks:
        del data['hooks']


def retire_named(data, cli, wanted):
    """In a file of named entries: the door's entries for kinds not wanted and the retired names (left
    alone when a hand-made entry took the name)."""
    adapter = adapters.get(cli)
    keep = {adapter.hook_entry_prefix + kind for _, kind, _, _ in wanted}
    for name in [name for name in data if name.startswith(adapter.hook_entry_prefix) and name not in keep]:
        check_named_entry(data, name)
        del data[name]
    for name in adapter.retired_hook_entries:
        entry = data.get(name)
        handlers = named_handlers(entry) if isinstance(entry, dict) else []
        if handlers and all(is_ours(h, RETIRED_MARKS) for h in handlers):
            del data[name]


def retire_events(data, cli, wanted):
    """In an events map: retired hooks in every event and the door's in each event not wanted."""
    hooks = data.get('hooks')
    if hooks is None:
        return
    if not isinstance(hooks, dict):
        raise ValueError('"hooks" is not an object')
    keep = {event for event, _, _, _ in wanted}
    changed = False
    for event in list(hooks):
        groups = hooks[event]
        if not isinstance(groups, list):
            continue
        kept, _ = strip_ours(groups, RETIRED_MARKS if event in keep else OURS)
        if kept == groups:
            continue
        changed = True
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    drop_emptied(data, hooks, changed)


# The merge and the retire of each shape of hook file, by the adapter's `hook_shape`.
MERGE = {'events': merge_events, 'named': merge_named}
RETIRE = {'events': retire_events, 'named': retire_named}


def approval(cli):
    """What to tell the person once the CLI's hook file changed, when it asks to approve hooks; None otherwise."""
    return adapters.get(cli).hooks_approval


def place(data, cli, wanted):
    """The door's `wanted` entries merged into a CLI's hook file (its parsed `data`), and ours not wanted taken out."""
    MERGE[adapters.get(cli).hook_shape](data, cli, wanted)
    retire(data, cli, wanted)


def retire(data, cli, wanted=()):
    """Take out what is ours and not `wanted`, wherever it stands in the CLI's hook file."""
    RETIRE[adapters.get(cli).hook_shape](data, cli, wanted)
