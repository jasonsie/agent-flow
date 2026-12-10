"""Pi."""
import fnmatch

from .base import Adapter, Extension


class Pi(Adapter):
    cli = 'pi'
    tools = {'edit': frozenset(('edit', 'write')), 'shell': frozenset(('bash',)),
             'read': frozenset(('read', 'grep', 'find', 'ls'))}
    path_keys = ('path',)
    shows_worktree_move = False  # its footer is drawn by an extension (scripts/statusline.ts)
    hook_file = False
    kinds = ('pre', 'stop', 'end', 'prompt', 'start')  # the events its extension (scripts/agent_hooks.ts) sends
    timeouts = {'pre': 60, 'end': 60}
    continuation_unflagged = True
    instructions_override = 'AGENTS.override.md'
    extensions = (Extension('ai-dotfiles-hooks.ts', 'scripts/agent_hooks.ts', retired=('ai-dotfiles-daily-log.ts',)),
                  Extension('ai-dotfiles-statusline.ts', 'scripts/statusline.ts', feature='statusline'))

    def check_settings(self, data, keys):
        if not keys.keys() & {'defaultProvider', 'defaultModel'}:
            return
        patterns = data.get('enabledModels') or []
        full = f"{data.get('defaultProvider', '')}/{data.get('defaultModel', '')}"
        if patterns and not any(fnmatch.fnmatch(full, pattern) for pattern in patterns):
            raise ValueError(f'Pi default {full} is not in enabledModels; add it there first')  # its scope would hide it

    def mcp_add(self, server):
        described = ('--description', server['description']) if server.get('description') else ()
        return self.native_mcp_add(server, after=described)

    def session_survives_end(self, reason):
        return reason == 'reload'
