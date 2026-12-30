"""Friend Concierge: friends connect their calendars, and every Monday an agent plans a dinner in their group chat."""

import secrets
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from flask import Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for

load_dotenv()

import calendars
import chat
from bookings import book_and_report, find_new_clashes, get_booked_start, get_events, get_invite, get_upcoming_invites
from database import close_db, create_tables, get_db
from dinner_agent import AGENT_NAME, run_agent
from scheduling import DINNER_LENGTH, describe
from steps import clear_unfinished_steps, get_steps

app = Flask(__name__)
app.teardown_appcontext(close_db)

# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# Setup: where data is stored, and the key that signs cookies
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

DATA_FOLDER = Path(__file__).parent / "data"
DATA_FOLDER.mkdir(exist_ok=True)

# Created once and reused, so friends stay signed in when the server restarts
key_file = DATA_FOLDER / "secret_key"
if not key_file.exists():
    key_file.write_text(secrets.token_hex(32))

app.config.update(
    DATABASE=DATA_FOLDER / "dinners.db",
    SECRET_KEY=key_file.read_text(),
    SESSION_COOKIE_SAMESITE="Lax",
)

with app.app_context():
    create_tables()
    clear_unfinished_steps()  # left over if the app was stopped while the agent was working

# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# Helpers
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

def get_group(group_id):
    group = get_db().execute("SELECT * FROM friend_groups WHERE id = ?", (group_id,)).fetchone()
    return group or abort(404)

def get_friends(group_id):
    return get_db().execute(
        "SELECT * FROM friends WHERE group_id = ? ORDER BY rowid", (group_id,)
    ).fetchall()

def get_me(group_id):
    # Who is using this browser? The signed cookie says, so nobody can pose as someone else
    return get_db().execute(
        "SELECT * FROM friends WHERE group_id = ? AND user_id = ?",
        (group_id, session.get("user_id")),
    ).fetchone()

def read_text(field, max_length):
    return request.form.get(field, "").strip()[:max_length]

def get_timezone(group_id):
    # Saved when the agent starts planning for the group. Empty until then
    row = get_db().execute("SELECT timezone FROM chats WHERE group_id = ?", (group_id,)).fetchone()
    return ZoneInfo(row["timezone"]) if row else None

def get_connected_me(group_id):
    # Only friends with a connected calendar can use the chat
    get_group(group_id)
    me = get_me(group_id)
    return me if me and me["connected"] else abort(403)

# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# Running the agent in the background, one run at a time per group
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

agent_lock = threading.Lock()
running = set()  # groups the agent is working on
waiting = set()  # groups where something new happened during a run

def start_agent(group_id):
    with agent_lock:
        if group_id in running:
            waiting.add(group_id)
            return
        running.add(group_id)
    threading.Thread(target=agent_worker, args=(group_id,), daemon=True).start()

def agent_worker(group_id):
    while True:
        with app.app_context():
            try:
                run_agent(group_id, get_timezone(group_id))
            except Exception:
                app.logger.exception("The agent failed")
                chat.add_message(group_id, "Sorry, something went wrong on my side. Send a message and I'll try again.")
            clear_unfinished_steps(group_id)  # the agent decided not to reply
        with agent_lock:
            if group_id not in waiting:
                running.discard(group_id)
                return
            waiting.discard(group_id)  # read the chat again, with the new messages

# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# The agent is the organizer: it starts planning without being asked
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

PLANNING_HOUR = 10  # 10 AM on Mondays, in the group's timezone

INTRODUCTION = f"""Hi, I'm {AGENT_NAME}! I'm here to help you strengthen your connections by organizing your meetups, like dinner, so nobody in the group has to.

Every Monday, I'll find an evening when you're all free and a good place between you. Once everyone's in, I'll send the invite.

The more you connect, the more I have to go on when I suggest good things to do in real life. We're starting with your calendars, so let me find your first dinner."""

