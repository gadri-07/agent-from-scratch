




# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# Tools the agent can call. Responses are mocked for now.
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

def get_location():
    return "San Francisco"

def get_weather(city):
    # hardcoded for now, so every city gets the same forecast
    return {
        "city": city,
        "forecast": [
            {"time": "08:00", "temp_c": 14, "conditions": "sunny"},
            {"time": "12:00", "temp_c": 27, "conditions": "sunny"},
            {"time": "17:00", "temp_c": 17, "conditions": "cloudy"},
            {"time": "20:00", "temp_c": 12, "conditions": "heavy rain"},
        ],
    }

def get_calendar():
    return [
        {"title": "Team standup", "start": "08:00", "end": "09:30"},
        {"title": "Lunch with Alex", "start": "12:30", "end": "13:30"},
    ]

