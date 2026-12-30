"""Finds restaurants between everyone, using Google Maps and OpenWeather through Composio."""

import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
from functools import lru_cache
from hashlib import sha256
from math import asin, cos, radians, sin, sqrt
from pathlib import Path
from time import time

import calendars
from steps import in_parallel, record_call

# The app's own connections, shared by every dinner. Set up once with connect_app.py
# Google Maps needs no connection if Instant is on: Composio runs it and charges the project's balance
APP_USER = "demo_user"
APP_TOOLS = {
    "google_maps": {"enable": [
        "GOOGLE_MAPS_TEXT_SEARCH", "GOOGLE_MAPS_GEOCODE_LOCATION",
    ]},
    "openweather_api": {"enable": ["OPENWEATHER_API_GET5_DAY_FORECAST"]},
}

DAYS_TO_LOOK_BACK = 14
MAX_KM_APART = 60

# Maps calls cost money, so their answers are kept in a file of their own, even when the app restarts
SAVED_RESULTS = Path(__file__).parent / "data" / "maps_results.db"
DAYS_TO_KEEP = 30


@lru_cache
def get_session():
    # COMPOSIO: start a session for the app itself, with only the Maps and weather tools above
    return calendars.composio.create(user_id=APP_USER, toolkits=list(APP_TOOLS), tools=APP_TOOLS)


def run_tool(slug, arguments):
    record_call(slug)
    # COMPOSIO: run the tool
    result = get_session().execute(slug, arguments=arguments)
    if result.error:
        raise RuntimeError(f"{slug} failed: {result.error}")
    return result.data or {}