# SG: 1. Ami starts by itself. Nobody has to organize anything: once two calendars are connected it plans the
# first dinner, and after that it plans one every Monday at 10.
def plan_if_due(group_id):
    """Plan the first dinner once two calendars are connected, then one every Monday."""
    friends = chat.get_connected_friends(group_id)
    if len(friends) < 2:
        return
    timezone = get_timezone(group_id)
    first_time = timezone is None
    if first_time:
        timezone = ZoneInfo(calendars.get_timezone(friends[0]["user_id"]))
    now = datetime.now(timezone)
    if not first_time and now.weekday() == 0 and now.hour < PLANNING_HOUR:
        return

    # Saving the week first means it's planned only once, even if two checks happen together
    monday = str(now.date() - timedelta(days=now.weekday()))
    if first_time:
        saved = get_db().execute(
            "INSERT OR IGNORE INTO chats (group_id, timezone, planned_week) VALUES (?, ?, ?)",
            (group_id, timezone.key, monday),
        )
    else:
        saved = get_db().execute(
            "UPDATE chats SET planned_week = ? WHERE group_id = ? AND planned_week < ?", (monday, group_id, monday)
        )
    get_db().commit()
    if not saved.rowcount or get_booked_start(group_id):
        return  # already planned this week, or a dinner is still coming up

    if first_time:
        chat.add_message(group_id, INTRODUCTION)
    else:
        chat.add_message(group_id, "It's a new week, so I'm planning your next dinner.")
    start_agent(group_id)

def plan_every_week():
    # Checks often, so a Monday that was missed while the app was off is caught up when it's back on
    while True:
        with app.app_context():
            for group in get_db().execute("SELECT id FROM friend_groups").fetchall():
                try:
                    plan_if_due(group["id"])
                except Exception:
                    app.logger.exception("Could not start planning for a group")
        time.sleep(10 * 60)

# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# Pages
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

@app.get("/")
def landing():
    return render_template("landing.html")

@app.get("/start")
def home():
    # Only the groups this browser has joined, newest first
    groups = get_db().execute(
        "SELECT g.id, g.name FROM friend_groups g JOIN friends f ON f.group_id = g.id WHERE f.user_id = ? ORDER BY f.rowid DESC",
        (session.get("user_id"),),
    ).fetchall()
    return render_template("home.html", groups=groups)

@app.post("/groups")
def create_group():
    name = read_text("name", 60) or "Friends"
    group_id = secrets.token_urlsafe(8)  # hard to guess, since the link is the invitation
    get_db().execute("INSERT INTO friend_groups (id, name) VALUES (?, ?)", (group_id, name))
    get_db().commit()
    return redirect(url_for("show_group", group_id=group_id))

@app.get("/group/<group_id>")
def show_group(group_id):
    return render_template(
        "group.html",
        group=get_group(group_id),
        me=get_me(group_id),
        friends=get_friends(group_id),
    )

@app.post("/group/<group_id>/join")
def join_group(group_id):
    get_group(group_id)
    name = read_text("name", 40)
    if not name:
        flash("Enter your name to join.")
    elif not get_me(group_id):
        # A random ID, so two friends called Alex never share a calendar
        user_id = session.setdefault("user_id", f"friend_{secrets.token_hex(16)}")
        session.permanent = True
        get_db().execute(
            "INSERT INTO friends (group_id, user_id, name) VALUES (?, ?, ?)",
            (group_id, user_id, name),
        )
        get_db().commit()
    return redirect(url_for("show_group", group_id=group_id))

@app.post("/group/<group_id>/connect")
def connect_calendar(group_id):
    get_group(group_id)
    me = get_me(group_id) or abort(403)
    callback_url = url_for("calendar_connected", group_id=group_id, _external=True)
    try:
        if not calendars.is_connected(me["user_id"]):
            return redirect(calendars.get_connect_link(me["user_id"], callback_url))
    except Exception:
        app.logger.exception("Could not start the calendar connection")
        flash("Couldn't reach the calendar service. Try again in a moment.")
        return redirect(url_for("show_group", group_id=group_id))
    return redirect(callback_url)  # already connected from another group

