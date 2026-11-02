"""Credential filtering at persistence boundaries."""
import os
import re

PATTERNS = [re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
            re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}"),
            re.compile(r"(?:gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,})")]


def redact(value):
    if isinstance(value, str):
        for name, secret in os.environ.items():
            if any(p in name.upper() for p in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")) and len(secret) >= 8:
                value = value.replace(secret, "[REDACTED]")
        for pattern in PATTERNS:
            value = pattern.sub("[REDACTED]", value)
        return value
    if isinstance(value, dict):
        return {redact(k): redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


async def write_redacted(stream, log, on_line=None):
    pending = b""
    dropping = False
    while chunk := await stream.read(4096):
        parts = (pending + chunk).split(b"\n")
        for line in parts[:-1]:
            if not dropping:
                text = redact(line.decode("utf-8", errors="replace"))
                log.write(text + "\n")
                if on_line:
                    await on_line(text)
            dropping = False
        pending = parts[-1]
        if len(pending) > 65536:
            if not dropping:
                log.write("[oversized output line omitted]\n")
            dropping = True
            pending = b""
    if pending and not dropping:
        text = redact(pending.decode("utf-8", errors="replace"))
        log.write(text)
        if on_line:
            await on_line(text)
