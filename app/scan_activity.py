"""Ephemeral scan activity, scoped to the running task; no database writes."""
from contextvars import ContextVar
from contextlib import contextmanager

current_activity = ContextVar("scan_activity", default=None)
activities = {}

@contextmanager
def track_activity(hosts, ports, kind="ports"):
    state = current_activity.get()
    entry = {"hosts": list(hosts), "ports": list(ports), "kind": kind}
    if state is not None:
        state.append(entry)
    try:
        yield entry
    finally:
        if state is not None:
            state.remove(entry)
