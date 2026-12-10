"""Pi."""
from .base import Adapter, Extension


class Pi(Adapter):
    cli = 'pi'
    tools = {'edit': frozenset(('edit', 'write')), 'shell': frozenset(('bash',)),
             'read': frozenset(('read', 'grep', 'find', 'ls'))}
    path_keys = ('path',)
    shows_worktree_move = False  # its footer is drawn by an extension (features/statusline/statusline.ts)
    hook_file = False
    kinds = ('pre', 'stop', 'end', 'prompt', 'start')  # the events its extension (scripts/agent_hooks.ts) sends
    timeouts = {'pre': 60, 'end': 60}
    continuation_unflagged = True
    extensions = (Extension('ai-dotfiles-hooks.ts', 'scripts/agent_hooks.ts'),
                  Extension('ai-dotfiles-statusline.ts', 'features/statusline/statusline.ts', feature='statusline'))

    def session_survives_end(self, reason):
        return reason == 'reload'