@app.get("/group/<group_id>/connected")
def calendar_connected(group_id):
    get_group(group_id)
    me = get_me(group_id) or abort(403)
    try:
        # Anyone can open this URL, so ask Composio whether the calendar is really connected
        connected = calendars.is_connected(me["user_id"])
    except Exception:
        app.logger.exception("Could not check the calendar connection")
        connected = False
    if connected:
        get_db().execute("UPDATE friends SET connected = 1 WHERE user_id = ?", (me["user_id"],))
        get_db().commit()
        if not me["connected"] and get_timezone(group_id):
            # They joined after the agent started, so their calendar hasn't been checked yet
            chat.add_message(group_id, f"{me['name']} connected a calendar, so I'll check the times again.")
            start_agent(group_id)
        else:
            try:
                plan_if_due(group_id)
            except Exception:
                app.logger.exception("Could not start planning. It's tried again within 10 minutes")
    else:
        flash("Your calendar isn't connected yet. Try connecting it again.")
    return redirect(url_for("show_group", group_id=group_id))

@app.post("/group/<group_id>/sign-in")
def sign_in(group_id):
    """For a friend whose browser forgot them. They prove who they are by signing in to Google again."""
    get_group(group_id)
    # A new ID until the Google account is known. The cookie keeps it, so nobody can finish someone else's sign-in
    session["signing_in"] = f"signin_{secrets.token_hex(16)}"
    callback_url = url_for("signed_in", group_id=group_id, _external=True)
    try:
        return redirect(calendars.get_connect_link(session["signing_in"], callback_url))
    except Exception:
        app.logger.exception("Could not start the sign-in")
        flash("Couldn't reach Google. Try again in a moment.")
        return redirect(url_for("show_group", group_id=group_id))

@app.get("/group/<group_id>/signed-in")
def signed_in(group_id):
    get_group(group_id)
    signing_in = session.pop("signing_in", None) or abort(403)
    page = redirect(url_for("show_group", group_id=group_id))
    try:
        account = calendars.get_account(signing_in)
    except Exception:
        app.logger.exception("Could not check the Google account")
        flash("The Google sign-in didn't finish. Try again.")
        return page
    for friend in chat.get_connected_friends(group_id):
        try:
            if calendars.get_account(friend["user_id"]) != account:
                continue
        except Exception:
            app.logger.exception("Could not check a friend's Google account")
            continue
        session["user_id"] = friend["user_id"]
        session.permanent = True
        return page
    flash("That Google account hasn't joined this group yet. Pick another account, or join with your name.")
    return page

def on_calendar_change(user_id):
    # Composio calls this when a friend's calendar changes. Nobody has to ask the agent to replan
    with app.app_context():
        for group_id in find_new_clashes(user_id):
            chat.add_message(group_id, "Something new on one of your calendars clashes with the dinner, so I'll look for another time.")
            start_agent(group_id)

def listen_in_background():
    try:
        calendars.listen_for_changes(on_calendar_change)
        app.logger.warning("Listening for calendar changes")
    except Exception:
        app.logger.exception("Can't listen for calendar changes. Everything else still works")

# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# The group chat
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

