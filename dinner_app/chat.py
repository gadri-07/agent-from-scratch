"""Reading and writing the group chat: messages, suggestions and votes."""

from database import get_db


def add_message(group_id, text, user_id=None):
    message = get_db().execute(
        "INSERT INTO messages (group_id, user_id, text) VALUES (?, ?, ?)", (group_id, user_id, text)
    )
    if user_id is None:
        attach_steps(group_id, message.lastrowid)
    get_db().commit()
    return message.lastrowid


def attach_steps(group_id, message_id):
    # The steps the agent just took led to this message, so they're shown with it
    get_db().execute("UPDATE steps SET message_id = ? WHERE group_id = ? AND message_id IS NULL", (message_id, group_id))


def add_suggestion(group_id, text, starts_at, restaurant=None, agreed=False):
    # Saved together, so a suggestion never appears without its time and place
    with get_db() as db:
        message = db.execute("INSERT INTO messages (group_id, text) VALUES (?, ?)", (group_id, text))
        db.execute(
            "INSERT INTO suggestions (message_id, group_id, starts_at, agreed) VALUES (?, ?, ?, ?)",
            (message.lastrowid, group_id, starts_at.isoformat(), int(agreed)),
        )
        attach_steps(group_id, message.lastrowid)
        if restaurant:
            db.execute(
                "INSERT INTO places (message_id, name, address, link, rating) VALUES (?, ?, ?, ?, ?)",
                (message.lastrowid, restaurant["name"], restaurant["address"], restaurant["link"],
                 restaurant["rating"]),
            )


def get_messages(group_id):
    return get_db().execute(
        """SELECT messages.*, friends.name, suggestions.starts_at, suggestions.agreed,
                  places.name AS place_name, places.address AS place_address, places.link AS place_link,
                  places.rating AS place_rating
           FROM messages
           LEFT JOIN friends ON friends.group_id = messages.group_id AND friends.user_id = messages.user_id
           LEFT JOIN suggestions ON suggestions.message_id = messages.id
           LEFT JOIN places ON places.message_id = messages.id
           WHERE messages.group_id = ? ORDER BY messages.id""",
        (group_id,),
    ).fetchall()


def get_votes(group_id):
    """Return the votes on each suggestion: {message_id: [vote, vote]}."""
    votes = {}
    for vote in get_db().execute(
        """SELECT votes.*, friends.name FROM votes
           JOIN suggestions ON suggestions.message_id = votes.message_id
           JOIN friends ON friends.group_id = suggestions.group_id AND friends.user_id = votes.user_id
           WHERE suggestions.group_id = ? ORDER BY friends.rowid""",
        (group_id,),
    ):
        votes.setdefault(vote["message_id"], []).append(vote)
    return votes


def get_latest_suggestion(group_id):
    return get_db().execute(
        """SELECT suggestions.*, places.name AS place_name, places.address AS place_address, places.link AS place_link
           FROM suggestions LEFT JOIN places ON places.message_id = suggestions.message_id
           WHERE group_id = ? ORDER BY suggestions.message_id DESC LIMIT 1""",
        (group_id,),
    ).fetchone()


def get_connected_friends(group_id):
    return get_db().execute(
        "SELECT * FROM friends WHERE group_id = ? AND connected = 1 ORDER BY rowid", (group_id,)
    ).fetchall()


def save_vote(message_id, user_id, thumbs_up):
    get_db().execute(
        """INSERT INTO votes (message_id, user_id, thumbs_up) VALUES (?, ?, ?)
           ON CONFLICT (message_id, user_id) DO UPDATE SET thumbs_up = excluded.thumbs_up""",
        (message_id, user_id, int(thumbs_up)),
    )
    get_db().commit()


def mark_agreed_if_unanimous(group_id, message_id, already_in):
    """The code counts the votes, not the LLM. Returns True only the first time everyone agrees."""
    votes = {vote["user_id"]: vote["thumbs_up"] for vote in get_votes(group_id).get(message_id, [])}
    # Friends already on this week's invite count as a yes, unless they voted against the change
    yes = {user_id for user_id in {*votes, *already_in} if votes.get(user_id, True)}
    if not all(friend["user_id"] in yes for friend in get_connected_friends(group_id)):
        return False
    updated = get_db().execute(
        "UPDATE suggestions SET agreed = 1 WHERE message_id = ? AND agreed = 0", (message_id,)
    )
    get_db().commit()
    return updated.rowcount == 1
