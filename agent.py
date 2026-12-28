import json

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()
client = Anthropic()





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