#!/usr/bin/env python3
"""The status line Claude Code and Antigravity show: the session's JSON on stdin, lines on stdout.

Both CLIs run `ai-dotfiles statusline` (the `statusLine` key config/cli-settings.json enforces)
whenever the session changes and show what it prints. Codex renders the same items itself from
its `tui.status_line` list. Pi draws the same lines natively (scripts/statusline.ts), from the same
facts; both renderers pass the golden cases in scripts/tests/statusline_cases.json. Up to three lines:

  📁 ~/repo  🌿 main ⎇ agent-2  🤖 Fable 5.1 · max · ⚡fast  📟 v2.1.318
  🧠 Context: 93% [=========-]
  ⏳ 23% → 14:00  41% → Thu 08:00  💰 $0.12

Line 1: the folder; the git branch (the short commit when detached) and, inside a linked
worktree, its name, unless the folder already ends in it; the model with its effort when the CLI sends one, "thinking off" and
"⚡fast" only when so; the CLI's version. Line 2: the context window left, from the CLI's own
percentage, "?" before the first reply. Line 3: the rate-limit windows and the cost, each when
the CLI sends it; no line when it sends neither. A window shows how much of it is used and the
local time it resets (with the weekday when that is not today); a window whose reset has passed
is left out, since its figure is stale. Claude's 5-hour and 7-day windows show no label, the
5-hour one first; the spend limit and Antigravity's quota buckets keep their names. The figures
are those of the session's last API response: the CLI re-runs the script on every change in the
session and at each reset time, not on a clock, so a figure can lag what another session has
spent since. The two CLIs name fields differently (Claude: effort.level, cost.total_cost_usd,
rate_limits with resets_at; Antigravity: model.effort, cost.total_usd, quota with reset_time);
each lookup tries both.

Behind a gateway (Magpie) Claude Code is signed in with ANTHROPIC_AUTH_TOKEN, and it sends
rate_limits only for a claude.ai sign-in. When the payload has neither rate_limits nor quota and
ANTHROPIC_BASE_URL is on this machine (127.0.0.1, localhost, ::1), the windows are asked of the
gateway's quotas route, with no key: the account of the provider the model names (`codex/…`),
Claude's for a model with no provider. A group (`auto/…`) takes the account that served its model
in this session, read from the tail of Magpie's request log (~/.config/magpie/usage.jsonl), since
Claude Code's background calls and other sessions also answer; with none there, the one that
answered last. Its "5 hours" and "7 days" show with no label, as Claude's own do; other windows
keep its names. A gateway elsewhere is never asked. The script never fails: on bad input, or a
gateway that does not answer, it prints what it can and exits 0, so a broken payload cannot
blank the line. Runs on any python3 (3.9+).

`statusline limits --json --model <id> --gateway <url> [--session <id>]` prints only the windows, as
{"answered": bool, "windows": [{label, used, resets}]}, for Pi's footer, which renders natively and
asks no gateway itself: its model's base URL stands in for ANTHROPIC_BASE_URL, the account is chosen
the same way, and `answered` is false when no gateway answered, so Pi keeps the windows it shows.
"""
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit
import urllib.request

COLORS = {
    'dir': 117, 'git': 150, 'model': 147, 'detail': 245, 'version': 249,
    'ctx': 158, 'ctx_warn': 215, 'ctx_crit': 203, 'limits': 222, 'cost': 220,
}
RESET = '\033[0m'
WINDOWS = (('five_hour', ''), ('seven_day', ''), ('spend_limit', 'spend'))  # Claude's rate_limits; '' shows no label
GUARD_STATE = 'WORKTREE_GUARD_STATE'  # the worktree guard's state folder: this variable, else the default
GUARD_DEFAULT = '~/.local/state/ai-dotfiles/worktree-guard'
GIT_FACTS = ['rev-parse', '--abbrev-ref', 'HEAD', '--git-dir', '--git-common-dir', '--show-toplevel']
GATEWAY_ENV = 'ANTHROPIC_BASE_URL'  # the gateway Claude Code is sent through
GATEWAY_HOSTS = ('127.0.0.1', 'localhost', '::1')  # the only ones asked: this machine's
GATEWAY_QUOTAS = '/v1/magpie/quotas'  # Magpie's (`magpie quota --help`): each account's windows
GATEWAY_TIMEOUT = 0.3
GATEWAY_LOG = '~/.config/magpie/usage.jsonl'  # Magpie's request log: each request's session, model, provider and status
GATEWAY_LOG_TAIL = 262_144  # the bytes read from its end: a few hundred requests
GATEWAY_GROUPS = ('auto', 'group')  # Magpie's routing-group prefixes; any other prefix names a provider
PLAIN_WINDOWS = ('5 hours', '7 days')  # the gateway's names for Claude's 5-hour and 7-day windows: no label


