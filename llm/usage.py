"""Per-request provider-reported usage; absent usage is never estimated."""
from contextvars import ContextVar

current = ContextVar('token_usage', default=None)


def record(usage):
    entries = current.get()
    if entries is not None:
        entries.append(usage if isinstance(usage, dict) else None)


def totals(entries):
    result = {'prompt_tokens':0, 'completion_tokens':0, 'total_tokens':0, 'missing_calls':0}
    for entry in entries:
        if not entry or not all(isinstance(entry.get(k),int) for k in ('prompt_tokens','completion_tokens','total_tokens')):
            result['missing_calls'] += 1
            continue
        for key in ('prompt_tokens','completion_tokens','total_tokens'):
            result[key] += entry[key]
    return result
