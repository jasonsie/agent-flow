"""The daily-log plugin's agent_sessions as herdr-title uses it: last_reply and note_since_prompt.
Its transcripts are one JSON object a line, {"reply": text} or {"note": text}; the plugin's own tests
read the CLIs' real ones."""
import json


def _rows(path):
    with open(path) as lines:
        return [json.loads(line) for line in lines if line.strip()]


def last_reply(cli, path):
    return next((row['reply'] for row in reversed(_rows(path)) if 'reply' in row), '')


def note_since_prompt(cli, path, prefix):
    return any(row.get('note', '').startswith(prefix) for row in _rows(path))
