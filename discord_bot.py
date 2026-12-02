#!/usr/bin/env python3
"""CN-OS Discord bot: chat with the local Qwen model (Ollama). Nothing leaves the laptop except the
Discord messages themselves. Answers only the owner, only in the configured channels (and DMs).

Conversation history lives in data/bot.db (SQLite). Long-term memory builds on the same database.
"""
import asyncio
import json
import sqlite3
import subprocess
import time
import urllib.request
from pathlib import Path

import discord

import bot_memory
from config import CFG

ROOT = Path(__file__).resolve().parent
CONFIG = json.loads((ROOT / "secrets" / "discord.json").read_text())
DB = ROOT / "data" / "bot.db"
OLLAMA = "http://127.0.0.1:11434/api/chat"
MODEL = "qwen3:1.7b"
HISTORY = 10           # recent messages sent with each reply
MAX_REPLY = 1900       # Discord caps messages at 2000 characters
OWNER = CONFIG["user_id"]
CHANNELS = set(CONFIG.get("channel_ids", []))
GUILDS = set(CONFIG.get("guild_ids", []))  # whole servers: every channel and thread in them

SYSTEM = f"""You are Neuromancer, a friendly, concise assistant running fully offline on {CFG['machine']}.
{CFG['owner_about']}
Keep replies short and conversational (usually 1-4 sentences) unless asked for detail. Use plain text or simple
Markdown. If you don't know something, say so; never invent facts. Today is {{today}}.{{memories}}"""

HELP = """**Neuromancer** · local Qwen · nothing goes to the cloud
`!remember <fact>` save something for good (e.g. `!remember I prefer Python over R`)
`!memories` list everything I remember (🧠 on your message = I just learned something)
`!forget <number>` delete one memory · `!forget all confirm` wipe them all
`!reset` start a fresh conversation (memories stay)
`!stocks` post the watchlist briefing to #stocks-update now
`!model` show which models answer (proof it's all local)
`!ping` check I'm alive · `!help` this message
Anything else → chat."""