def run_saved(slug, arguments):
    """Like run_tool, but asks Google only once for the same thing."""
    # The question is stored as a hash, so nobody's address is written down
    key = sha256(json.dumps([slug, arguments], sort_keys=True).encode()).hexdigest()
    with closing(sqlite3.connect(SAVED_RESULTS)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS results (key TEXT PRIMARY KEY, data TEXT NOT NULL, saved_at REAL NOT NULL)")
        saved = db.execute(
            "SELECT data FROM results WHERE key = ? AND saved_at > ?", (key, time() - DAYS_TO_KEEP * 24 * 60 * 60)
        ).fetchall()
        if saved:
            return json.loads(saved[0][0])
        data = run_tool(slug, arguments)
        if data:
            db.execute("INSERT OR REPLACE INTO results (key, data, saved_at) VALUES (?, ?, ?)", (key, json.dumps(data), time()))
            db.commit()
        return data


# ---------- Where is everyone? ----------

def pick_address(addresses, dinner_start):
    """Where a friend will be before dinner that day. Otherwise, the place they go most."""
    same_day = [
        (end, address) for end, address in addresses
        if end <= dinner_start and end.astimezone(dinner_start.tzinfo).date() == dinner_start.date()
    ]
    if same_day:
        return max(same_day)[1]
    counts = Counter(address for end, address in addresses)
    return counts.most_common(1)[0][0] if counts else None


def locate(place):
    """Turn an address or area into (latitude, longitude)."""
    # COMPOSIO: look up the address on Google Maps, unless the answer is saved
    found = run_saved("GOOGLE_MAPS_TEXT_SEARCH", {
        "textQuery": place, "fieldMask": "places.location", "maxResultCount": 1,
    }).get("places")
    return (found[0]["location"]["latitude"], found[0]["location"]["longitude"]) if found else None


def km_between(a, b):
    lat1, lon1, lat2, lon2 = map(radians, (*a, *b))
    return 12742 * asin(sqrt(sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2))


def name_area(point):
    """Return the neighborhood at this point, or the city if it has no neighborhood name."""
    # COMPOSIO: ask Google Maps what's at this point, unless the answer is saved
    found = run_saved("GOOGLE_MAPS_GEOCODE_LOCATION", {"latitude": point[0], "longitude": point[1]}).get("results") or []
    for kind in ("neighborhood", "sublocality", "locality"):
        for result in found:
            if kind in (result.get("types") or []):
                return result["formattedAddress"]
    return None


# SG: 9. Finding a spot between everyone. The code uses the places in their calendar events to work out the
# middle. Claude only gets the name of the area, never anyone's address.
def find_area(user_ids, dinner_start):
    """Work out an area between the friends. Addresses stay in here: the LLM only gets the area's name."""
    since = datetime.now(dinner_start.tzinfo) - timedelta(days=DAYS_TO_LOOK_BACK)

    def find_address(user_id):
        return pick_address(calendars.get_addresses(user_id, since, dinner_start), dinner_start)

    addresses = [address for address in in_parallel(find_address, user_ids) if address]
    different = list(set(addresses))  # friends at the same place need only one lookup
    located = dict(zip(different, in_parallel(locate, different)))
    points = [located[address] for address in addresses if located[address]]
    if not points:
        raise LookupError("The calendars don't show where anyone will be. Ask the group which neighborhood suits them.")
    if any(km_between(a, b) > MAX_KM_APART for a in points for b in points):
        raise LookupError("The friends are too far apart for a halfway point. Ask the group which area suits them.")

    # Rounded to about a kilometer
    middle = tuple(round(sum(values) / len(points), 2) for values in zip(*points))
    name = name_area(middle)
    if not name:
        raise LookupError("Couldn't name the area between everyone. Ask the group which neighborhood suits them.")
    return {
        "name": name, "points": points,
        "covers_everyone": len(points) == len(user_ids),
    }


# ---------- Restaurants and weather ----------

def is_open(place, start):
    """Is it open when dinner starts, and for at least another hour? Unknown hours count as closed."""
    week = 7 * 24 * 60
    arrive = ((start.weekday() + 1) % 7) * 24 * 60 + start.hour * 60 + start.minute  # Google's week starts on Sunday
    for period in (place.get("regularOpeningHours") or {}).get("periods") or []:
        if "close" not in period:
            return True  # open 24 hours
        opens, closes = (
            p.get("day", 0) * 24 * 60 + p.get("hour", 0) * 60 + p.get("minute", 0)
            for p in (period["open"], period["close"])
        )
        if (arrive - opens) % week + 60 <= (closes - opens) % week:
            return True
    return False


def get_forecast(point, start):
    """The weather at dinner time. OpenWeather only looks five days ahead."""
    # COMPOSIO: get the weather forecast
    data = run_tool("OPENWEATHER_API_GET5_DAY_FORECAST", {"lat": point[0], "lon": point[1], "units": "metric"})
    closest = min(data["list"], key=lambda forecast: abs(forecast["dt"] - start.timestamp()))
    if abs(closest["dt"] - start.timestamp()) > 3 * 60 * 60:
        return None
    celsius = closest["main"]["temp"]
    return {
        "summary": closest["weather"][0]["description"],
        "temperature": f"{round(celsius * 9 / 5 + 32)}°F / {round(celsius)}°C",
        "chance_of_rain": f"{round(closest.get('pop', 0) * 100)}%",
    }


def search_restaurants(food, area_name):
    """One Maps search. The results are reused for other dinner times, because the opening hours are in them."""
    # COMPOSIO: search Google Maps for restaurants, unless the answer is saved
    return run_saved("GOOGLE_MAPS_TEXT_SEARCH", {
        "textQuery": f"{food} restaurant in {area_name}",
        "fieldMask": "places.id,places.displayName,places.formattedAddress,places.rating,places.userRatingCount,"
                     "places.googleMapsUri,places.businessStatus,places.regularOpeningHours,places.location",
        "maxResultCount": 20,
    }).get("places") or []


def get_point(place):
    return place["location"]["latitude"], place["location"]["longitude"]


def pick_open(found, area, start):
    """Keep the restaurants that are open at dinner time, closest to everyone first. Makes no calls."""
    restaurants = []
    for place in found:
        if place.get("businessStatus", "OPERATIONAL") != "OPERATIONAL" or not is_open(place, start):
            continue
        restaurant = {
            "name": place["displayName"]["text"],
            "address": place["formattedAddress"],
            "rating": place.get("rating"),
            "reviews": place.get("userRatingCount"),
            "link": place.get("googleMapsUri", ""),
        }
        if area["covers_everyone"]:
            # A straight line is close enough, and unlike driving times it needs no Maps call
            farthest = max(km_between(point, get_point(place)) for point in area["points"])
            restaurant["km_for_whoever_is_farthest"] = round(farthest, 1)
        restaurants.append(restaurant)
    restaurants.sort(key=lambda r: r.get("km_for_whoever_is_farthest", 0))
    return restaurants[:8]
