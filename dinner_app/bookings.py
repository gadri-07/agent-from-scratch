"""Sends everyone one calendar invite for an agreed dinner, and notices when something new clashes with it."""

import logging
from datetime import datetime, timezone

import calendars
import chat
from database import get_db
from scheduling import DINNER_LENGTH, describe, describe_time
from steps import in_parallel, step


def get_upcoming_invites(group_id):
    """Who is on the calendar event for the next dinner. Empty once that dinner has started."""
    invites = get_db().execute("SELECT * FROM invites WHERE group_id = ?", (group_id,)).fetchall()
    return [invite for invite in invites if datetime.fromisoformat(invite["starts_at"]) > datetime.now(timezone.utc)]


def get_booked_start(group_id):
    invites = get_upcoming_invites(group_id)
    return datetime.fromisoformat(invites[0]["starts_at"]) if invites else None


def needs_votes(group_id):
    """Each week's dinner needs everyone's yes once. After that, changes to it don't need another vote."""
    said_yes = {invite["user_id"] for invite in get_upcoming_invites(group_id)}
    return any(friend["user_id"] not in said_yes for friend in chat.get_connected_friends(group_id))


def get_invite(group_id, user_id):
    return get_db().execute(
        "SELECT * FROM invites WHERE group_id = ? AND user_id = ?", (group_id, user_id)
    ).fetchone()


def save_booking(message_id, suggestion_id):
    """Remember which suggestion a "Done!" message is about, so the chat can show the event under it."""
    get_db().execute("INSERT INTO bookings (message_id, suggestion_id) VALUES (?, ?)", (message_id, suggestion_id))
    get_db().commit()


def get_title(group):
    return f"{group['name']} dinner"


def get_events(group, user_id):
    """Return the event previews for the chat: {message_id: event}."""
    invite = get_invite(group["id"], user_id)
    events = {}
    for booking in get_db().execute(
        """SELECT bookings.message_id, suggestions.starts_at, places.name, places.address
           FROM bookings
           JOIN suggestions ON suggestions.message_id = bookings.suggestion_id
           LEFT JOIN places ON places.message_id = bookings.suggestion_id
           WHERE suggestions.group_id = ?""",
        (group["id"],),
    ):
        start = datetime.fromisoformat(booking["starts_at"])
        events[booking["message_id"]] = {
            "title": get_title(group),
            "month": f"{start:%b}",
            "day": start.day,
            "when": f"{describe(start)} – {describe_time(start + DINNER_LENGTH)}",
            "place": ", ".join(filter(None, [booking["name"], booking["address"]])),
            # Not a link if the dinner has moved since, or isn't on this friend's calendar
            "current": bool(invite and invite["starts_at"] == booking["starts_at"]),
            "past": start < datetime.now(timezone.utc),
        }
    return events


# SG: 12. Sending the invite. It's one real Google Calendar event with everyone on it. If the dinner changes
# later, the same event is updated, so nobody gets a duplicate.
def book_dinner(group, suggestion, group_timezone):
    """Send one calendar invite to everyone. Returns the names it worked for, and the names it didn't."""
    db = get_db()
    friends = chat.get_connected_friends(group["id"])
    start = datetime.fromisoformat(suggestion["starts_at"])
    location, description = "", "Planned in the group chat."
    if suggestion["place_name"]:
        location = f"{suggestion['place_name']}, {suggestion['place_address']}"
        description = f"{suggestion['place_link']}\n\nNo table is reserved yet."

    # The event lives on one friend's calendar. If this dinner is already booked, move that event instead of adding another
    upcoming = get_upcoming_invites(group["id"])
    host = db.execute("SELECT user_id FROM hosts WHERE group_id = ?", (group["id"],)).fetchone()
    host_id = host["user_id"] if host and upcoming else friends[0]["user_id"]
    old_event_id = upcoming[0]["event_id"] if upcoming else None

    # Email addresses go straight from Google to the invite. They aren't saved, and the LLM never sees them
    def find_email(friend):
        try:
            return calendars.get_account(friend["user_id"])
        except Exception:
            logging.exception("Could not look up a friend's email address")

    try:
        with step(group["id"], "Sending the calendar invite") as result:
            found = in_parallel(find_email, friends)
            emails = {friend["user_id"]: email for friend, email in zip(friends, found) if email}
            guests = [email for user_id, email in emails.items() if user_id != host_id]
            event_id = calendars.save_dinner(
                host_id, [emails[host_id], *guests], get_title(group), start, start + DINNER_LENGTH, group_timezone,
                location, description, old_event_id,
            )
            result.text = f"{'Updated' if old_event_id else 'Sent'} one calendar invite with {len(emails)} people on it"
    except Exception:
        logging.exception("Could not save the dinner")
        return [], [friend["name"] for friend in friends]

    # A guest's copy has the same ID as the host's event, so everyone gets the same one
    db.execute("INSERT OR REPLACE INTO hosts (group_id, user_id) VALUES (?, ?)", (group["id"], host_id))
    db.execute("DELETE FROM invites WHERE group_id = ?", (group["id"],))
    db.executemany(
        "INSERT INTO invites (group_id, user_id, event_id, starts_at) VALUES (?, ?, ?, ?)",
        [(group["id"], user_id, event_id, suggestion["starts_at"]) for user_id in emails],
    )
    db.commit()

    watch_calendars(group["id"], friends)
    added = [friend["name"] for friend in friends if friend["user_id"] in emails]
    failed = [friend["name"] for friend in friends if friend["user_id"] not in emails]
    return added, failed


def join_names(names):
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def book_and_report(group, suggestion, group_timezone):
    """Send or update the calendar invite, then say in the chat how it went."""
    added, failed = book_dinner(group, suggestion, group_timezone)
    if added:
        message_id = chat.add_message(group["id"], f"Done! The calendar invite is set for {join_names(added)}.")
        save_booking(message_id, suggestion["message_id"])
    if failed:
        chat.add_message(group["id"], f"I couldn't add it for {join_names(failed)}. Please add it yourself.")


def watch_calendars(group_id, friends):
    """Have Composio report changes to these calendars, once per friend."""
    db = get_db()
    watched = {row["user_id"] for row in db.execute("SELECT user_id FROM watched")}
    new = [friend["user_id"] for friend in friends if friend["user_id"] not in watched]
    if not new:
        return
    try:
        with step(group_id, "Watching the calendars for clashes") as result:
            for user_id in new:
                trigger_id = calendars.watch_calendar(user_id)
                db.execute("INSERT OR IGNORE INTO watched (user_id, trigger_id) VALUES (?, ?)", (user_id, trigger_id))
                db.commit()
            result.text = "Watching the calendars, in case something new clashes"
    except Exception:
        logging.exception("Could not watch a calendar")


def find_new_clashes(user_id):
    """After this friend's calendar changed, return the dinners that no longer fit. Each is returned only once."""
    db = get_db()
    clashes = []
    for invite in db.execute("SELECT * FROM invites WHERE user_id = ? AND clash = 0", (user_id,)).fetchall():
        start = datetime.fromisoformat(invite["starts_at"])
        if start < datetime.now(start.tzinfo):
            continue
        if calendars.has_clash(user_id, start, start + DINNER_LENGTH, invite["event_id"]):
            marked = db.execute("UPDATE invites SET clash = 1 WHERE group_id = ? AND clash = 0", (invite["group_id"],))
            db.commit()
            if marked.rowcount:
                clashes.append(invite["group_id"])
    return clashes
