"""Count failed executions, not repeated lines or repeated event snapshots."""
import hashlib
import json
import re


def error_signature(output):
    text = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', output)
    lines = [line for line in text.splitlines()
             if re.search(r'error|exception|failed|failure|assert|오류|실패', line, re.I)]
    text = '\n'.join(lines[-12:] or text.splitlines()[-8:])
    text = re.sub(r'\b\d{4}-\d\d-\d\d[T ][\d:.+Z-]+', '<time>', text)
    text = re.sub(r'\b\d{1,2}:\d{2}:\d{2}(?:\.\d+)?', '<time>', text)
    text = re.sub(r'(?:[A-Za-z]:[\\/]|/|\./|\.\./)[\w.\\/\-]+(?::\d+(?::\d+)?)?', '<path>', text)
    text = re.sub(r'\b[\w.-]+\.(?:py|tsx?|jsx?|go|rs|java):\d+(?::\d+)?', '<path>', text)
    text = re.sub(r'\bline\s+\d+|:\d+(?::\d+)?\b', '<line>', text, flags=re.I)
    text = re.sub(r'\b\d+(?:\.\d+)?\s*(?:ms|seconds?|secs?)\b', '<duration>', text)
    text = ' '.join(text.casefold().split())
    return hashlib.sha256(text.encode()).hexdigest(), text


class CircuitBreaker:
    def __init__(self):
        self.counts = {}
        self.seen = set()
        self.trip = None

    def failure(self, output):
        digest, core = error_signature(output)
        self.counts[digest] = self.counts.get(digest, 0) + 1
        if self.counts[digest] >= 3:
            self.trip = {'hash': digest, 'count': self.counts[digest], 'error': core}
        return self.trip

    def event(self, line):
        try:
            event = json.loads(line)
        except ValueError:
            return None
        if not isinstance(event, dict) or event.get('type') != 'tool_use':
            return None
        part = event.get('part', {})
        if not isinstance(part, dict):
            return None
        state = part.get('state', {})
        if not isinstance(state, dict) or state.get('status') not in ('completed', 'error'):
            return None
        identifier = part.get('callID') or part.get('id')
        if not identifier or identifier in self.seen:
            return None
        self.seen.add(identifier)
        output = str(state.get('output') or state.get('error') or '')
        metadata = state.get('metadata') or {}
        exit_code = metadata.get('exit', metadata.get('exitCode')) if isinstance(metadata, dict) else None
        failed = state.get('status') == 'error' or (isinstance(exit_code, int) and exit_code != 0)
        if exit_code is None:
            failed = failed or bool(re.search(r'(?im)(?:^|\n)(?:.*\b(?:Error|Exception):|FAIL(?:ED)?\b)|\b[1-9]\d* failed\b', output))
        return self.failure(output) if failed else None
