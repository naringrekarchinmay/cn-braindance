#!/usr/bin/env python3
"""Fetch the last 24h of AI news from RSS/Atom feeds, summarize with a local
Ollama model, and write site/news.json for the web page / iOS app.

Standard library only. Summaries are cached by URL so reruns are cheap.
"""
import concurrent.futures as cf
import email.utils
import hashlib
import html
import json
import re

import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hermes_client import ask_json

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "site"
CACHE_FILE = ROOT / "cache.json"
OLLAMA = "http://localhost:11434/api/chat"
MODEL = "qwen3:1.7b"
WINDOW = timedelta(hours=24)
MAX_PER_SOURCE = 6
MAX_ITEMS = 30
UA = "Mozilla/5.0 (X11; Linux x86_64) ai-news-box/0.1"
AI_WORDS = re.compile(
    r"\b(AI|A\.I\.|LLM|LLMs|GPT|OpenAI|Anthropic|Claude|Gemini|DeepMind|Llama|Mistral|"
    r"Qwen|DeepSeek|machine learning|neural|transformer|chatbot|agent|agents|Nvidia|"
    r"artificial intelligence|model|models|inference|diffusion|robot|robotics)\b",
    re.I,
)


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def fetch(url, tries=3):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for n in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except Exception:
            if n == tries - 1:
                raise
            time.sleep(10 * (n + 1))


def strip_html(s):
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", s or "", flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def parse_date(s):
    if not s:
        return None
    s = s.strip()
    try:
        d = email.utils.parsedate_to_datetime(s)  # RSS (RFC 822)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))  # Atom (ISO 8601)
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def local(tag):
    return tag.rsplit("}", 1)[-1]


def child_text(el, *names):
    for c in el:
        if local(c.tag) in names and (c.text or "").strip():
            return c.text.strip()
    return ""


def parse_feed(source, raw):
    root = ET.fromstring(raw)
    items = []
    for el in root.iter():
        kind = local(el.tag)
        if kind not in ("item", "entry"):
            continue
        link = child_text(el, "link")
        if not link:  # Atom: <link href="..."/>
            for c in el:
                if local(c.tag) == "link" and c.get("rel", "alternate") == "alternate":
                    link = c.get("href", "")
                    break
        items.append({
            "source": source["name"],
            "title": strip_html(child_text(el, "title")),
            "url": link,
            "published": parse_date(child_text(el, "pubDate", "published", "updated", "date")),
            "text": strip_html(child_text(el, "encoded", "content", "description", "summary"))[:1500],
        })
    return items


def collect(feeds):
    cutoff = datetime.now(timezone.utc) - WINDOW
    out = []

    def one(src):
        try:
            items = parse_feed(src, fetch(src["url"]))
        except Exception as e:  # one bad feed shouldn't kill the run
            log(f"  ! {src['name']}: {e}")
            return []
        fresh = [i for i in items if i["published"] and i["published"] >= cutoff and i["url"]]
        if src.get("keywords"):
            fresh = [i for i in fresh if AI_WORDS.search(i["title"] + " " + i["text"][:300])]
        fresh.sort(key=lambda i: i["published"], reverse=True)
        log(f"  {src['name']}: {len(items)} items, {len(fresh)} fresh")
        return fresh[:MAX_PER_SOURCE]

    with cf.ThreadPoolExecutor(6) as ex:
        for got in ex.map(one, feeds):
            out.extend(got)

    seen, unique = set(), []
    for i in sorted(out, key=lambda i: i["published"], reverse=True):
        key = re.sub(r"[^a-z0-9]", "", i["title"].lower())[:60]
        if key and key not in seen:
            seen.add(key)
            unique.append(i)
    return unique[:MAX_ITEMS]


def ollama(messages, fmt=None, num_ctx=4096):
    body = {"model": MODEL, "stream": False, "think": False, "keep_alive": "2m",
            "messages": messages, "options": {"num_ctx": num_ctx, "temperature": 0.2}}
    if fmt:
        body["format"] = fmt
    req = urllib.request.Request(OLLAMA, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as r:
        return json.load(r)["message"]["content"]


ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "importance": {"type": "integer", "minimum": 1, "maximum": 5},
        "category": {"type": "string", "enum": ["Models", "Products", "Research", "Business", "Policy", "Tools", "Other"]},
    },
    "required": ["summary", "importance", "category"],
}


def summarize(item):
    prompt = (
        "You summarize AI news for a busy reader.\n"
        "Return JSON with: summary (2 plain sentences, what happened and why it matters), "
        "importance (1-5; 5 = major model release, big funding/acquisition, or major policy; "
        "1 = minor tutorial or opinion), category.\n\n"
        f"Source: {item['source']}\nTitle: {item['title']}\n\n{item['text'] or '(no text; use the title)'}"
    )
    data = json.loads(ollama([{"role": "user", "content": prompt}], fmt=ITEM_SCHEMA))
    data["importance"] = max(1, min(5, int(data.get("importance", 2))))
    return data


def briefing(items):
    top = sorted(items, key=lambda i: -i["importance"])[:12]
    lines = "\n".join(f"- [{i['source']}] {i['title']}: {i['summary']}" for i in top)
    prompt = (
        "Here are today's AI news items. Write a morning briefing: exactly 3 short bullet points "
        "(start each with '- ') covering the most important things to know. No intro, no outro.\n\n" + lines
    )
    text = ollama([{"role": "user", "content": prompt}], num_ctx=6144)
    return [b.strip(" -*•").strip() for b in text.splitlines() if b.strip().startswith(("-", "*", "•"))][:3]


