"""shell_reader: a shell command line in, its commands out.

worktree-guard (which folders a call changes, which worktree commands it runs) and small-commits
(which `git commit`s, with what message) both read a Bash call's command line through this one
reader, so both read it the same way. It lives in lib/ because that is what the features share.

    read(line) -> [Command(words, folder, heredocs, tail), ...]

Each Command is one simple command, in the order the shell runs them: its words, quotes removed and
redirections left out; the folder it runs in, relative to the shell's own ('' for that one); the
bodies of the heredocs it reads; and its tail, the rest of its line from the operator that ends it
(`;`, `&&`, `|`...), for a caller that reads arguments up to the first operator. The rules:

- A heredoc's text is never a command: its body goes to the command that reads it, not to the words.
  (A shell given no file to run reads its script from the heredoc: `bash <<'EOF'`. That script's
  commands come out like those of a `-c` text, and the heredoc stays on the shell's own command.)
- A newline ends a command, as `;` does; only a quote or a backslash keeps a line going.
- An unclosed quote is a plain character, so it never swallows the lines after it.
- A quote, `$(...)` included, is one word, even across lines: a commit message with blank lines
  and a `$(cat <<'EOF' ... EOF)` are each one word.
- Commands inside `$(...)`, `( ... )` and a shell's `-c '...'` come out too, where they run. A
  `cd` or `pushd` moves the folder of what follows it, except in a pipeline, in the background
  or in a subshell, where the shell is a copy; a subshell and a substitution leave no `cd` behind.
- Nothing raises, and the time is linear in the line (bar the rare unclosed quote). A line this
  does not understand reads as the words it holds.

`Command.argv` is the words from the program on, after `VAR=x`, keywords and wrappers like `sudo`.

Not read: `<(...)`, `eval`, functions and aliases, and a script piped in
(`cat <<EOF | bash`).

A scanner of its own, not shlex: shlex has no heredocs and no newlines, and raises on a stray
apostrophe, which is how a heredoc's text ended up read as commands (#82, #48).
Python 3.11+, stdlib only.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re

BLANKS = ' \t\r'
OPERATOR_CHARS = ';&|()'
REDIRECT_CHARS = '<>'
STOPS = BLANKS + '\n' + OPERATOR_CHARS + REDIRECT_CHARS
ESCAPED_IN_DOUBLE = '$`"\\\n'
ASSIGNMENT = re.compile(r'[A-Za-z_]\w*\+?=')
KEYWORDS = frozenset(('if', 'then', 'elif', 'else', 'do', 'while', 'until', '!', '{', '}'))
WRAPPERS = frozenset(('sudo', 'env', 'command', 'exec', 'time', 'nohup', 'nice', 'timeout', 'gtimeout'))
SHELLS = frozenset(('sh', 'bash', 'zsh', 'dash', 'ksh'))
SHELL_C = re.compile(r'-\w*c')  # -c, -lc, -ec ...
ANSI_ESCAPE = re.compile(r'\\(x[0-9A-Fa-f]{1,2}|[0-7]{1,3}|.)', re.DOTALL)
ANSI_LETTERS = {'a': '\a', 'b': '\b', 'e': '\x1b', 'E': '\x1b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t', 'v': '\v'}
CHANGE_FOLDER = frozenset(('cd', 'pushd'))
PIPES = frozenset(('|', '|&', '&'))  # what runs the command before it in a subshell of its own


def ansi_escape(match):
    """What one backslash escape inside `$'...'` stands for; an unknown one stays as written."""
    code = match[1]
    if code[0] == 'x' and len(code) > 1:
        return chr(int(code[1:], 16))
    if code[0] in '01234567':
        return chr(int(code, 8))
    return ANSI_LETTERS.get(code, code if code in '\\\'"?' else match[0])


class ZshWord(str):
    """A word that began with a `~` the shell may or may not expand: bash leaves `~\\/x`, `~"/x"` and
    `~$USER` as they are, zsh expands them, so a reader that follows bash cannot say what path it is."""


@dataclass(frozen=True)
class Command:
    words: tuple             # the command's words, quotes removed, redirections left out
    folder: str = ''         # where it runs, relative to the shell's own folder
    heredocs: tuple = ()     # the bodies of the heredocs it reads, in order
    tail: tuple = ()         # the rest of its line, operators and words, from the operator that ends it

    @property
    def argv(self):
        """The words from the program on: after `VAR=x`, a keyword (`then`, `!`...) and a wrapper
        (`sudo`, `env`, `time`...)."""
        at = 0
        while at < len(self.words) and (ASSIGNMENT.match(self.words[at]) or self.words[at] in KEYWORDS
                                        or Path(self.words[at]).name in WRAPPERS):
            at += 1
        return self.words[at:]


@dataclass
class Entry:
    """A command as it is read: its heredocs' bodies and the rest of its line come after it."""
    words: tuple
    folder: str
    boxes: list    # a one-item list for each heredoc, filled when its body is read
    stream: list   # the words and operators of its block, in order
    end: int       # where in the stream the operator that ends the command stands

    def command(self):
        tail = []
        for item in self.stream[self.end:]:
            if item == '\n':
                break
            tail.append(item)
        return Command(self.words, self.folder, tuple(box[0] for box in self.boxes), tuple(tail))