def paint(color, text):
    return f'\033[38;5;{COLORS[color]}m{text}{RESET}'


def get(data, *path, default=None):
    """The value at a key path, or `default` when any step is missing or null."""
    node = data
    for key in path:
        if not isinstance(node, dict) or node.get(key) is None:
            return default
        node = node[key]
    return node


def tilde(folder, home=None):
    """The folder with the home prefix shown as ~."""
    home = (home or os.path.expanduser('~')).rstrip('/')
    if folder == home:
        return '~'
    return '~' + folder[len(home):] if folder.startswith(home + '/') else folder


def git(folder, args, run=subprocess.run):
    """The lines git prints for `args` in `folder`, or [] when it fails or takes too long."""
    try:
        done = run(['git', '-C', folder, *args], capture_output=True, text=True, timeout=2,
                   env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'})
    except (OSError, subprocess.SubprocessError):
        return []
    return done.stdout.splitlines() if done.returncode == 0 else []


def git_facts(folder, run=subprocess.run):
    """(branch, worktree): the branch or short commit, and a linked worktree's folder name; '' when unknown."""
    lines = git(folder, GIT_FACTS, run)
    if len(lines) < 4:
        return '', ''
    branch, git_dir, common_dir, top = lines[:4]
    if branch == 'HEAD':  # detached
        branch = ''.join(git(folder, ['rev-parse', '--short', 'HEAD'], run)[:1])
    base = Path(folder)
    linked = (base / git_dir).resolve() != (base / common_dir).resolve()
    return branch, Path(top).name if linked else ''


def read_object(path):
    """The JSON object in a file, or {} when it is missing, unreadable or not an object."""
    try:
        found = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def session_file(session):
    """The guard's record of a session. The same name agent_hooks.Store.file gives it (a test holds
    the two together); this script runs on any python3, so it cannot import that module."""
    root = Path(os.environ.get(GUARD_STATE) or GUARD_DEFAULT).expanduser()
    return root / 'sessions' / (re.sub(r'[^A-Za-z0-9_.-]', '_', str(session))[:128] + '.json')


def text_of(value):
    return value if isinstance(value, str) and value else ''


def session_work(data):
    """The work name of the worktree the guard moved this session to (its branch when it has no work
    name), '' when none or when the worktree is gone. Claude Code names its session `session_id`,
    Antigravity `session_id` and `conversation_id`."""
    for key in ('session_id', 'conversation_id'):
        session = get(data, key)
        if not isinstance(session, (str, int)) or session == '':
            continue
        moved = read_object(session_file(session)).get('moved')
        linked = text_of(moved.get('linked')) if isinstance(moved, dict) else ''
        if linked and os.path.isdir(linked):
            return text_of(moved.get('work')) or text_of(moved.get('branch'))
    return ''


def folder_work(folder):
    """The work name in the record next to a worktree under <repo>/.claude/worktrees/<folder>, for a
    folder inside one; '' for any other folder or a worktree with no work name."""
    parts = Path(folder).parts
    for i in range(len(parts) - 2):
        if parts[i:i + 2] == ('.claude', 'worktrees'):
            record = Path(*parts[:i + 2]) / (parts[i + 2] + '.json')
            return text_of(read_object(record).get('work'))
    return ''


def work_name(data, folder):
    """The work name to show instead of the branch, or '' (never raises)."""
    try:
        return folder_work(folder) or session_work(data)
    except Exception:
        return ''


def model_facts(data):
    """(name, details): the model's name and what follows it (effort, thinking off, fast mode)."""
    name = get(data, 'model', 'display_name') or get(data, 'model', 'id') or '?'
    effort = get(data, 'effort', 'level') or get(data, 'model', 'effort')
    if effort and name.lower().endswith(f'({effort.lower()})'):
        name = name[:-len(effort) - 2].rstrip()  # Antigravity repeats the effort in the name
    details = [effort] if effort else []
    if get(data, 'thinking', 'enabled') is False:
        details.append('thinking off')
    if get(data, 'fast_mode') is True:
        details.append('⚡fast')
    return name, details


def remaining(data):
    """Percent of the context window left: the CLI's figure, else computed from the last call, else None."""
    percent = get(data, 'context_window', 'remaining_percentage')
    if percent is None:
        usage = get(data, 'context_window', 'current_usage', default={})
        tokens = sum(usage.get(k) or 0 for k in ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens'))
        size = get(data, 'context_window', 'context_window_size') or 200000
        percent = 100 - tokens * 100 / size if tokens > 0 else None
    return None if percent is None else int(max(0, min(100, percent)))


def context_text(left, paint=paint):
    """Line 2 for `left`, the percent of the context window left (None when not known yet)."""
    filled = 0 if left is None else left // 10
    color = 'ctx' if left is None or left > 40 else 'ctx_warn' if left > 20 else 'ctx_crit'
    label = '?' if left is None else f'{left}%'
    return '🧠 ' + paint(color, f'Context: {label} [{"=" * filled}{"-" * (10 - filled)}]')


def context_line(data):
    return context_text(remaining(data))


def epoch(value):
    """A reset time as epoch seconds: Claude's resets_at (a number) or Antigravity's reset_time (ISO 8601,
    'Z' allowed); None when absent or unreadable."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
        except ValueError:
            return None
    return None


def clock(at, now, tz=None):
    """'14:00' for a time today, 'Thu 08:00' for one on another day, in the local zone (or `tz`)."""
    when = datetime.fromtimestamp(at, tz)
    today = datetime.fromtimestamp(now, tz).date()
    return when.strftime('%H:%M' if when.date() == today else '%a %H:%M')


def gateway_entries(env=None, opener=None):
    """The accounts a gateway on this machine reports (its quotas route), or [] when there is none, it
    is on another machine, or it does not answer in time. No key is sent, nor the URL's user part."""
    return gateway_reply(env, opener) or []


def gateway_reply(env=None, opener=None):
    """gateway_entries, but None when no gateway answered (none, elsewhere, refused, not JSON)."""
    env = os.environ if env is None else env
    try:
        url = urlsplit(env.get(GATEWAY_ENV) or '')
        if url.scheme not in ('http', 'https') or url.hostname not in GATEWAY_HOSTS:
            return None
        host = f'[{url.hostname}]' if ':' in url.hostname else url.hostname
        port = f':{url.port}' if url.port else ''
        opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never via a proxy
        with opener.open(f'{url.scheme}://{host}{port}{GATEWAY_QUOTAS}', timeout=GATEWAY_TIMEOUT) as reply:
            found = json.loads(reply.read(1_000_000))
    except Exception:  # refused, timed out, not JSON: no figures, never a broken line
        return None
    entries = found.get('data') if isinstance(found, dict) else None
    return [entry for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else None


def gateway_served(session, model, path=None):
    """The provider that last served `model`, a group's (`auto/gemini-3.8-flash[1m]`), in Claude Code's
    session `session`, from the tail of Magpie's request log (`path`, its own when not given): the newest
    request of that session for the group's model that succeeded. None when the log is missing or names none."""
    name = re.sub(r'\[[^\]]*\]$', '', model.partition('/')[2])
    if not (isinstance(session, str) and session and name):
        return None
    try:
        with open(os.path.expanduser(path or GATEWAY_LOG), 'rb') as log:
            start = max(0, log.seek(0, os.SEEK_END) - GATEWAY_LOG_TAIL)
            log.seek(start)
            lines = log.read().split(b'\n')[1 if start else 0:]  # a cut first line is dropped
    except OSError:
        return None
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:  # not JSON, nor UTF-8
            continue
        if (isinstance(entry, dict) and entry.get('native_session') == session and entry.get('model') == name
                and entry.get('status') == 200 and isinstance(entry.get('provider'), str)):
            return entry['provider']
    return None


def gateway_account(entries, model, served=lambda: None):
    """The session's account: the provider `model` names (`codex/gpt-6`), Claude's for a model with no
    provider; for a routing group (`auto/…`, `group/…`), the one that served it in the session (`served`),
    or the one marked last when the log names none; of several, the last to answer. None when none fits."""
    prefix, slash, _ = model.partition('/')
    if slash and prefix in GATEWAY_GROUPS:
        if not entries:
            return None
        provider = served()
        if provider:
            mine = [entry for entry in entries if entry.get('provider') == provider]
        else:
            mine = [entry for entry in entries if entry.get('last') is True]
    else:
        mine = [entry for entry in entries if entry.get('provider') == (prefix if slash else 'claude')]
    return max(mine, key=lambda entry: (entry.get('last') is True, epoch(entry.get('lastServedAt')) or 0), default=None)


def gateway_windows(entry):
    """(label, percent used, reset epoch or None) per window of a gateway's account."""
    windows = get(entry or {}, 'windows', default=[])
    found = []
    for window in windows if isinstance(windows, list) else []:
        name, used = get(window, 'name'), get(window, 'used')
        if isinstance(name, str) and isinstance(used, (int, float)) and not isinstance(used, bool):
            found.append(('' if name in PLAIN_WINDOWS else name, used, epoch(get(window, 'resetsAt'))))
    return found


def limits(data, now=None, ask=gateway_entries, served=gateway_served):
    """(label, percent used, reset epoch or None) per window still running: Claude's rate-limit windows,
    then Antigravity's quota buckets (the share used, from the fraction left); with neither, those of
    a gateway on this machine (`ask`; `served` names the provider that served a group in the session)."""
    now = time.time() if now is None else now
    found = []
    if get(data, 'rate_limits') is None and get(data, 'quota') is None:
        model = get(data, 'model', 'id')
        model = model if isinstance(model, str) else ''
        session = get(data, 'session_id')
        found = gateway_windows(gateway_account(ask(), model, lambda: served(session, model)))
    for key, label in WINDOWS:
        used = get(data, 'rate_limits', key, 'used_percentage')
        if used is not None:
            found.append((label, used, epoch(get(data, 'rate_limits', key, 'resets_at'))))
    for bucket, status in get(data, 'quota', default={}).items():
        fraction = get(status, 'remaining_fraction')
        if fraction is not None:
            reset = epoch(get(status, 'reset_time'))
            seconds = get(status, 'reset_in_seconds')
            if reset is None and isinstance(seconds, (int, float)):
                reset = now + seconds
            found.append((bucket, (1 - fraction) * 100, reset))
    return [(label, used, reset) for label, used, reset in found if reset is None or reset > now]


def cost_of(data):
    cost = get(data, 'cost', 'total_cost_usd')
    return get(data, 'cost', 'total_usd') if cost is None else cost


def usage_text(windows, cost, now=None, tz=None, paint=paint):
    """Line 3 for `windows` ({label, used, resets}) and `cost`, '' when neither shows; a window whose
    reset has passed is left out."""
    now = time.time() if now is None else now
    shown = []
    for window in windows:
        label, used, reset = window['label'], window['used'], window['resets']
        if reset is None or reset > now:
            clock_text = paint('detail', f' → {clock(reset, now, tz)}') if reset else ''
            shown.append(paint('limits', f'{label} {round(used)}%'.lstrip()) + clock_text)
    parts = ['⏳ ' + '  '.join(shown)] if shown else []
    if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost > 0:
        parts.append('💰 ' + paint('cost', f'${cost:.2f}'))
    return '  '.join(parts)


def windows_of(data, now=None, ask=gateway_entries, served=gateway_served):
    return [{'label': label, 'used': used, 'resets': reset} for label, used, reset in limits(data, now, ask, served)]


def usage_line(data, now=None, tz=None, ask=gateway_entries, served=gateway_served):
    return usage_text(windows_of(data, now, ask, served), cost_of(data), now, tz)


def place_line(facts, paint=paint):
    """Line 1: folder, branch and worktree, model and its details, version."""
    parts = ['📁 ' + paint('dir', facts['folder'])]
    branch, worktree = facts.get('branch'), facts.get('worktree')
    if worktree and worktree.replace('/', '-') == facts['folder'].rstrip('/').rsplit('/', 1)[-1]:
        worktree = ''  # the folder already ends in it
    if branch:
        parts.append('🌿 ' + paint('git', branch + (f' ⎇ {worktree}' if worktree else '')))
    route = [facts['route']] if facts.get('route') else []  # a gateway model's provider, before its details
    details = ''.join(f' · {detail}' for detail in route + (facts.get('details') or []))
    parts.append('🤖 ' + paint('model', facts.get('model') or '?') + (paint('detail', details) if details else ''))
    version = facts.get('version')
    if version:
        parts.append('📟 ' + paint('version', f'v{version}'))
    return '  '.join(parts)


def folder_of(data):
    return get(data, 'workspace', 'current_dir') or get(data, 'cwd') or os.getcwd()


def facts_of(data, git_info=None, now=None, ask=gateway_entries, served=gateway_served):
    """The facts one CLI payload shows, as render_facts takes them; `git_info` is (branch, worktree),
    looked up in git when not given; a session's worktree shows by its work name instead (the guard's
    record of it)."""
    folder = folder_of(data)
    branch, worktree = git_facts(folder) if git_info is None else git_info
    work = work_name(data, folder)
    if work:
        branch, worktree = work, ''
    name, details = model_facts(data)
    return {'folder': tilde(folder), 'branch': branch, 'worktree': worktree, 'model': name, 'details': details,
            'version': get(data, 'version'), 'context_left': remaining(data),
            'windows': windows_of(data, now, ask, served), 'cost': cost_of(data)}


def render_facts(facts, now=None, tz=None, paint=paint):
    """The lines for one set of facts (scripts/tests/statusline_cases.json holds their shape and the
    cases every renderer passes); `now` and `tz` fix the clock and the zone reset times show in."""
    lines = [place_line(facts, paint), context_text(facts.get('context_left'), paint)]
    usage = usage_text(facts.get('windows') or [], facts.get('cost'), now, tz, paint)
    return lines + [usage] if usage else lines


def render(data, facts=None, now=None, tz=None, ask=gateway_entries, served=gateway_served):
    """The lines for one payload; `facts` is (branch, worktree), looked up in git when not given;
    `now` and `tz` fix the clock and zone the reset times are shown in (the system's when not given);
    `ask` gives a gateway's accounts (this machine's, when not given), `served` the provider that served a group in the session."""
    return render_facts(facts_of(data, facts, now, ask, served), now, tz)


def limits_of(model, gateway='', session=None, now=None):
    """{'answered', 'windows': [{label, used, resets}]}: the windows a gateway on this machine
    (`gateway`, its base URL) holds for `model`, the account chosen as for a payload. `answered` is
    false when no gateway answered (none, elsewhere, failed), so a caller can keep what it showed."""
    try:
        entries = gateway_reply({GATEWAY_ENV: gateway})
        data = {'model': {'id': model}, 'session_id': session}
        windows = windows_of(data, now, lambda: entries or [], lambda session, model: gateway_served(session, model))
        return {'answered': entries is not None, 'windows': windows}
    except Exception:  # never fails: no windows rather than an error
        return {'answered': False, 'windows': []}


def limits_main(argv, stdout):
    """`statusline limits --json --model <id> [--gateway <url>] [--session <id>]`, for Pi's footer."""
    options = dict(zip(argv[::2], argv[1::2])) if len(argv) % 2 == 0 else {}
    found = limits_of(options.get('--model', ''), options.get('--gateway', ''), options.get('--session'))
    print(json.dumps(found), file=stdout)
    return 0


def main(stdin=sys.stdin, stdout=sys.stdout, argv=()):
    if list(argv[:1]) == ['limits']:
        return limits_main([arg for arg in argv[1:] if arg != '--json'], stdout)
    try:
        try:
            data = json.loads(stdin.read() or '{}')
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        print('\n'.join(render(data)), file=stdout)
    except Exception as error:  # never blank the line: show what went wrong instead
        print(f'statusline: {error}', file=stdout)
    return 0


if __name__ == '__main__':
    sys.exit(main(argv=sys.argv[1:]))
