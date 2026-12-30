const groupUrl = document.currentScript.dataset.url;
const byId = (id) => document.getElementById(id);

// Make an element. Text is set with textContent, so nobody's message can run as code
function make(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  return element;
}

// ---------- Who's in, and the invite link ----------

function showFriends(friends) {
  byId("friends").replaceChildren(...friends.map((friend) => {
    const item = make("li");
    const status = friend.connected ? "Calendar connected" : "Not connected yet";
    item.append(make("span", "", friend.name), " ", make("span", friend.connected ? "status done" : "status", status));
    return item;
  }));
  if (!byId("chat")) return;
  const connected = friends.filter((friend) => friend.connected).length;
  byId("friend-count").textContent = friends.length === 1 ? "1 friend" : `${friends.length} friends`;
  byId("calendar-count").textContent = connected === 1 ? "1 calendar" : `${connected} calendars`;
}

byId("copy").addEventListener("click", async () => {
  byId("link").select();
  try {
    await navigator.clipboard.writeText(byId("link").value);
    byId("copy").textContent = "Copied";
    setTimeout(() => (byId("copy").textContent = "Copy link"), 2000);
  } catch { /* the link stays selected, so it can be copied by hand */ }
});

// ---------- The chat ----------

function voteButton(message, choice, label, emoji) {
  const mine = message.suggestion.votes.find((vote) => vote.mine);
  const button = make("button", "vote", emoji);
  button.type = "button";
  button.setAttribute("aria-label", label);
  button.setAttribute("aria-pressed", String(!!mine && mine.thumbs_up === (choice === "up")));
  button.addEventListener("click", () => post("vote", { message_id: message.id, vote: choice }));
  return button;
}

function showPlace(place) {
  const box = make("div", "place");
  const name = make(place.link.startsWith("https://") ? "a" : "span", "", place.name);
  if (name.tagName === "A") Object.assign(name, { href: place.link, target: "_blank", rel: "noopener" });
  box.append(name, make("span", "details", place.address), make("span", "details", place.rating && `★ ${place.rating}`));
  return box;
}

function showSuggestion(message) {
  const { when, place, votes, agreed, open } = message.suggestion;
  const card = make("div", agreed ? "suggestion agreed" : open ? "suggestion" : "suggestion closed");
  card.append(make("strong", "", when));
  if (place) card.append(showPlace(place));
  if (votes.length) {
    card.append(make("span", "votes", votes.map((vote) => `${vote.thumbs_up ? "👍" : "👎"} ${vote.name}`).join("  ")));
  }
  if (open) {
    const buttons = make("div", "row");
    buttons.append(voteButton(message, "up", "Works for me", "👍"), voteButton(message, "down", "Doesn't work for me", "👎"));
    card.append(buttons);
  }
  return card;
}

// A preview of the calendar event. Clicking it opens it in the reader's calendar, in a new tab
function showEvent(event) {
  const card = make(event.current ? "a" : "div", "event");
  if (event.current) Object.assign(card, { href: `${groupUrl}/event`, target: "_blank", rel: "noopener" });
  const date = make("span", "date");
  date.append(make("span", "month", event.month), make("span", "day", String(event.day)));
  const about = make("span", "about");
  about.append(make("strong", "", event.title), make("span", "details", event.when), make("span", "details", event.place));
  if (event.current) about.append(make("span", "open", "Open in Google Calendar ↗"));
  else if (!event.past) about.append(make("span", "details", "No longer on your calendar at this time"));
  card.append(date, about);
  return card;
}

// What the agent did, with the names of the Composio tools it ran.
// The box has a limited height: it follows the newest step, and scrolling up in it shows the earlier ones
const stepViews = new Map();  // where each box is scrolled to, because the chat is redrawn on every update

