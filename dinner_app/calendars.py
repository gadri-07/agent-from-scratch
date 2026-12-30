"""Google Calendar, through Composio: busy times, addresses, invites and calendar changes."""

from datetime import datetime
from functools import lru_cache

from composio import Composio

from steps import record_call

# COMPOSIO: connect to Composio, using the API key in .env
composio = Composio()

# SG: 7. Least access. The session only allows these five calendar tools. When I read events, I ask Google for
# just the fields I need, and event names aren't one of them. Claude never sees anyone's events at all.
# The only calendar tools the app can ever run
CALENDAR_TOOLS = [
    "GOOGLECALENDAR_FREE_BUSY_QUERY",
    "GOOGLECALENDAR_EVENTS_LIST",
    "GOOGLECALENDAR_CREATE_EVENT",
    "GOOGLECALENDAR_PATCH_EVENT",
    "GOOGLECALENDAR_GET_CALENDAR",
]
CHANGE_TRIGGER = "GOOGLECALENDAR_GOOGLE_CALENDAR_EVENT_SYNC_TRIGGER"

# Ask Google for these fields only, which leaves out event names and guest lists
EVENT_FIELDS = "items(id,location,start,end,status,transparency,attendees(self,responseStatus))"


# SG: 4. One Composio user per friend. Each friend's Google connection is stored under their own user ID, so
# Sam's calendar and Sofiya's calendar never mix.
@lru_cache
def get_session(user_id):
    # Each friend is a separate Composio user, so their calendars stay separate.
    # Remembered, so each calendar call doesn't create a new session first
    # COMPOSIO: start a session for this friend, with only the calendar tools above
    return composio.create(
        user_id=user_id,
        toolkits=["googlecalendar"],
        tools={"googlecalendar": {"enable": CALENDAR_TOOLS}},
    )


# SG: 5. Signing in to Google. I didn't write any Google sign-in code. I ask Composio for a link, the friend
# signs in there, and Composio keeps the connection and sends them back to my app.
def get_connect_link(user_id, callback_url):
    session = get_session(user_id)
    # COMPOSIO: get the Google sign-in link. Afterwards, Composio sends the friend back to callback_url
    return session.authorize("googlecalendar", callback_url=callback_url).redirect_url


def is_connected(user_id):
    # COMPOSIO: check whether this friend has connected Google Calendar
    calendar = get_session(user_id).toolkits(toolkits=["googlecalendar"]).items[0]
    return bool(calendar.connection and calendar.connection.is_active)


# SG: 6. Running a tool. Every calendar tool goes through this one function: I pass the tool's name and its
# inputs, and Composio calls Google with that friend's connection.
def run_tool(user_id, slug, arguments):
    record_call(slug)
    # COMPOSIO: run the tool with this friend's Google connection
    result = get_session(user_id).execute(slug, arguments=arguments)
    if result.error:
        raise RuntimeError(f"{slug} failed: {result.error}")
    return result.data or {}


def get_account(user_id):
    """Return the ID of the Google account's main calendar, which is its email address. The app never saves it."""
    # COMPOSIO: read the calendar's details, for the account's email address
    data = run_tool(user_id, "GOOGLECALENDAR_GET_CALENDAR", {"calendar_id": "primary"})
    account = data["calendar_data"]["id"]
    if "@" not in account:
        raise RuntimeError("Google didn't say which account this is")
    return account


def get_timezone(user_id):
    """Return the timezone this friend uses in Google Calendar, such as America/Los_Angeles."""
    # COMPOSIO: read the calendar's details, for the timezone
    return run_tool(user_id, "GOOGLECALENDAR_GET_CALENDAR", {"calendar_id": "primary"})["calendar_data"]["timeZone"]


def get_busy_times(user_id, start, end):
    """Return (start, end) pairs for when this friend is busy."""
    # COMPOSIO: get the times this friend is busy
    data = run_tool(user_id, "GOOGLECALENDAR_FREE_BUSY_QUERY", {
        "timeMin": start.isoformat(), "timeMax": end.isoformat(), "items": ["primary"],
    })
    calendar = (data.get("calendars") or {}).get("primary")

    # If a calendar can't be read, stop. Never treat "unknown" as "free"
    if not calendar or calendar.get("errors"):
        raise RuntimeError(f"Could not read a calendar: {(calendar or {}).get('errors')}")

    return [
        (datetime.fromisoformat(busy["start"]), datetime.fromisoformat(busy["end"]))
        for busy in calendar["busy"]
    ]


