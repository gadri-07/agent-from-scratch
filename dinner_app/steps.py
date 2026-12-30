"""Records what the agent does, so the chat can show each step and the Composio tools it really ran."""

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from types import SimpleNamespace

from database import get_db

calls = ContextVar("calls", default=None)  # the Composio tools run during the current step


def record_call(slug):
    if calls.get() is not None:
        calls.get().append(slug)


def in_parallel(function, items):
    """Run function on every item at once. Copying the context lets the threads record calls for this step too."""
    with ThreadPoolExecutor() as pool:
        jobs = [pool.submit(copy_context().run, function, item) for item in items]
        return [job.result() for job in jobs]


# SG: 14. The live steps in the chat. The app records every Composio tool as it runs, so what you see on
# screen is what really happened, not something Claude wrote.
@contextmanager
def step(group_id, text):
    """Show text in the chat while the work inside runs. Set .text on the result to say how it went."""
    db = get_db()
    step_id = db.execute("INSERT INTO steps (group_id, text) VALUES (?, ?)", (group_id, text)).lastrowid
    db.commit()
    result, status = SimpleNamespace(text=text), "failed"
    recording = calls.set([])
    try:
        yield result
        status = "done"
    finally:
        tools = json.dumps(Counter(calls.get()))
        calls.reset(recording)
        db.execute("UPDATE steps SET text = ?, status = ?, tools = ? WHERE id = ?", (result.text, status, tools, step_id))
        db.commit()


def get_steps(group_id):
    """Return the steps behind each message: {message_id: [step, step]}. Those still under way are under None."""
    steps = {}
    for row in get_db().execute("SELECT * FROM steps WHERE group_id = ? ORDER BY id", (group_id,)):
        steps.setdefault(row["message_id"], []).append(
            {"text": row["text"], "status": row["status"], "tools": json.loads(row["tools"])}
        )
    return steps


def clear_unfinished_steps(group_id=None):
    """Forget steps that never led to a message."""
    get_db().execute(
        "DELETE FROM steps WHERE message_id IS NULL AND (? IS NULL OR group_id = ?)", (group_id, group_id)
    )
    get_db().commit()