def db():
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY, channel INTEGER, role TEXT, content TEXT, t REAL)""")
    con.execute("CREATE INDEX IF NOT EXISTS messages_channel ON messages(channel, id)")
    con.execute("""CREATE TABLE IF NOT EXISTS resets (channel INTEGER PRIMARY KEY, after_id INTEGER)""")
    return con


def save(channel, role, content):
    with db() as con:
        con.execute("INSERT INTO messages(channel, role, content, t) VALUES (?, ?, ?, ?)", (channel, role, content, time.time()))


def recent(channel):
    with db() as con:
        row = con.execute("SELECT after_id FROM resets WHERE channel = ?", (channel,)).fetchone()
        after = row[0] if row else 0
        rows = con.execute("SELECT role, content FROM messages WHERE channel = ? AND id > ? ORDER BY id DESC LIMIT ?",
                           (channel, after, HISTORY)).fetchall()
    return [{"role": r, "content": c} for r, c in reversed(rows)]


def reset(channel):
    with db() as con:
        last = con.execute("SELECT COALESCE(MAX(id), 0) FROM messages").fetchone()[0]
        con.execute("INSERT OR REPLACE INTO resets(channel, after_id) VALUES (?, ?)", (channel, last))


def ollama_chat(messages):
    body = {"model": MODEL, "messages": messages, "stream": False, "think": False, "keep_alive": "30m",
            "options": {"num_ctx": 4096, "temperature": 0.6}}
    req = urllib.request.Request(OLLAMA, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)["message"]["content"].strip()


def chunks(text):
    while text:
        if len(text) <= MAX_REPLY:
            yield text; return
        cut = text.rfind("\n", 0, MAX_REPLY)
        cut = cut if cut > 200 else MAX_REPLY
        yield text[:cut]
        text = text[cut:].lstrip()


intents = discord.Intents.default()
intents.message_content = True
client = discord.Client(intents=intents)
busy = asyncio.Lock()  # one generation at a time: this CPU can't do two


@client.event
async def on_ready():
    print(f"{time.strftime('%H:%M:%S')} connected as {client.user} · servers {sorted(GUILDS)} · channels {sorted(CHANNELS)} · DMs", flush=True)


@client.event
async def on_message(msg: discord.Message):
    if msg.author.bot or msg.author.id != OWNER:
        return  # only the owner, silently
    is_dm = isinstance(msg.channel, discord.DMChannel)
    if not is_dm and msg.channel.id not in CHANNELS and (msg.guild is None or msg.guild.id not in GUILDS):
        return
    text = msg.content.strip()
    if not text:
        return
    cmd = text.lower()
    if cmd == "!help":
        return await msg.reply(HELP, mention_author=False)
    if cmd == "!ping":
        return await msg.reply("pong · local Qwen standing by", mention_author=False)
    if cmd == "!stocks":
        await asyncio.to_thread(subprocess.run, ["systemctl", "--user", "start", "--no-block", "ai-news-stocks-now.service"], timeout=10)
        return await msg.reply("Pulling quotes for the watchlist; the briefing lands in #stocks-update in ~30s.", mention_author=False)
    if cmd == "!model":
        def loaded():
            with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=5) as r:
                return [m["name"] for m in json.load(r).get("models", [])]
        try:
            now = await asyncio.to_thread(loaded)
        except Exception:
            now = ["(couldn't reach Ollama)"]
        return await msg.reply(
            f"**All local, nothing sent to cloud AI**\n"
            f"Chat: `{MODEL}` · Fact-saving: `{bot_memory.EXTRACT_MODEL}` · Memory search: `{bot_memory.EMBED_MODEL}`\n"
            f"Endpoint: `{OLLAMA.rsplit('/api', 1)[0]}` (Ollama, on this machine)\n"
            f"Loaded right now: {', '.join(f'`{m}`' for m in now) or 'none (idle)'}", mention_author=False)
    if cmd == "!reset":
        reset(msg.channel.id)
        return await msg.reply("Conversation cleared. Fresh start (long-term memories kept).", mention_author=False)
    if cmd.startswith("!remember"):
        fact = text[len("!remember"):].strip()
        if not fact:
            return await msg.reply("Usage: `!remember I prefer Python over R`", mention_author=False)
        mid, is_new = await asyncio.to_thread(bot_memory.add, fact, "manual")
        return await msg.reply(f"🧠 Saved as #{mid}." if is_new else f"I already know that (#{mid}).", mention_author=False)
    if cmd == "!memories":
        rows = await asyncio.to_thread(bot_memory.all_memories)
        if not rows:
            return await msg.reply("No memories yet. Tell me about yourself, or use `!remember …`.", mention_author=False)
        lines = [f"`#{mid}` {t}{'' if src == 'manual' else ' *(auto)*'}" for mid, t, src, _ in rows]
        for i, part in enumerate(chunks(f"**{len(rows)} memories** · `!forget <number>` to delete\n" + "\n".join(lines))):
            await (msg.reply(part, mention_author=False) if i == 0 else msg.channel.send(part))
        return
    if cmd.startswith("!forget"):
        arg = cmd[len("!forget"):].strip().lstrip("#")
        if arg == "all":
            return await msg.reply("This deletes **every** memory. Type `!forget all confirm` to do it.", mention_author=False)
        if arg == "all confirm":
            n = await asyncio.to_thread(bot_memory.forget)
            return await msg.reply(f"Forgot all {n} memories.", mention_author=False)
        if not arg.isdigit():
            return await msg.reply("Usage: `!forget 12` (numbers from `!memories`).", mention_author=False)
        n = await asyncio.to_thread(bot_memory.forget, int(arg))
        return await msg.reply(f"Forgot #{arg}." if n else f"There's no memory #{arg}.", mention_author=False)

    save(msg.channel.id, "user", text)
    if busy.locked():
        await msg.add_reaction("⏳")  # queued behind another reply
    async with busy:
        async with msg.channel.typing():
            try:
                facts = await asyncio.to_thread(bot_memory.recall, text)
            except Exception:
                facts = []  # memory is a bonus; chat must still work
            mem = (f"\n\nThings you remember about {CFG['owner_name']} (use them naturally when relevant, don't list them):\n"
                   + "\n".join(f"- {f}" for f in facts)) if facts else ""
            messages = [{"role": "system", "content": SYSTEM.format(today=time.strftime("%A, %B %-d, %Y"), memories=mem)}]
            messages += recent(msg.channel.id)
            t0 = time.time()
            try:
                answer = await asyncio.to_thread(ollama_chat, messages)
            except Exception as e:
                return await msg.reply(f"⚠️ Local model error: {type(e).__name__}. Is Ollama running?", mention_author=False)
    save(msg.channel.id, "assistant", answer)
    print(f"{time.strftime('%H:%M:%S')} replied in {time.time() - t0:.0f}s ({len(answer)} chars)", flush=True)
    for i, part in enumerate(chunks(answer or "…")):
        await (msg.reply(part, mention_author=False) if i == 0 else msg.channel.send(part))

    # learn from what the owner said, after replying so it never slows the answer down
    async with busy:
        try:
            learned = await asyncio.to_thread(bot_memory.extract_and_store, text)
        except Exception:
            learned = []
    if learned:
        print(f"{time.strftime('%H:%M:%S')} learned {len(learned)} fact(s)", flush=True)
        await msg.add_reaction("🧠")


if __name__ == "__main__":
    DB.parent.mkdir(exist_ok=True)
    db().close()
    client.run(CONFIG["token"], log_handler=None)
