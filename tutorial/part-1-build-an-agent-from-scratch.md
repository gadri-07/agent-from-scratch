# Part 1: Let's Build an Agent From Scratch to Demystify It

Out of the box, an LLM simply takes in text input, processes it through its network, and produces a text output. For example, if you ask: "If you were Shakespeare, what would you tweet today?" It might respond with: "<i>All the world's a stage, and all the men and women merely content creators.</i>"

But meaningful work is often complex and multistep. It also requires information that is up to date or real-time (something which was not the model's training data). For example, who won the election in your state yesterday?

An LLM by itself would not know information like this. That's where tool calling comes in. Tool calling solves the information problem by extending the access to information and capabilities of an LLM. And running those calls in a loop solves the iteration problem by letting it work through a task over many steps. Put the two together and you have an agent.

An <b>agent</b> is an LLM calling tools in a loop until a given task is accomplished.

Tools connect an LLM to the real world and extend what it can do, such as checking the current weather or a stock price. An LLM knows which tools it can invoke because you give it a list of tools, specifying their names, descriptions, and expected inputs. The LLM responds with which tool it needs, your code runs it, and feeds the results back.

For instance, if you ask an LLM, "Should I wear a jacket outside?", it will ask to run a tool to get the current weather for your location. It will then use the result to respond back: "It's 9 degrees Celsius, so you should wear a light jacket." An LLM by itself could not do this.

The pseudocode for an agent looks something like this:

```
specify a task and a list of available_tools that can be called
track conversation_history, beginning with the task as the first message

loop until the task is accomplished:
    send conversation_history and available_tools to llm
    add the llm's response, including its tool requests, back to conversation_history

    if the model didn't ask for any tools to be called:
        return the model's last response as the final answer

    otherwise, for each tool the model asked to call:
        execute the tool
        append the outcome back to the conversation_history
```

In the pseudocode above, the task is treated as accomplished when the LLM stops asking for tools to get more information. Why? Because code needs some signal for when to stop the agent loop, and "no tool requests" is a good one.

In other words, an LLM always responds in one of two ways:

- **It includes a tool request.** The LLM says, "I need something before I can continue." Your code is responsible for running that tool and sending the result back.
- **It responds with only text.** The LLM isn't asking for anything, so your code has nothing to run and no new information to send back.

In the second case, calling the LLM again would be pointless because there would be no new data to feed it. That ends the agent loop.

## Communicating Available Tools To an LLM

There is a standard of communication, but it can differ by provider (e.g. OpenAI, Anthropic, etc.)

It usually involves sending a description of the tool that communicates the tool's name, what it does, and what inputs the llm has to be provide it.

Here is a template, where everything in `<arrows>` is a placeholder that is replaced with your own values:

<pre><code>{
    <b>"name"</b>: "&lt;tool_name&gt;",
    <b>"description"</b>: "&lt;what it does and returns&gt;",
    <b>"input_schema"</b>: {
        "type": "object",
        "properties": {
            "&lt;input_name&gt;": {"type": "&lt;type&gt;", "description": "&lt;what it is&gt;"}
        },
        "required": ["&lt;input_name&gt;"]
    }
}</code></pre>

The `input_schema` describes the tool's inputs, and it is written for the LLM to read. The LLM can't see the tool's code, so this is how it knows what information to send when it wants to use the tool: what each input is called, what type of value it should be (such as text or a number), and which inputs are required.

The outer `"type": "object"` is always the same, even for a tool with no inputs. It means the inputs are sent as names paired with values, such as `city` paired with `San Francisco`. The types inside `properties` are the ones that change, depending on what each input is:

| Type        | Example value                  |
| ----------- | ------------------------------ |
| `"string"`  | `"San Francisco"`              |
| `"integer"` | `3`                            |
| `"number"`  | `14.5`                         |
| `"boolean"` | `true`                         |
| `"array"`   | `["Mon", "Tue"]`               |
| `"object"`  | `{"lat": 37.8, "lon": -122.4}` |

And here is the template filled in for a tool that looks up a stock price:

<pre><code>{
    <b>"name"</b>: "get_stock_price",
    <b>"description"</b>: "Get the latest price of a stock, in US dollars.",
    <b>"input_schema"</b>: {
        "type": "object",
        "properties": {
            "ticker": {"type": "string", "description": "The stock's symbol, e.g. AAPL"}
        },
        "required": ["ticker"]
    }
}</code></pre>

In plain English, this `input_schema` says: "To use `get_stock_price`, send me a `ticker`, written as text. You must include it." Here is how each part of that sentence appears in the schema:

| Plain English         | In the schema                   |
| --------------------- | ------------------------------- |
| "send me a `ticker`"  | `"properties": {"ticker": ...}` |
| "written as text"     | `"type": "string"`              |
| "you must include it" | `"required": ["ticker"]`        |

If you ask, "How is Apple's stock doing?", the LLM matches your question to the description, sees that the tool needs a ticker, and responds with a request to run `get_stock_price` with `AAPL`.

This format is only partly standardized. The part that describes the inputs follows a widely used standard called JSON Schema. The labels around it depend on the provider: Anthropic calls that part `input_schema`, while OpenAI calls it `parameters`. The idea is the same everywhere: a name, a description, and the expected inputs.

## Building the Agent in Python

Here is the pseudocode from earlier as a working agent. It answers the question, "When is the best time to run today?", using three tools: one for your location, one for the weather, and one for your calendar. The tools return made-up data for now, so the focus stays on how the agent works.

The code has three parts: defining the tools, handling one turn, and repeating that turn in a loop. The full version is [on GitHub](https://github.com/gadri-07/agent-from-scratch).

### 1. Define the tools

Each tool starts as an ordinary Python function:

```python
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
```

The LLM can't see these functions, so each one also gets a description in the format from the previous section. Here is the one for `get_weather`:

```python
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
    # get_location and get_calendar are described the same way
]
```

The LLM asks for a tool by its name, which arrives as text. This dictionary connects each name to the function it refers to:

```python
tool_functions = {
    "get_location": get_location,
    "get_weather": get_weather,
    "get_calendar": get_calendar,
}
```

### 2. Handle one turn

A turn is one call to the LLM, plus running any tools it asks for. First, send the conversation and the tools to the LLM, and save its reply:

```python
messages = [
    {"role": "user", "content": "When is the best time to run today?"}
]

response = client.messages.create(
    model="claude-opus-5-6",
    max_tokens=2000,
    tools=tools,
    messages=messages,
)

# Save the LLM's reply to the conversation
messages.append({"role": "assistant", "content": response.content})
```

Printing the response with `print(response.to_json())` shows what the LLM sent back (shortened to the parts that matter):

```json
{
  "content": [
    {
      "id": "toolu_01EUmfmdFernTvehbjW2HgcN",
      "input": {},
      "name": "get_location",
      "type": "tool_use"
    },
    {
      "id": "toolu_014Bv9HtWLa3YAEzq9CmLPyq",
      "input": {},
      "name": "get_calendar",
      "type": "tool_use"
    }
  ],
  "stop_reason": "tool_use"
}
```

There is no answer yet, only two tool requests. The `stop_reason` says the same thing: the LLM stopped because it is waiting for tool results.

The LLM doesn't run anything itself, so your code runs each tool and sends the results back:

```python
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
```

This prints the result of each tool:

```
get_location -> San Francisco
get_calendar -> [{'title': 'Team standup', 'start': '08:00', 'end': '09:30'}, {'title': 'Lunch with Alex', 'start': '12:30', 'end': '13:30'}]
```

The LLM doesn't remember earlier calls, which is why everything is added to `messages` and the whole list is sent each time.

### 3. Repeat until the LLM is done

One turn isn't enough. If you call the LLM a second time, now with the results in `messages`, it still doesn't answer. It makes another request:

```json
{
  "content": [
    {
      "id": "toolu_01P5bWN1gVF2F3To1J1hyyZJ",
      "input": {
        "city": "San Francisco"
      },
      "name": "get_weather",
      "type": "tool_use"
    }
  ],
  "stop_reason": "tool_use"
}
```

It couldn't ask for the weather in the first turn because it didn't know the city yet. You can't know in advance how many turns a question will take, so the turn goes inside a loop:

```python
# An upper bound in case the agent gets stuck in a loop
MAX_TURNS = 50

for turn in range(MAX_TURNS):
    # ... call the LLM and save its reply (part 2) ...

    # No tool requests means the LLM is done
    if response.stop_reason != "tool_use":
        break

    # ... run the tools and send the results back (part 2) ...
else:
    print(f"Stopped: the agent may be stuck in a loop. No answer reached after {MAX_TURNS} turns.")

# Print the final answer
for block in response.content:
    if block.type == "text":
        print(block.text)
```

The `break` is the stop signal described earlier: no tool requests means the task is treated as accomplished. `MAX_TURNS` is a safeguard in case that signal never comes. The `else` belongs to the `for` loop, and it only runs if the loop reaches the limit without hitting `break`.

Here is the full output:

```
get_location -> San Francisco
get_calendar -> [{'title': 'Team standup', 'start': '08:00', 'end': '09:30'}, {'title': 'Lunch with Alex', 'start': '12:30', 'end': '13:30'}]
get_weather -> {'city': 'San Francisco', 'forecast': [{'time': '08:00', 'temp_c': 14, 'conditions': 'sunny'}, {'time': '12:00', 'temp_c': 27, 'conditions': 'sunny'}, {'time': '17:00', 'temp_c': 17, 'conditions': 'cloudy'}, {'time': '20:00', 'temp_c': 12, 'conditions': 'heavy rain'}]}
**Around 5:00 PM is your best bet.** It should be 17°C and cloudy in San Francisco, and your calendar is clear after 1:30 PM. Try not to start much later, as heavy rain is forecast by 8:00 PM.

**If you prefer mornings, go right after your standup ends at 9:30 AM.** It's 14°C and sunny at 8:00 AM, but warms up quickly, so an earlier start is better.

I'd avoid midday, when it reaches 27°C and sunny, and you have lunch with Alex from 12:30 to 1:30 PM.
```

Nothing in the code says to check the location before the weather. The LLM worked out that order itself, from the question and the tool descriptions.
