# Friend Concierge

![The Friend Concierge landing page, with Ami, a smiling blue circle, waving hello](images/landing-page.png)

A group chat where an AI agent plans dinners with friends. The agent, Ami, connects to everyone's calendars, finds a time they're all free, suggests a restaurant between them, and sends the invite once everyone's in.

It's built with Claude and [Composio](https://composio.dev), which connects Ami to Google Calendar, Google Maps and OpenWeather.

[Run the app](#run-the-app) · [Build an agent from scratch](#build-an-agent-from-scratch)

## Run the app

Needs Python 3.13.

**1. Install it**

```bash
git clone https://github.com/gadri-07/agent-from-scratch.git
cd agent-from-scratch
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**2. Add two keys** to a new `.env` file in the project folder, from the [Claude Console](https://platform.claude.com/settings/keys) and the [Composio dashboard](https://dashboard.composio.dev):

```
ANTHROPIC_API_KEY=
COMPOSIO_API_KEY=
```

**3. Connect Google Maps and OpenWeather.** This is done once for the whole app.

> [!NOTE]
> Turn on **Instant** in the Composio project's settings first. It lets Ami search Google Maps without a sign-in, and costs about 10 cents for the first plan.

```bash
python dinner_app/connect_app.py
```

Answer `y` when it asks if Instant is on. Then open the link it prints for OpenWeather, which asks for a free [API key](https://home.openweathermap.org/api_keys).

**4. Start the app**

```bash
python dinner_app/app.py
```

Open http://localhost:5050, click **Let's get started**, and create a group. Join with a name and connect a Google Calendar. Then open the group's link in a private window and join as a second friend with another Google account. Ami starts planning as soon as the second calendar is connected.

## Build an agent from scratch

This is how Friend Concierge came together, one step at a time: first the agent loop, then real tools, then Composio, and finally the full app.

For the full walkthrough, read [Part 1](tutorial/part-1-build-an-agent-from-scratch.md) on the agent loop and [Part 2](tutorial/part-2-connect-real-apps.md) on connecting real apps.

[The agent loop](#1-the-agent-loop) · [Real tools](#2-real-tools) · [Composio](#3-composio) · [Friend Concierge](#4-friend-concierge)

### 1. The agent loop

An LLM can't check a calendar or look up the weather by itself. It can only ask for a tool. An agent is a loop around that:

1. Send the LLM a question and a list of tools.
2. If it asks for a tool, run it and send back the result.
3. Repeat until it stops asking for tools and answers.

[`agent.py`](tutorial/agent.py) does this for one question: "When is the best time to run today?" The tools return made-up data for now, to keep the focus on the loop.

```bash
python tutorial/agent.py
```

### 2. Real tools

[`agent_connecting_tools.py`](tutorial/agent_connecting_tools.py) uses the same loop, but connects the tools by hand:

- **Location:** one request to IPinfo.
- **Weather:** one request to OpenWeather, then some code to tidy up the result.
- **Calendar:** still made up. A calendar is private, so Google needs proof that its owner gave permission. That takes about 13 steps, all listed in the file, from creating a Google Cloud project to storing and refreshing tokens for every user.

The loop was the easy part. Connecting real apps is where the work is.

This step needs two more keys in `.env`, from the [IPinfo dashboard](https://ipinfo.io/dashboard/token) and [OpenWeather](https://home.openweathermap.org/api_keys):

```
IPINFO_TOKEN=
OPENWEATHER_API_KEY=
```

```bash
python tutorial/agent_connecting_tools.py
```

### 3. Composio

[`agent_with_composio.py`](tutorial/agent_with_composio.py) asks the same question with the same loop, but Composio provides the tools:

```python
session = composio.create(
    user_id="demo_user",
    toolkits=["ipinfo_io", "openweather_api", "googlecalendar"],
)
tools = session.tools()
```

This replaces all the tool functions and descriptions from the last step. The calendar is real now too: if it isn't connected yet, the agent replies with a sign-in link, and Composio takes care of the permission and the tokens.

The `user_id` matters. Each user has their own connections, so one person's calendar stays separate from everyone else's. That's what makes an app for a group of friends possible.

```bash
python tutorial/agent_with_composio.py
```

### 4. Friend Concierge

[`dinner_app/`](dinner_app) is a Flask app that puts the agent in a group chat. Every week, Ami looks at the friends' calendars and recommends a time and place they can meet for dinner. Nobody has to ask, but anyone can message Ami to change the plan.

```mermaid
flowchart TD
    friends["Friends' browsers<br/>Join, chat and vote"]

    subgraph app["Friend Concierge"]
        chat["Group chat<br/>Flask and SQLite"]
        planner["Weekly planner<br/>Starts every Monday"]
        loop["Ami's agent loop<br/>Runs the tools the LLM asks for"]
        rules["Tools and rules<br/>Plain Python code"]
    end

    claude["Claude Opus 5.6<br/>Chooses and writes"]
    composio["Composio<br/>Sign-ins, tool calls and triggers"]
    calendar["Google Calendar<br/>One connection per friend"]
    maps["Google Maps<br/>Area and restaurants"]
    weather["OpenWeather<br/>Dinner-time forecast"]

    friends <--> chat
    planner --> loop
    chat <--> loop
    loop <--> claude
    loop <--> rules
    chat -->|"everyone votes yes"| rules
    rules <--> composio
    composio -->|"a calendar changed"| chat
    composio <--> calendar
    composio <--> maps
    composio <--> weather
```

**How a dinner gets planned**

1. **Connect.** Each friend is a separate Composio user. `session.authorize()` returns a Google sign-in link, and Composio stores the connection.
2. **Find a time.** `GOOGLECALENDAR_FREE_BUSY_QUERY` runs once per friend, and Python works out when they're all free.
3. **Find a place.** The code reads event locations with `GOOGLECALENDAR_EVENTS_LIST`, turns them into coordinates with Google Maps, and averages them to find the middle. It then searches there for restaurants that are open, and checks the forecast with OpenWeather.
4. **Vote.** Ami posts a suggestion and everyone votes. A thumbs down starts the agent again.
5. **Send the invite.** Once everyone's in, `GOOGLECALENDAR_CREATE_EVENT` creates one event with the whole group on it.
6. **Watch for changes.** A Composio trigger tells the app when a calendar changes. If something clashes with the dinner, Ami looks for another time.

**What the LLM does, and what the code does**

Claude Opus 5.6 runs in the same loop as `agent.py`, with three tools: `get_shared_free_times`, `find_restaurants` and `suggest_dinner`. It decides what to suggest and what to say. The code handles what has to be exact or private: comparing calendars, counting votes and sending invites. It also rejects any time or restaurant that didn't come from a tool.

**What the model sees:** friends' names, the chat, the votes, the times everyone is free, and the restaurant and weather results, all sent through Anthropic's API. Calendar events, the addresses in them, email addresses and each person's busy times are never sent to it.

## Conclusion

Dinner is only the starting point. With more apps connected, Ami could:

- **Book the table** with [OpenTable](https://docs.composio.dev/toolkits/open_table).
- **Plan around an event** by searching [Ticketmaster](https://docs.composio.dev/toolkits/ticketmaster) for concerts, games and shows in the city.
- **Split the bill** by adding the dinner to the group's [Splitwise](https://docs.composio.dev/toolkits/splitwise).
- **Celebrate the wins** by spotting a friend's first marathon on [Strava](https://docs.composio.dev/toolkits/strava) or a big launch on [GitHub](https://docs.composio.dev/toolkits/github), and planning the dinner around it.

Composio connects to [more than 2,000 apps](https://docs.composio.dev/toolkits) and takes care of the sign-ins, tokens and API calls. Adding one to Friend Concierge is mostly a matter of giving Ami a new tool, not building another integration from scratch.
