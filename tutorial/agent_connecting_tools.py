import json
import os
from datetime import datetime, timedelta, timezone

import requests
from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()
client = Anthropic()





# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# Tools the agent can call. Responses are mocked for now.
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

def get_location():
    response = requests.get(
        "https://ipinfo.io/json",
        headers={"Authorization": f"Bearer {os.environ['IPINFO_TOKEN']}"},
    )
    return response.json()["city"]

def get_weather(city):
    response = requests.get(
        "https://api.openweathermap.org/data/2.5/forecast",
        params={
            "q": city,
            "units": "metric",
            "cnt": 8,  # 8 entries, 3 hours apart = the next 24 hours
            "appid": os.environ["OPENWEATHER_API_KEY"],
        },
        timeout=10,
    )
    response.raise_for_status()
    data = response.json()

    # OpenWeather uses UTC, so convert to the city's local time
    city_timezone = timezone(timedelta(seconds=data["city"]["timezone"]))

    forecast = []
    for entry in data["list"]:
        local_time = datetime.fromtimestamp(entry["dt"], city_timezone)
        forecast.append({
            "time": local_time.strftime("%Y-%m-%d %H:%M"),
            "temp_c": entry["main"]["temp"],
            "conditions": entry["weather"][0]["description"],
        })

    return {"city": data["city"]["name"], "forecast": forecast}

# Still mocked. Connecting Google Calendar needs OAuth, because a calendar is private
# and Google needs proof that its owner gave permission. It would take:
#
# On Google's website:
#   1. Create a project in the Google Cloud console
#   2. Enable the Google Calendar API for the project
#   3. Set up the sign-in screen (app name, contact email, external audience)
#   4. Add a test user, since only test users can sign in until Google verifies the app
#   5. Create a desktop OAuth client and download its credentials.json
#
# In the code:
#   6. Install Google's Python packages
#   7. Keep credentials.json and token.json out of git
#   8. Open a browser so the user can sign in and approve read-only access
#   9. Save the access token and refresh token to token.json
#  10. Get a new access token when the old one expires, after about an hour
#  11. Call the Calendar API and convert its events to the format below
#
# To let other people use it:
#  12. Get the app verified by Google, since calendar access counts as sensitive
#  13. Store and refresh tokens securely for every user
def get_calendar():
    return [
        {"title": "Team standup", "start": "08:00", "end": "09:30"},
        {"title": "Lunch with Alex", "start": "12:30", "end": "13:30"},
    ]


# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# Tool descriptions. This is what the LLM sees.
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

tools = [
    {
        "name": "get_weather",
        "description": "Get today's weather forecast for a city. Returns the temperature in Celsius and the conditions at several times of day.",
        "input_schema": {
            "type": "object",
            "properties": {
                "city": {
                    "type": "string",
                    "description": "The name of the city, e.g. San Francisco",
                },
            },
            "required": ["city"],
        },
    },
    {
        "name": "get_location",
        "description": "Get the city the user is currently in. Use this when you need the user's location and they haven't told you.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_calendar",
        "description": "Get the user's calendar events for today. Returns each event's title, start time and end time. The user is busy during these events.",
        "input_schema": {"type": "object", "properties": {}},
    },
]

tool_functions = {
    "get_location": get_location,
    "get_weather": get_weather,
    "get_calendar": get_calendar,
}

messages = [
    {"role": "user", "content": "When is the best time to run today?"}
]

# An upper bound in case the agent gets stuck in a loop
MAX_TURNS = 50

for turn in range(MAX_TURNS):
    response = client.messages.create(
        model="claude-opus-5-6",
        max_tokens=2000,
        tools=tools,
        messages=messages,
    )

    # Save the LLM's reply to the conversation
    messages.append({"role": "assistant", "content": response.content})

    # No tool requests means the LLM is done
    if response.stop_reason != "tool_use":
        break

    tool_results = []

    for block in response.content:
        if block.type == "tool_use":
            tool_name = block.name
            tool_input = block.input

            # find the function that matches the name the LLM sent
            tool_function = tool_functions[tool_name]

            # ** turns {"city": "San Francisco"} into city="San Francisco"
            result = tool_function(**tool_input)

            print(tool_name, "->", result)

            # Save the result, labeled with the id of its request
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": json.dumps(result),
            })

    # Send the results back
    messages.append({"role": "user", "content": tool_results})
else:
    print(f"Stopped: the agent may be stuck in a loop. No answer reached after {MAX_TURNS} turns.")

# Print the final answer
for block in response.content:
    if block.type == "text":
        print(block.text)