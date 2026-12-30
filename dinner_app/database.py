"""A small SQLite database: groups, friends, chat messages, suggestions, votes and invites."""

import sqlite3

from flask import current_app, g

TABLES = """
CREATE TABLE IF NOT EXISTS friend_groups (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS friends (
    group_id  TEXT NOT NULL REFERENCES friend_groups(id),
    user_id   TEXT NOT NULL,
    name      TEXT NOT NULL,
    connected INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (group_id, user_id)
);
CREATE TABLE IF NOT EXISTS chats (            -- a row is added when the agent starts planning for a group
    group_id  TEXT PRIMARY KEY REFERENCES friend_groups(id),
    timezone  TEXT NOT NULL,
    planned_week TEXT NOT NULL                -- the Monday of the last week the agent planned
);
CREATE TABLE IF NOT EXISTS messages (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id  TEXT NOT NULL REFERENCES friend_groups(id),
    user_id   TEXT,                           -- empty when the agent is speaking
    text      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS suggestions (      -- a time the agent suggested, shown under its message
    message_id INTEGER PRIMARY KEY REFERENCES messages(id),
    group_id   TEXT NOT NULL REFERENCES friend_groups(id),
    starts_at  TEXT NOT NULL,
    agreed     INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS places (           -- the restaurant that goes with a suggestion, if there is one
    message_id INTEGER PRIMARY KEY REFERENCES suggestions(message_id),
    name       TEXT NOT NULL,
    address    TEXT NOT NULL,
    link       TEXT NOT NULL,
    rating     REAL
);
CREATE TABLE IF NOT EXISTS invites (          -- who is on the dinner's calendar event
    group_id  TEXT NOT NULL REFERENCES friend_groups(id),
    user_id   TEXT NOT NULL,
    event_id  TEXT NOT NULL,
    starts_at TEXT NOT NULL,
    clash     INTEGER NOT NULL DEFAULT 0,     -- 1 once something new overlaps the dinner
    PRIMARY KEY (group_id, user_id)
);
CREATE TABLE IF NOT EXISTS hosts (            -- whose calendar the dinner's event was created on
    group_id  TEXT PRIMARY KEY REFERENCES friend_groups(id),
    user_id   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bookings (         -- the "Done!" messages, which show a preview of the event
    message_id    INTEGER PRIMARY KEY REFERENCES messages(id),
    suggestion_id INTEGER NOT NULL REFERENCES suggestions(message_id)
);
CREATE TABLE IF NOT EXISTS steps (            -- what the agent did before a message, shown above it
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id   TEXT NOT NULL REFERENCES friend_groups(id),
    message_id INTEGER REFERENCES messages(id),   -- empty until the agent posts its message
    text       TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'running',   -- then 'done' or 'failed'
    tools      TEXT NOT NULL DEFAULT '{}'         -- the Composio tools it ran, and how many times, as JSON
);
CREATE TABLE IF NOT EXISTS watched (          -- calendars that Composio reports changes for
    user_id    TEXT PRIMARY KEY,
    trigger_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS votes (
    message_id INTEGER NOT NULL REFERENCES suggestions(message_id),
    user_id    TEXT NOT NULL,
    thumbs_up  INTEGER NOT NULL,
    PRIMARY KEY (message_id, user_id)
);
"""


def get_db():
    # One database connection per page request
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def create_tables():
    get_db().executescript(TABLES)
