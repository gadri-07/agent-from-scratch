"""Works out when everyone is free. Plain Python, no LLM."""

from datetime import datetime, time, timedelta

import calendars
from steps import in_parallel

DINNER_LENGTH = timedelta(hours=2)
START_TIMES = [time(17, 30), time(18), time(18, 30), time(19), time(19, 30), time(20), time(20, 30)]
MAX_DAYS_AHEAD = 21


# SG: 8. Finding when everyone's free. This is plain Python, not Claude. Comparing times has one right answer,
# so code is more reliable, and it keeps everyone's busy times private.
def find_shared_times(user_ids, first_day, last_day, timezone, now=None, booked=None):
    """Return the dinner start times when every friend is free.

    booked is when this dinner is already on the calendars, so that it doesn't block itself.
    """
    now = now or datetime.now(timezone)
    first_day = max(first_day, now.date())
    last_day = min(last_day, now.date() + timedelta(days=MAX_DAYS_AHEAD))
    if first_day > last_day:
        return []

    start = datetime.combine(first_day, time(0), timezone)
    end = datetime.combine(last_day + timedelta(days=1), time(0), timezone)

    # Ask for everyone's busy times at once, each through their own connection
    results = in_parallel(lambda user_id: calendars.get_busy_times(user_id, start, end), user_ids)
    busy_times = [busy for friend_busy in results for busy in friend_busy]
    if booked:
        busy_times = [busy for busy in busy_times if busy != (booked, booked + DINNER_LENGTH)]

    shared = []
    day = first_day
    while day <= last_day:
        for start_time in START_TIMES:
            dinner_start = datetime.combine(day, start_time, timezone)
            dinner_end = dinner_start + DINNER_LENGTH
            overlaps = any(
                busy_start < dinner_end and busy_end > dinner_start
                for busy_start, busy_end in busy_times
            )
            if dinner_start > now and not overlaps:
                shared.append(dinner_start)
        day += timedelta(days=1)
    return shared


def describe_time(moment):
    return f"{moment.hour % 12 or 12}:{moment:%M %p}"


def describe(moment):
    """Turn a datetime into text like 'Thursday, December 31 at 7:00 PM'."""
    return f"{moment:%A, %B} {moment.day} at {describe_time(moment)}"
