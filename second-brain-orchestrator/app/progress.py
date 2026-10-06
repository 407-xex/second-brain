"""Request-local operational events, never model reasoning or source content."""
from contextvars import ContextVar

listener = ContextVar('progress_listener', default=None)


def report(message):
    callback = listener.get()
    if callback:
        callback({'type':'status','message':message})