function showSteps(steps, key) {
  const list = make("ul", "steps");
  list.dataset.key = key;
  list.tabIndex = 0;
  list.setAttribute("aria-label", "What the agent did");
  list.addEventListener("scroll", () => {
    const view = stepViews.get(key);
    if (!view || !list.isConnected) return;
    if (list.scrollTop < view.top - 1) view.following = false;  // the reader scrolled up
    if (list.scrollHeight - list.scrollTop - list.clientHeight < 8) view.following = true;
    view.top = list.scrollTop;
  });
  list.append(...steps.map((step) => {
    const item = make("li", `step ${step.status}`);
    const mark = make("span", "mark", { done: "✓", failed: "✕" }[step.status]);
    mark.setAttribute("aria-hidden", "true");
    const about = make("span", "about", step.status === "failed" ? `${step.text}: that didn't work` : step.text);
    const tools = Object.entries(step.tools).map(([slug, count]) =>
      make("code", "tool-name", count > 1 ? `${slug} ×${count}` : slug));
    if (step.status === "done" && !tools.length) tools.push(make("code", "tool-name", "saved result, no call needed"));
    const names = make("span", "tool-names");
    names.append(...tools);
    if (tools.length) about.append(names);
    item.append(mark, about);
    return item;
  }));
  return list;
}

function scrollSteps() {
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  for (const list of byId("messages").querySelectorAll(".steps")) {
    const view = stepViews.get(list.dataset.key);
    if (view) list.scrollTop = view.top;
    else stepViews.set(list.dataset.key, { top: 0, following: true });
    if (!view || view.following) list.scrollTo({ top: list.scrollHeight, behavior: view && !calm ? "smooth" : "auto" });
  }
}

// The agent at work: finished steps, the current one, and when the LLM is choosing what to do next
function showWorking(agent, steps) {
  const item = make("li", "agent");
  const working = [...steps];
  if (!steps.some((step) => step.status === "running")) {
    working.push({ text: `${agent} is choosing what to do next`, status: "running", tools: {} });
  }
  item.append(make("span", "sender", agent), showSteps(working, "working"));
  return item;
}

function showMessages({ agent, messages, steps, thinking }) {
  const list = byId("messages");
  list.replaceChildren(...messages.map((message) => {
    const item = make("li", message.kind);
    item.append(make("span", "sender", message.kind === "me" ? "You" : message.sender));
    if (message.steps.length) item.append(showSteps(message.steps, String(message.id)));
    item.append(make("p", "bubble", message.text));
    if (message.suggestion) item.append(showSuggestion(message));
    if (message.event) item.append(showEvent(message.event));
    return item;
  }));
  if (thinking || steps.length) list.append(showWorking(agent, steps));
  else stepViews.delete("working");
  scrollSteps();
  keepAtBottom();
}

// Follow new messages, unless the reader has scrolled up to read older ones
let following = true;
function keepAtBottom() {
  if (following) byId("messages").scrollTop = byId("messages").scrollHeight;
}

function showStart(update) {
  byId("start").hidden = update.started;
  byId("start-hint").textContent = "As soon as two friends have connected a calendar, the agent plans the first dinner. After that, it plans one every Monday.";
}

// ---------- Talking to the server ----------

async function post(path, fields) {
  byId("error").hidden = true;
  try {
    const response = await fetch(`${groupUrl}/${path}`, { method: "POST", body: new URLSearchParams(fields) });
    if (!response.ok) throw new Error(response.status < 500 ? await response.text() : "");
    await refresh();
    return true;
  } catch (error) {
    byId("error").textContent = (error instanceof TypeError ? "" : error.message) || "That didn't go through. Try again.";
    byId("error").hidden = false;
    return false;
  }
}

let shown = null;
async function refresh() {
  const response = await fetch(`${groupUrl}/updates`);
  if (!response.ok) return;
  const text = await response.text();
  if (text === shown) return;
  shown = text;
  const update = JSON.parse(text);
  showFriends(update.friends);
  if (!byId("chat") || !update.messages) return;
  showMessages(update);
  showStart(update);
}

if (byId("chat")) {
  const list = byId("messages");
  list.addEventListener("scroll", () => {
    following = list.scrollHeight - list.scrollTop - list.clientHeight < 60;
  });
  new ResizeObserver(keepAtBottom).observe(list);

  byId("send").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = byId("text");
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    if (!(await post("messages", { text })) && !input.value) input.value = text;
  });
}

refresh().catch(() => {});
setInterval(() => refresh().catch(() => {}), 2000);