def get_events(user_id, start, end):
    """Return the events this friend is going to between two times, without their names."""
    # COMPOSIO: get this friend's events, for their addresses and any clashes
    data = run_tool(user_id, "GOOGLECALENDAR_EVENTS_LIST", {
        "timeMin": start.isoformat(), "timeMax": end.isoformat(),
        "singleEvents": True, "orderBy": "startTime", "maxResults": 1000, "fields": EVENT_FIELDS,
    })

    def is_going(event):
        declined = any(
            guest.get("self") and guest.get("responseStatus") == "declined" for guest in event.get("attendees") or []
        )
        return event.get("status") != "cancelled" and not declined

    return [event for event in data.get("items") or [] if is_going(event)]


def get_addresses(user_id, start, end):
    """Return (event end, address) pairs. Skips video links, room names and all-day events."""
    addresses = []
    for event in get_events(user_id, start, end):
        address = " ".join((event.get("location") or "").split())
        event_end = (event.get("end") or {}).get("dateTime")
        if event_end and "," in address and "://" not in address:
            addresses.append((datetime.fromisoformat(event_end), address))
    return addresses


def has_clash(user_id, start, end, dinner_event_id):
    """Is there anything else on this friend's calendar during the dinner?"""
    return any(
        event.get("id") != dinner_event_id and event.get("transparency") != "transparent"
        for event in get_events(user_id, start, end)
    )


def get_event_link(user_id, event_id, start, end):
    """Return the Google Calendar page for this friend's own event, or None if it's no longer there."""
    # COMPOSIO: get the link to the dinner on this friend's calendar
    data = run_tool(user_id, "GOOGLECALENDAR_EVENTS_LIST", {
        "timeMin": start.isoformat(), "timeMax": end.isoformat(),
        "singleEvents": True, "fields": "items(id,htmlLink)",
    })
    links = {event["id"]: event.get("htmlLink") or "" for event in data.get("items") or []}
    link = links.get(event_id, "")
    return link if link.startswith(("https://www.google.com/", "https://calendar.google.com/")) else None


def save_dinner(host_id, emails, title, start, end, timezone, location="", description="", event_id=None):
    """Create one event on the host's calendar with everyone as a guest, or update it. Returns the event's ID.

    emails starts with the host's own address. Google sends the others an invitation.
    """
    details = {
        "summary": title, "location": location, "description": description,
        "timezone": str(timezone), "send_updates": "all",
    }
    if event_id:
        # COMPOSIO: update the dinner that's already on the calendar
        run_tool(host_id, "GOOGLECALENDAR_PATCH_EVENT", details | {
            "calendar_id": "primary", "event_id": event_id, "status": "confirmed", "attendees": emails,
            "start_time": start.isoformat(), "end_time": end.isoformat(),
        })
        return event_id

    # COMPOSIO: create the dinner and invite everyone
    data = run_tool(host_id, "GOOGLECALENDAR_CREATE_EVENT", details | {
        "start_datetime": f"{start:%Y-%m-%dT%H:%M:%S}", "end_datetime": f"{end:%Y-%m-%dT%H:%M:%S}",
        "attendees": emails[1:], "exclude_organizer": False, "create_meeting_room": False,
    })
    return data["response_data"]["id"]


def watch_calendar(user_id):
    """Ask Composio to tell the app when this friend's calendar changes."""
    record_call(CHANGE_TRIGGER)
    # COMPOSIO: start watching this friend's calendar for changes
    return composio.triggers.create(CHANGE_TRIGGER, user_id=user_id, trigger_config={}).trigger_id


# SG: 13. Triggers. Composio also works the other way: it tells my app when a calendar changes. If something
# new clashes with the dinner, Ami looks for another time without being asked.
def listen_for_changes(on_change):
    """Call on_change(user_id) whenever a watched calendar changes."""
    # COMPOSIO: listen for the changes Composio reports
    subscription = composio.triggers.subscribe()

    @subscription.handle(trigger_slug=CHANGE_TRIGGER)
    def handle(event):
        # Only who changed is passed on. The event's details are ignored
        on_change(event["user_id"])

    return subscription