@app.get("/group/<group_id>/updates")
def get_updates(group_id):
    # The page asks for this every two seconds, to show new friends, messages and votes
    group = get_group(group_id)
    me = get_me(group_id) or abort(403)
    friends = [{"name": f["name"], "connected": bool(f["connected"])} for f in get_friends(group_id)]
    if not me["connected"]:
        return jsonify(friends=friends)

    votes = chat.get_votes(group_id)
    latest = chat.get_latest_suggestion(group_id)
    events = get_events(group, me["user_id"])
    steps = get_steps(group_id)
    messages = []
    for message in chat.get_messages(group_id):
        item = {"id": message["id"], "text": message["text"], "steps": steps.get(message["id"], [])}
        if message["user_id"] is None:
            item.update(sender=AGENT_NAME, kind="agent")
        else:
            item.update(sender=message["name"], kind="me" if message["user_id"] == me["user_id"] else "friend")
        if message["starts_at"]:
            item["suggestion"] = {
                "when": describe(datetime.fromisoformat(message["starts_at"])),
                "place": {
                    "name": message["place_name"],
                    "address": message["place_address"],
                    "link": message["place_link"],
                    "rating": message["place_rating"],
                } if message["place_name"] else None,
                "agreed": bool(message["agreed"]),
                "open": message["id"] == latest["message_id"] and not message["agreed"],
                "votes": [
                    {"name": v["name"], "thumbs_up": bool(v["thumbs_up"]), "mine": v["user_id"] == me["user_id"]}
                    for v in votes.get(message["id"], [])
                ],
            }
        if message["id"] in events:
            item["event"] = events[message["id"]]
        messages.append(item)
    return jsonify(
        friends=friends,
        messages=messages,
        started=get_timezone(group_id) is not None,
        agent=AGENT_NAME,
        thinking=group_id in running,
        steps=steps.get(None, []),  # what the agent is doing right now
    )

@app.get("/group/<group_id>/event")
def open_event(group_id):
    """Open the dinner in this friend's Google Calendar."""
    me = get_connected_me(group_id)
    invite = get_invite(group_id, me["user_id"]) or abort(404)
    start = datetime.fromisoformat(invite["starts_at"])
    link = None
    try:
        link = calendars.get_event_link(me["user_id"], invite["event_id"], start, start + DINNER_LENGTH)
    except Exception:
        app.logger.exception("Could not look up the event")
    if not link:
        flash("Couldn't find the event. It may have been moved or deleted in Google Calendar.")
    return redirect(link or url_for("show_group", group_id=group_id))

@app.post("/group/<group_id>/messages")
def send_message(group_id):
    me = get_connected_me(group_id)
    text = read_text("text", 500)
    if not text:
        return "Write a message first.", 400
    chat.add_message(group_id, text, me["user_id"])
    if get_timezone(group_id):
        start_agent(group_id)
    return "", 204

# SG: 11. Voting. The code counts the votes, not Claude. A thumbs down wakes Ami up to find something else.
# Once everyone says yes, the invite goes out.
@app.post("/group/<group_id>/vote")
def vote(group_id):
    group = get_group(group_id)
    me = get_connected_me(group_id)
    latest = chat.get_latest_suggestion(group_id)
    if not latest or latest["agreed"] or request.form.get("message_id") != str(latest["message_id"]):
        return "This suggestion is closed.", 409
    if datetime.fromisoformat(latest["starts_at"]) < datetime.now().astimezone():
        return "That time has already passed. Ask the agent for another one.", 409
    choice = request.form.get("vote")
    if choice not in ("up", "down"):
        return "Vote up or down.", 400

    chat.save_vote(latest["message_id"], me["user_id"], choice == "up")
    already_in = {invite["user_id"] for invite in get_upcoming_invites(group_id)}
    if choice == "down":
        start_agent(group_id)  # find another time
    elif chat.mark_agreed_if_unanimous(group_id, latest["message_id"], already_in):
        when = describe(datetime.fromisoformat(latest["starts_at"]))
        place = f" at {latest['place_name']}" if latest["place_name"] else ""
        chat.add_message(group_id, f"Everyone's in for {when}{place}! Sending the calendar invite…")
        book_and_report(group, latest, get_timezone(group_id))
    return "", 204

if __name__ == "__main__":
    threading.Thread(target=listen_in_background, daemon=True).start()
    threading.Thread(target=plan_every_week, daemon=True).start()
    app.run(host="localhost", port=5050)