EDITOR_PROMPT = """You are the editor of a daily AI news brief read on a phone during a commute.
Below are {n} news items from the last 24 hours, each with an id, source, title and a draft summary.

Do this:
1. MERGE items that cover the same story (e.g. several articles about one model launch) into one story.
2. DROP items that are not about AI/ML (e.g. a museum exhibit that merely says "model"), and low-value items
   (minor tutorials, listicles, pure opinion with no news).
3. For each remaining story write a neutral headline (max 12 words) and a 2-sentence summary:
   what happened, and why it matters. Use only facts in the items; do not invent details.
4. Rate importance 1-5 (5 = major model release, major policy/regulation, funding >= $1B or acquisition;
   3 = notable product or research; 1 = minor). Pick a category:
   Models, Products, Research, Business, Policy, Tools, Other.
5. Write a "briefing": 3 to 5 bullets, the things the reader should know today, each one short sentence.

Reply with ONLY a JSON object, no markdown fences, in exactly this shape:
{{"briefing": ["..."],
  "stories": [{{"ids": [3, 7], "headline": "...", "summary": "...", "importance": 5, "category": "Models"}}],
  "dropped": [1, 12]}}
List the most authoritative/original source first in "ids" (e.g. the company's own blog over a news site).
Every id must appear exactly once, either in a story or in dropped.

ITEMS:
{items}"""


def editor(items):
    """Hermes (cloud model) merges duplicates, drops noise, re-ranks, writes the briefing."""
    listing = "\n".join(
        f"[{n}] ({i['source']}) {i['title']}\n    {i['summary']}" for n, i in enumerate(items)
    )
    plan, cost = ask_json(EDITOR_PROMPT.format(n=len(items), items=listing), "editor")
    log(f"  editor cost ≈ ${cost}")

    stories, used = [], set()
    for s in plan.get("stories", []):
        ids = [i for i in s.get("ids", []) if isinstance(i, int) and 0 <= i < len(items) and i not in used]
        if not ids:
            continue
        used.update(ids)
        lead = items[ids[0]]
        stories.append({
            "title": s.get("headline") or lead["title"],
            "summary": s.get("summary") or lead["summary"],
            "importance": max(1, min(5, int(s.get("importance", lead["importance"])))),
            "category": s.get("category") or lead["category"],
            "url": lead["url"],
            "source": lead["source"],
            "published": min(items[i]["published"] for i in ids),
            "sources": [{"name": items[i]["source"], "title": items[i]["title"], "url": items[i]["url"]} for i in ids],
        })
    dropped = len(items) - len(used)
    log(f"  editor: {len(items)} items → {len(stories)} stories ({dropped} dropped/unassigned)")
    return plan.get("briefing", [])[:5], stories


def main():
    t0 = time.time()
    feeds = json.loads((ROOT / "feeds.json").read_text())
    cache = json.loads(CACHE_FILE.read_text()) if CACHE_FILE.exists() else {}

    log(f"Fetching {len(feeds)} feeds…")
    items = collect(feeds)
    log(f"{len(items)} unique items in the last 24h")
    if not items:  # most likely no network yet; exit non-zero so systemd retries
        log("No items fetched — aborting without overwriting the current brief")
        return 1

    for n, item in enumerate(items, 1):
        key = hashlib.sha1(item["url"].encode()).hexdigest()
        if key not in cache:
            try:
                cache[key] = summarize(item)
                log(f"  [{n}/{len(items)}] summarized: {item['title'][:70]}")
            except Exception as e:
                log(f"  [{n}/{len(items)}] ! failed: {e}")
                cache[key] = {"summary": item["text"][:280], "importance": 2, "category": "Other"}
            CACHE_FILE.write_text(json.dumps(cache))
        item.update(cache[key])

    raw_items = [dict(i) for i in items]  # keep, so the cache prune below sees every URL
    brief, edited_by = [], MODEL
    if items:
        try:
            log("Editor pass (Hermes)…")
            brief, items = editor(items)
            edited_by = "hermes"
        except Exception as e:
            # cloud editor down → fall back to the local model so there's still a brief
            log(f"  ! editor failed, using local fallback: {e}")
            for i in items:
                i["sources"] = [{"name": i["source"], "title": i["title"], "url": i["url"]}]
            try:
                brief = briefing(items)
            except Exception as e:
                log(f"  ! briefing failed: {e}")

    items.sort(key=lambda i: (-i["importance"], -i["published"].timestamp()))
    now = datetime.now(timezone.utc)
    out = {
        "generated_at": now.isoformat(timespec="seconds"),
        "window_hours": int(WINDOW.total_seconds() // 3600),
        "model": MODEL,
        "edited_by": edited_by,
        "briefing": brief,
        "items": [
            {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in i.items() if k != "text"}
            for i in items
        ],
    }
    SITE.mkdir(exist_ok=True)
    payload = json.dumps(out, indent=1, ensure_ascii=False)
    tmp = SITE / "news.json.tmp"
    tmp.write_text(payload)
    tmp.replace(SITE / "news.json")  # atomic, so the page never reads a half-written file
    (SITE / "archive").mkdir(exist_ok=True)
    (SITE / "archive" / f"{datetime.now():%Y-%m-%d}.json").write_text(payload)
    items = raw_items

    # keep the cache from growing forever: only URLs seen in the last run survive
    live = {hashlib.sha1(i["url"].encode()).hexdigest() for i in items}
    CACHE_FILE.write_text(json.dumps({k: v for k, v in cache.items() if k in live}))
    log(f"Done in {time.time() - t0:.0f}s → {SITE / 'news.json'}")


if __name__ == "__main__":
    import runlog
    with runlog.run("news") as r:
        code = main()
        news = json.loads((SITE / "news.json").read_text())
        r["summary"] = f"{len(news['items'])} stories · editor {news.get('edited_by', '?')}"
        if code:
            r.update(status="fail", error="no items fetched (network?)")
    sys.exit(code)
