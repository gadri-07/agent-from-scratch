# Part 2: Connecting an AI Agent to Real Apps, With and Without Composio

In my last blog post, we looked at what an agent is: an LLM calling tools in a loop until a given task is accomplished. We then built one from scratch in Python that answers the question, "When is the best time to run today?", using three tools: location, weather, and calendar. But the tools were mocked, so the data they returned was made up.

This blog post will look into what it takes to make these tool calls return actual data. First, we're going to do it manually ourselves. Then, we're going to use a service like Composio, which makes it easy to add tools for more than 2,000 apps.

| Tool | App | Without Composio | With Composio |
|---|---|---|---|
| `get_location` | IPinfo | Create an account and store a token | Still needs an IPinfo token, but the tool is ready-made |
| `get_weather` | OpenWeather | Create an account and store an API key | Still needs an OpenWeather key, but the tool is ready-made |
| `get_calendar` | Google Calendar | Create a Google Cloud project, set up OAuth, and handle tokens | OAuth app is provided, so the user only signs in and approves |

## Without Composio

### Getting Access to Location and Weather

Location and weather each need an account and a key. OpenWeather comes first because its new keys can take up to 2 hours to become active.

**OpenWeather**

1. Sign up for the free plan at [openweathermap.org](https://openweathermap.org). It includes a 5-day forecast, which is enough here.
2. Copy the API key from the **API keys** page of the account.
3. Wait for the key to become active. Until then, every request fails with the same error as a wrong key, even though nothing is wrong with the code:

   ```
   {"cod":401, "message": "Invalid API key. Please see https://openweathermap.org/faq#error401 for more info."}
   ```

**IPinfo**

1. Sign up for the free plan at [ipinfo.io](https://ipinfo.io).
2. Copy the token from the dashboard.

Both go in the `.env` file, each on its own line, so they stay out of the code:

```
OPENWEATHER_API_KEY=<openweather_api_key>
IPINFO_TOKEN=<ipinfo_token>
```

### Writing the Location and Weather Tools

With the keys saved, the mocked functions can call the real APIs. These imports go at the top of the file:

```python
import os
from datetime import datetime, timedelta, timezone

import requests
```

`get_location` asks IPinfo which city the internet connection is in:

```python
def get_location():
    response = requests.get(
        "https://ipinfo.io/json",
        headers={"Authorization": f"Bearer {os.environ['IPINFO_TOKEN']}"},
    )
    return response.json()["city"]
```

`get_weather` takes more work. OpenWeather returns times in UTC and far more data than the LLM needs, so the code converts the times and keeps only three fields:

```python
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
```

Even these two simple APIs work differently. IPinfo takes its token in a header, while OpenWeather takes its key in the URL. Each one also returns data in its own format. The agent loop from the last post doesn't change at all.

### Getting Access to Google Calendar

A calendar is private, so a key isn't enough. Google needs proof that the owner of the calendar gave permission, which is what OAuth is for. This takes setup on Google's website first, then code in the project.

**On Google's website**

1. Create a project in the [Google Cloud console](https://console.cloud.google.com).
2. Enable the **Google Calendar API** for the project.
3. Set up the sign-in screen under **Google Auth Platform**, with an app name, a contact email, and **External** as the audience.
4. Add a Gmail address as a **test user**. Until Google verifies the app, only test users can sign in.
5. Create an **OAuth client** of type **Desktop app**, and download its JSON file as `credentials.json`.

**In the project**

1. Install Google's Python packages.
2. Add `credentials.json` and `token.json` to `.gitignore`.
3. Write the sign-in code. It opens a browser, the user approves read-only calendar access, and the tokens are saved to `token.json`.
4. Replace the mocked `get_calendar` with a call to the Calendar API. The access token expires after about an hour, so the code also has to use the refresh token to get a new one.

**To let other people use it**

- **Verification:** calendar access counts as sensitive, so Google has to review the app before the public can use it without a warning screen.
- **Expiring sign-ins:** while the app is in testing mode, users have to sign in again every 7 days.
- **Token storage:** tokens have to be stored securely and refreshed for every user.

## With Composio

### Installing Composio

Composio needs Python 3.11 or newer. It comes in two packages:

```bash
pip install composio composio_anthropic
```

- `composio` is the main package. It connects to Composio's tools and handles signing in to apps.
- `composio_anthropic` converts those tools into the format Anthropic's API expects, including the `input_schema`. Other LLM providers have their own version of this package.

### Getting a Composio Key

1. Create an account at [dashboard.composio.dev](https://dashboard.composio.dev).
2. Copy the API key from **Settings**.
3. Add it to the `.env` file:

   ```
   COMPOSIO_API_KEY=<composio_api_key>
   ```

### What Composio Gives the Agent

With the packages installed and the key saved, the agent can ask Composio for its tools:

```python
from composio import Composio
from composio_anthropic import AnthropicProvider

composio = Composio(provider=AnthropicProvider())
session = composio.create(user_id="demo_user")
tools = session.tools()
```

This doesn't return a weather or calendar tool. It returns **meta tools**, which the agent uses to find, connect, and run the tools it needs. Sending the LLM descriptions for more than 2,000 apps on every call would be slow and expensive, so it searches for the right ones first.

Composio has seven meta tools. The first six are included by default:

| Meta tool | What it does |
|---|---|
| `COMPOSIO_SEARCH_TOOLS` | Finds the right tool for a task |
| `COMPOSIO_GET_TOOL_SCHEMAS` | Gets that tool's `input_schema` |
| `COMPOSIO_MANAGE_CONNECTIONS` | Gives the user a link to sign in to an app |
| `COMPOSIO_MULTI_EXECUTE_TOOL` | Runs one or more tools |
| `COMPOSIO_REMOTE_BASH_TOOL` | Runs terminal commands on Composio's servers |
| `COMPOSIO_REMOTE_WORKBENCH` | Runs Python code on Composio's servers |
| `COMPOSIO_PROXY_EXECUTE` | Sends a request straight to an app's API when there is no ready-made tool for it (not included by default) |

### Updating the Agent

The three functions, their descriptions, and the `tool_functions` dictionary can all be deleted. Three things replace them.

**1. A session limited to three apps.** Without a limit, the agent can pick any app. In one test, it chose Google Maps and AccuWeather.

```python
session = composio.create(
    user_id="demo_user",
    toolkits=["ipinfo_io", "openweather_api", "googlecalendar"],
)
tools = session.tools()
```

**2. Instructions for the LLM.** These are passed to `client.messages.create` as `system=INSTRUCTIONS`:

```python
INSTRUCTIONS = """You recommend the best time to run today.
Use Composio to look up the user's current location, the weather there, and their Google Calendar events.
Look these up instead of asking the user. If an app needs to be connected, give the user the link."""
```

**3. One line that runs the tools.** Composio finds and runs every tool the LLM asked for:

```python
results = composio.provider.handle_tool_calls(response=response, session=session)
```

The rest of the loop stays the same: send the results back, and stop when the LLM no longer asks for tools.

### Connecting the Apps

The first time the agent runs, none of the apps are connected yet. It searches for the tools it needs, notices the missing connections, and replies with a sign-in link for each app (links shortened here):

```
COMPOSIO_SEARCH_TOOLS -> {"queries": [{"use_case": "get the user's current location"}, {"use_case": "get today's hourly weather forecast for a location"}, {"use_case": "list today's events from Google Calendar"}], "session": {"generate_id": true}}
COMPOSIO_MANAGE_CONNECTIONS -> {"toolkits": ["ipinfo_io", "openweather_api", "googlecalendar"], "session_id": "gain"}
I can't recommend a time yet, because the three apps I need aren't connected. Please open each link to connect them:

1. **Location:** [Connect IPinfo](https://connect.composio.dev/link/...)
2. **Weather:** [Connect OpenWeather](https://connect.composio.dev/link/...)
3. **Calendar:** [Connect Google Calendar](https://connect.composio.dev/link/...)

IPinfo and OpenWeather may ask for an API key, which you can get from your account on each site. The links expire in 10 minutes, so if one runs out, I can send a new one.

Reply "done" when you're finished. I'll then check today's forecast against your calendar and suggest the best time to run.
```

### The Result

Composio saves the connections under the `user_id`, so the next run goes straight to looking things up. Here is the answer, with personal details removed:

```
**Run now, around 7:00–8:00 PM.** It's about 6:50 PM in San Francisco, and your calendar is clear for the rest of tonight.

- **Weather:** It's dry, about 12°C (53°F), with broken clouds and light wind. The chance of rain is about 2%.
- **Later tonight:** It should stay dry, cooling to about 11°C (51°F) by 10 PM, so a later start works too.
- **Light:** The sun set at 4:57 PM, so choose a well-lit route and wear something reflective.

[...]

**San Francisco is my best guess at your location.** The IP lookup returned a data centre in Virginia, so I went by your calendar. [...]
```

The weather and the calendar are now real. The location is a different story, which leads to the lessons below.

## What I Learned

**Composio helped most with the calendar.** One sign-in replaced most of the OAuth steps listed earlier, which I decided not to build by hand. Location and weather still needed their own accounts and keys, so the savings there were in the code, not the sign-ups.

**General tools need instructions.** In the first version, tool descriptions like "Get the user's calendar events for today" told the LLM what it could look up. Composio's meta tools are general, so without `INSTRUCTIONS`, the agent used no tools and replied, "Where are you?"

**It matters where a tool runs.** The hand-built `get_location` ran on my laptop and returned a nearby city. The Composio version ran on Composio's servers, so it returned a data center in Virginia. The agent noticed and worked out the city from the calendar, but that was still a guess. A better fix would be to send the laptop's IP address to the lookup.

**Less code also means less control.** I wrote no API code for the Composio version, but the agent chose its own steps. It took longer routes than I would have written, such as checking the weather in three other cities before settling on the right one.

## What's Next

This agent works for one person. The next step is one that works for a group. **Friend Concierge** puts the same loop in a group chat, where an agent named Ami compares everyone's calendars, suggests a restaurant between them, and sends the invite once everyone agrees. Each friend gets their own `user_id`, so their calendars stay separate.

The code is [on GitHub](https://github.com/gadri-07/agent-from-scratch).