def script_of(command):
    """The commands of the script a shell runs: the text after its `-c`, or, with none, the heredoc
    it reads when it is given no file to run (`bash <<'EOF'`, `sh -s`)."""
    argv = command.argv
    if not argv or Path(argv[0]).name not in SHELLS:
        return []
    flag = next((n for n, word in enumerate(argv) if SHELL_C.fullmatch(word)), None)
    if flag is not None:
        script = argv[flag + 1] if flag + 1 < len(argv) else ''
    else:
        from_stdin = '-s' in argv[1:] or all(word.startswith('-') for word in argv[1:])  # else a file is run
        script = command.heredocs[-1] if command.heredocs and from_stdin else ''
    return Reader(script, command.folder).commands() if script else []


class Reader:
    def __init__(self, text, folder=''):
        self.text, self.at, self.folder = text, 0, folder
        self.found = []     # an Entry for each command, in order
        self.pending = []   # (terminator, box) for each heredoc opened on this line, in order
        self.zshy = False   # the word being read began with a ~ that only zsh may expand
        self.unclosed = set()  # where a `$(` was found never to close, so that is learnt once

    def peek(self, offset=0):
        at = self.at + offset
        return self.text[at] if at < len(self.text) else ''

    def commands(self):
        self.block()
        out = []
        for entry in self.found:  # a heredoc's body is known only now, so a shell's script is read now
            command = entry.command()
            out += [command, *script_of(command)]
        return out

    def block(self, closing=False):
        """Read commands into self.found up to the end, or (when `closing`) up to the `)` that
        ends a subshell or a substitution. Whether it ended on that `)`."""
        words, boxes, redirect, piped, stream = [], [], None, False, []
        while True:
            kind, value = self.token()
            if kind == 'word':
                if redirect in ('<<', '<<-'):  # the word after it is the terminator, not a word
                    boxes.append([''])
                    self.pending.append((value, boxes[-1]))
                elif redirect is None:
                    words.append(value)
                    stream.append(value)
                redirect = None
                continue
            if kind == 'redirect':
                redirect = value
                continue
            if words:
                self.add(Entry(tuple(words), self.folder, boxes, stream, len(stream)), moves=not piped and value not in PIPES)
            if value:
                stream.append(value)
            words, boxes, redirect, piped = [], [], None, value in ('|', '|&')
            if value == '\n':
                self.bodies()
            elif value == '(':
                folder, piped = self.folder, False
                self.block(closing=True)
                self.folder = folder
            elif value == ')' and closing:
                return True
            elif kind == 'end':
                return False

    def add(self, entry, moves):
        """Keep a command that ran where the cursor is; then a `cd` moves the folder, when it is not
        in a pipeline or the background, whose shell is a copy."""
        self.found.append(entry)
        argv = entry.command().argv
        if argv[:1] and argv[0] in CHANGE_FOLDER and moves and argv[1:2] and not argv[1].startswith('-'):
            self.folder = os.path.join(self.folder, argv[1])

    def substitution(self):
        """Read a `$(...)` whose `$(` was just read: its commands join self.found, and the text
        from the `$(` to its `)` comes back. None, with the cursor after the `$`, when it never
        closes: the `$` is a character, and the `(` after it starts a subshell."""
        start = self.at - 2
        if start in self.unclosed:
            self.at = start + 1
            return None
        found, pending, folder, zshy = len(self.found), self.pending, self.folder, self.zshy
        self.pending = []
        closed = self.block(closing=True)
        self.pending, self.folder, self.zshy = pending, folder, zshy  # the word around it keeps its mark
        if closed:
            return self.text[start:self.at]
        del self.found[found:]
        self.unclosed.add(start)
        self.at = start + 1
        return None

    def bodies(self):
        """Read the bodies of the heredocs the line just ended opened: each runs to a line that is
        its terminator, or to the end."""
        lines = self.text[self.at:].split('\n')
        taken = 0
        for terminator, box in self.pending:
            body = []
            while taken < len(lines):
                line = lines[taken]
                taken += 1
                if line.strip() == terminator:
                    break
                body.append(line)
            box[0] = ''.join(line + '\n' for line in body)
        self.at += sum(len(line) + 1 for line in lines[:taken])
        self.at = min(self.at, len(self.text))
        self.pending = []

    def token(self):
        """(kind, value) of the next token: a 'word', a 'redirect', an 'operator' (`;`, `&&`, `|`,
        a newline...), or 'end'."""
        while self.peek() in tuple(BLANKS) or self.text.startswith('\\\n', self.at):
            self.at += 2 if self.peek() == '\\' else 1
        char = self.peek()
        if not char:
            return 'end', ''
        if char == '#':
            while self.peek() not in ('', '\n'):
                self.at += 1
            return self.token()
        if char == '\n' or char in OPERATOR_CHARS:
            if char == '&' and self.peek(1) == '>':  # &> and &>>
                self.at += 3 if self.peek(2) == '>' else 2
                return 'redirect', '>'
            start = self.at
            self.at += 1
            if char in '&|;' and self.peek() in (char, '&' if char == '|' else char):
                self.at += 1
            return 'operator', self.text[start:self.at]
        if char in REDIRECT_CHARS:
            return 'redirect', self.redirect()
        word, plain = self.word()
        if plain and word.isdigit() and self.peek() in tuple(REDIRECT_CHARS):  # the 2 of 2>&1
            return 'redirect', self.redirect()
        return 'word', word

    def redirect(self):
        """Read a redirection's operator, at a `<` or `>`."""
        for operator in ('<<<', '<<-', '<<', '<>', '<&', '<', '>>', '>&', '>|', '>'):
            if self.text.startswith(operator, self.at):
                self.at += len(operator)
                return operator
        self.at += 1  # not at a redirection after all: the character stands alone
        return self.text[self.at - 1]

    def word(self):
        """(the word at the cursor with its quotes removed, whether none were used)."""
        out, plain, self.zshy = [], True, False
        if self.peek() == '~':
            out.append(self.tilde())
        while True:
            char = self.peek()
            if not char or char in STOPS:
                return (ZshWord if self.zshy else str)(''.join(out)), plain
            self.at += 1
            home = self.home() if char == '$' else None
            if home is not None:
                out.append(home)
            elif char == '$' and self.peek() == "'" and (ansi := self.ansi_quoted()) is not None:
                out.append(ansi)
                plain = False
            elif char == '\\':
                escaped = self.peek()
                self.at += 1 if escaped else 0
                if escaped != '\n':  # a backslash and a newline join the lines
                    out.append(escaped or char)
            elif char in '\'"':
                inside = self.quoted(char)
                if inside is None:
                    out.append(char)  # never closed: just a character
                else:
                    out.append(inside)
                    plain = False
            elif char == '$' and self.peek() == '(':
                self.at += 1
                out.append(self.substitution() or char)
                plain = False
            elif char == '`' and (backticks := self.backticks()) is not None:
                out.append(backticks)
                plain = False
            else:
                out.append(char)

    def ansi_quoted(self):
        """The text of a `$'...'` whose `$` was just read, its escapes read; None, with the cursor
        where it was, when it never closes."""
        at = self.at + 1
        while at < len(self.text) and self.text[at] != "'":
            at += 2 if self.text[at] == '\\' else 1
        if at >= len(self.text):
            return None
        inside, self.at = self.text[self.at + 1:at], at + 1
        return ANSI_ESCAPE.sub(ansi_escape, inside)

    def tilde(self):
        """The unquoted word's leading `~` or `~user`, as the shell expands it (cursor at the `~`):
        the home folder when the prefix, up to a `/` or the word's end, names one; else as written.
        A quote, a backslash or a `$` in the prefix means no tilde expansion."""
        end = self.at + 1
        while end < len(self.text) and self.text[end] not in STOPS and self.text[end] not in '/\'"\\$':
            end += 1
        prefix = self.text[self.at:end]
        if end < len(self.text) and self.text[end] not in STOPS and self.text[end] != '/':
            expanded = prefix  # `~a"b"`: not a tilde-prefix in bash; zsh may expand it
            self.zshy = True
        else:
            expanded = os.path.expanduser(prefix)
        self.at = end
        return expanded

    def home(self):
        """`$HOME` or `${HOME}` just after the `$` the cursor passed, as the shell expands it where
        it expands variables (unquoted and in double quotes, not in single quotes): the home folder,
        with the cursor after the name; None when it is not that variable, or HOME is not set."""
        for name in ('{HOME}', 'HOME'):
            end = self.at + len(name)
            if self.text.startswith(name, self.at) and (name == '{HOME}' or not (
                    self.text[end:end + 1].isalnum() or self.text[end:end + 1] == '_')):
                value = os.environ.get('HOME')
                if value is None:
                    return None
                self.at = end
                return value
        return None

    def backticks(self):
        """A `...` substitution whose opening backtick was just read: its commands join self.found,
        where they run, and the text from backtick to backtick comes back. None, with the cursor
        where it was, when it never closes: the backtick is a character."""
        start, at = self.at - 1, self.at
        while at < len(self.text) and self.text[at] != '`':
            at += 2 if self.text[at] == '\\' else 1
        if at >= len(self.text):
            return None
        inner = Reader(self.text[self.at:at], self.folder)
        inner.block()
        self.found.extend(inner.found)
        self.at = at + 1
        return self.text[start:self.at]

    def quoted(self, quote):
        """The text of the quote whose opening mark was just read, or None when it never closes
        (the cursor stays where it was)."""
        start, out, found = self.at, [], len(self.found)
        while self.at < len(self.text):
            char = self.text[self.at]
            self.at += 1
            if char == quote:
                return ''.join(out)
            if char == '\\' and quote == '"' and self.peek() in tuple(ESCAPED_IN_DOUBLE) and self.peek():
                if self.peek() != '\n':
                    out.append(self.peek())
                self.at += 1
            elif char == '`' and quote == '"' and (backticks := self.backticks()) is not None:
                out.append(backticks)
            elif char == '$' and quote == '"' and (home := self.home()) is not None:
                out.append(home)
            elif char == '$' and quote == '"' and self.peek() == '(':  # its own quotes and lines are its own
                self.at += 1
                out.append(self.substitution() or char)
            else:
                out.append(char)
        self.at = start
        del self.found[found:]  # what its substitutions read is read again, without the quote
        return None


def read(line, folder=''):
    """The commands a shell command line runs, in order (see the module's docstring)."""
    return Reader(line, folder).commands()
