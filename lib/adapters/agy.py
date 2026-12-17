"""Antigravity."""
from .base import Adapter


class Antigravity(Adapter):
    cli = 'agy'
    tools = {'edit': frozenset(('write_file', 'edit_file')), 'shell': frozenset(('run_command',)),
             'read': frozenset(('read_file',))}
    command_key = 'CommandLine'
    path_keys = ('Path',)
    matchers = {'edit': 'write_file|edit_file', 'shell': 'run_command', 'read': 'read_file'}  # it matches names verbatim
    kinds = ('pre', 'tool', 'stop')  # no session end, and no prompt event (PreInvocation carries no prompt text)
    timeouts = {'pre': 60}
    continuation_unflagged = True
