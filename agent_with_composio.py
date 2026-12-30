import json

from anthropic import Anthropic
from composio import Composio
from composio_anthropic import AnthropicProvider
from dotenv import load_dotenv

load_dotenv()
client = Anthropic()

# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# Tools from Composio. No functions or descriptions to write.
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

composio = Composio(provider=AnthropicProvider())

# A session belongs to one user, so their connected apps stay separate from everyone else's
session = composio.create(
    user_id="demo_user",
    toolkits=["ipinfo_io", "openweather_api", "googlecalendar"],
)
tools = session.tools()

# Composio's tools are general, so tell the LLM what to look up for this task
INSTRUCTIONS = """You recommend the best time to run today.
Use Composio to look up the user's current location, the weather there, and their Google Calendar events.
Look these up instead of asking the user. If an app needs to be connected, give the user the link."""

messages = [
    {"role": "user", "content": "When is the best time to run today?"}
]

# An upper bound in case the agent gets stuck in a loop
MAX_TURNS = 50

for turn in range(MAX_TURNS):
    response = client.messages.create(
        model="claude-opus-5-6",
        max_tokens=2000,
        system=INSTRUCTIONS,
        tools=tools,
        messages=messages,
    )

    # Save the LLM's reply to the conversation
    messages.append({"role": "assistant", "content": response.content})

    # No tool requests means the LLM is done
    if response.stop_reason != "tool_use":
        break

    # Show which tools the LLM asked for
    for block in response.content:
        if block.type == "tool_use":
            print(block.name, "->", json.dumps(block.input))

    # Composio finds and runs every tool the LLM asked for
    results = composio.provider.handle_tool_calls(response=response, session=session)

    tool_results = []

    for result in results:
        # Save the result, labeled with the id of its request
        tool_results.append({
            "type": "tool_result",
            "tool_use_id": result["tool_use_id"],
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
