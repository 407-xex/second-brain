from contextvars import ContextVar

current = ContextVar('provider_usage', default=None)


def record(response):
    entries = current.get()
    if entries is not None:
        usage = getattr(response, 'usage', None)
        entries.append(usage.model_dump() if usage is not None else None)
