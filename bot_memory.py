"""Long-term memory for the Discord bot, fully local.

Facts live in data/bot.db (table `memories`), each with an all-minilm embedding so the bot can recall
them by meaning. Facts come from `!remember` (exact, trusted) or are extracted automatically from what
the owner says (small model, so they're marked `auto` and can be listed / forgotten).
"""
import json
import sqlite3
import time
import urllib.request
from pathlib import Path

from config import CFG

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "bot.db"
OLLAMA = "http://127.0.0.1:11434"
EMBED_MODEL = "all-minilm"
EXTRACT_MODEL = "gemma3:4b"  # runs after the reply, so the slower-but-smarter model is fine
RECALL_K = 5        # auto-learned facts per reply, picked by relevance
RECALL_MIN = 0.15   # cosine floor for "relevant" (all-minilm scores run low)
MANUAL_CAP = 10     # !remember facts are always included (you said they matter), newest first
DUPLICATE = 0.85   # above this, a new fact is treated as already known


def _con():
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS memories (
        id INTEGER PRIMARY KEY, text TEXT NOT NULL, source TEXT NOT NULL, created REAL, embedding TEXT)""")
    return con


def _post(path, body, timeout=120):
    req = urllib.request.Request(OLLAMA + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def embed(texts):
    return _post("/api/embed", {"model": EMBED_MODEL, "input": texts, "keep_alive": "30m"})["embeddings"]


def _cos(a, b):
    num = sum(x * y for x, y in zip(a, b))
    den = (sum(x * x for x in a) ** 0.5) * (sum(y * y for y in b) ** 0.5)
    return num / den if den else 0.0


def all_memories():
    with _con() as con:
        return con.execute("SELECT id, text, source, created FROM memories ORDER BY id").fetchall()


def add(text, source):
    """Store a fact unless an (almost) identical one exists. Returns (id, is_new)."""
    text = " ".join(text.split())[:300]
    vec = embed([text])[0]
    with _con() as con:
        for mid, emb in con.execute("SELECT id, embedding FROM memories"):
            if _cos(vec, json.loads(emb)) >= DUPLICATE:
                return mid, False
        cur = con.execute("INSERT INTO memories(text, source, created, embedding) VALUES (?, ?, ?, ?)",
                          (text, source, time.time(), json.dumps(vec)))
        return cur.lastrowid, True


def forget(mid=None):
    with _con() as con:
        if mid is None:
            return con.execute("DELETE FROM memories").rowcount
        return con.execute("DELETE FROM memories WHERE id = ?", (mid,)).rowcount


def recall(query):
    """Every !remember fact (capped), plus the auto-learned facts most related to what the owner just said."""
    with _con() as con:
        manual = [t for (t,) in con.execute("SELECT text FROM memories WHERE source = 'manual' ORDER BY id DESC LIMIT ?", (MANUAL_CAP,))]
        auto = con.execute("SELECT text, embedding FROM memories WHERE source = 'auto'").fetchall()
    if not auto:
        return manual
    q = embed([query])[0]
    scored = sorted(((_cos(q, json.loads(e)), t) for t, e in auto), reverse=True)
    return manual + [t for s, t in scored[:RECALL_K] if s >= RECALL_MIN]


EXTRACT = """List the long-term facts that the message below states about its author ({owner}) or about people
in {owner}'s life. Use only information written in the message.
- Keep the specifics: names, places, subjects, topics, dates, deadlines.
- Each fact is one short sentence. Refer to {owner} by name; do not use he/she/his/her for {owner}.
- Skip questions, requests, greetings, and anything about how {owner} feels or what is happening today.
If there are none, return an empty list.

Message: <<<{msg}>>>"""

SCHEMA = {"type": "object", "properties": {"facts": {"type": "array", "items": {"type": "string"}}}, "required": ["facts"]}


def extract_and_store(message):
    """Pull durable facts out of one owner message; returns the newly stored ones."""
    if len(message) < 20 or message.startswith("!"):
        return []
    out = _post("/api/chat", {"model": EXTRACT_MODEL, "stream": False, "keep_alive": "10m", "format": SCHEMA,
                              "messages": [{"role": "user", "content": EXTRACT.format(msg=message[:1500], owner=CFG['owner_name'])}],
                              "options": {"num_ctx": 2048, "temperature": 0}}, timeout=180)
    try:
        facts = json.loads(out["message"]["content"]).get("facts", [])
    except ValueError:
        return []
    new = []
    for f in facts[:4]:
        if isinstance(f, str) and 8 <= len(f) <= 300:
            _, is_new = add(f, "auto")
            if is_new:
                new.append(f)
    return new
