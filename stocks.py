#!/usr/bin/env python3
"""AI supply-chain watchlist → #stocks-update on Discord. Facts only: prices, moves, headlines. No picks.

  stocks.py            daily briefing (2 PM ET on trading days)
  stocks.py --alerts   intraday check: post + push once per stock per day when |day move| >= alert_pct

Quotes: Yahoo Finance chart API (unofficial). Headlines: Yahoo Finance RSS, shown verbatim (a small model
summarizing them invented causes, which is the wrong failure mode for money).
"""
import concurrent.futures as cf
import email.utils
import json
import re
import statistics
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
CFG = json.loads((ROOT / "stocks.json").read_text())
DISCORD = json.loads((ROOT / "secrets" / "discord.json").read_text())
ALERTS_SEEN = ROOT / "data" / "stock_alerts.json"
ET_TZ = ZoneInfo("America/New_York")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"}
DISCLAIMER = "-# Data only: Yahoo Finance quotes + headlines · not investment advice"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def get(url, timeout=20):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def quote(t):
    r = json.loads(get(f"https://query1.finance.yahoo.com/v8/finance/chart/{t}?range=1mo&interval=1d"))["chart"]["result"][0]
    m, ts = r["meta"], r["timestamp"]
    closes = r["indicators"]["quote"][0]["close"]
    bars = [(datetime.fromtimestamp(s, ET_TZ).date(), c) for s, c in zip(ts, closes) if c is not None]
    price = m["regularMarketPrice"]
    as_of = datetime.fromtimestamp(m["regularMarketTime"], ET_TZ)
    # previous close = last completed bar before the quote's trading day
    prior = [c for d, c in bars if d < as_of.date()]
    prev = prior[-1] if prior else m.get("chartPreviousClose")
    pct = lambda base: 100 * (price / base - 1) if base else None
    return {
        "t": t, "name": m.get("shortName") or m.get("longName") or t, "price": price, "as_of": as_of.isoformat(),
        "day": pct(prev), "week": pct(prior[-5]) if len(prior) >= 5 else None, "month": pct(bars[0][1]) if bars else None,
    }


def quotes(tickers):
    out = {}
    with cf.ThreadPoolExecutor(6) as ex:
        for t, res in zip(tickers, ex.map(lambda t: _safe(quote, t), tickers)):
            if res:
                out[t] = res
    return out


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception as e:
        log(f"  ! {a[0] if a else ''}: {type(e).__name__} {e}")
        return None


def headlines(t, hours=30):
    root = ET.fromstring(get(f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={t}&region=US&lang=en-US"))
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    out = []
    for it in root.iter("item"):
        try:
            when = email.utils.parsedate_to_datetime(it.findtext("pubDate"))
        except (TypeError, ValueError):
            continue
        if when >= cutoff:
            out.append({"title": (it.findtext("title") or "").strip(), "url": it.findtext("link")})
    return out[:6]


def pick(t, name, items, n=2):
    """Up to n verbatim headlines, preferring ones that name the company (feeds mix in peer stories)."""
    key = re.sub(r"\b(inc|corp(oration)?|co|ltd|plc|n\.v\.|holdings?|group|technologies|technology|company)\b\.?", "",
                 name, flags=re.I).strip(" ,.").split()[0].lower()
    named = [h for h in items if key in h["title"].lower() or re.search(rf"\b{t}\b", h["title"])]
    return (named + [h for h in items if h not in named])[:n], bool(named)


def news_lines(t, name, items):
    if not items:
        return "\n   -# no headlines in the last day"
    chosen, own = pick(t, name, items)
    tag = "" if own else " (peer/sector news)"
    return "".join(f"\n   -# [{h['title'][:150]}](<{h['url']}>){tag}" for h in chosen)


# ── Discord ──
def channel_id():
    req = urllib.request.Request(f"https://discord.com/api/v10/guilds/{DISCORD['guild_ids'][0]}/channels", headers=_dh())
    with urllib.request.urlopen(req, timeout=20) as r:
        return next(c["id"] for c in json.load(r) if c["name"] == CFG["channel"])


def _dh():
    return {"Authorization": f"Bot {DISCORD['token']}", "User-Agent": "cn-os-bot (local, 0.1)", "Content-Type": "application/json"}


def post(cid, text):
    for part in split(text):
        body = json.dumps({"content": part, "allowed_mentions": {"parse": []}, "flags": 4}).encode()  # 4 = no link embeds
        urllib.request.urlopen(urllib.request.Request(f"https://discord.com/api/v10/channels/{cid}/messages", body, _dh()), timeout=20)
        time.sleep(0.6)


def split(text, limit=1950):
    """Pack paragraphs into Discord-sized messages; paragraphs that are too long split line by line."""
    pieces = []
    for block in text.split("\n\n"):
        if len(block) <= limit:
            pieces.append(block)
            continue
        cur = ""
        for line in block.split("\n"):
            if len(cur) + len(line) + 1 > limit and cur:
                pieces.append(cur); cur = ""
            cur = f"{cur}\n{line}" if cur else line
        pieces.append(cur)
    parts, cur = [], ""
    for block in pieces:
        if len(cur) + len(block) + 2 > limit and cur:
            parts.append(cur); cur = ""
        cur = f"{cur}\n\n{block}" if cur else block
    return parts + ([cur] if cur else [])


# ── formatting ──
fmt_pct = lambda x: "    —" if x is None else f"{x:+5.1f}%"
arrow = lambda x: "🟩" if (x or 0) >= 0 else "🟥"


def table(group, rows):
    lines = [f"{'':5} {'PRICE':>9} {'DAY':>6} {'5D':>6} {'1M':>6}"]
    for q in rows:
        lines.append(f"{q['t']:5} {q['price']:>9,.2f} {fmt_pct(q['day']):>6} {fmt_pct(q['week']):>6} {fmt_pct(q['month']):>6}")
    return f"**{group}**\n```\n" + "\n".join(lines) + "\n```"


def market_open_today(qs):
    """Trading day = the quotes are stamped today (ET). Weekends and holidays fail this."""
    today = datetime.now(ET_TZ).date()
    return any(datetime.fromisoformat(q["as_of"]).date() == today for q in qs.values())


def in_window(start, end):
    now = datetime.now(ET_TZ)
    return now.weekday() < 5 and start <= now.strftime("%H:%M") <= end


def briefing(force=False):
    """Returns (exit code, what happened). Scheduled runs only post 13:30–17:00 ET (a laptop waking from sleep
    fires missed timers at odd hours); `--force` (!stocks) posts any time."""
    if not force and not in_window("13:30", "17:00"):
        log("Outside the 1:30–5 PM ET window (late timer after sleep?) — skipped")
        return 0, "skipped: outside posting window"
    tickers = [t for g in CFG["groups"].values() for t in g]
    qs = quotes(tickers)
    if not qs:
        return 1, "no quotes (network or Yahoo down)"
    if not market_open_today(qs) and not force:
        log("Market closed today — no briefing")
        return 0, "market closed"
    bench = qs.get(CFG["benchmark"])
    stocks = [q for q in qs.values() if q["t"] != CFG["benchmark"] and q["day"] is not None]
    up = sum(q["day"] >= 0 for q in stocks)
    movers = sorted(stocks, key=lambda q: abs(q["day"]), reverse=True)[:6]

    news = {q["t"]: news_lines(q["t"], q["name"], _safe(headlines, q["t"]) or []) for q in movers}
    now = datetime.now(ET_TZ)
    head = (f"## AI supply chain · {now:%a %b %-d} · {now:%-I:%M %p} ET\n"
            + (f"**{CFG['benchmark']}** (semis benchmark) {fmt_pct(bench['day']).strip()} · " if bench else "")
            + f"watchlist **{up} up / {len(stocks) - up} down** · median {statistics.median(q['day'] for q in stocks):+.1f}%")
    moves = "**Biggest moves today**\n" + "\n".join(
        f"{arrow(q['day'])} **{q['t']}** {q['day']:+.1f}% · ${q['price']:,.2f} · {q['name']}{news[q['t']]}" for q in movers)
    tables = "\n\n".join(table(g, [qs[t] for t in ts if t in qs]) for g, ts in CFG["groups"].items() if g != "Benchmark")
    missing = [t for t in tickers if t not in qs]
    foot = (f"⚠️ no quote for: {', '.join(missing)}\n" if missing else "") + DISCLAIMER

    cid = channel_id()
    post(cid, f"{head}\n\n{moves}")
    post(cid, f"{tables}\n\n{foot}")
    (ROOT / "site" / "stocks.json").write_text(json.dumps({"generated_at": now.isoformat(timespec="seconds"),
                                                           "quotes": qs, "movers": [q["t"] for q in movers]}))
    log(f"Posted briefing: {len(qs)} quotes, {len(movers)} movers")
    return 0, f"posted · {len(qs)} quotes"


def alerts():
    if not in_window("09:30", "16:05"):
        return 0  # only while the market is open
    tickers = [t for g in CFG["groups"].values() for t in g]
    qs = quotes(tickers)
    if not market_open_today(qs):
        return 0
    today = datetime.now(ET_TZ).date().isoformat()
    seen = json.loads(ALERTS_SEEN.read_text()) if ALERTS_SEEN.exists() else {}
    seen = {k: v for k, v in seen.items() if v == today}
    hits = [q for q in qs.values() if q["day"] is not None and abs(q["day"]) >= CFG["alert_pct"] and f"{q['t']}:{today}" not in seen]
    if hits:
        cid = channel_id()
        for q in sorted(hits, key=lambda q: -abs(q["day"])):
            items = _safe(headlines, q["t"]) or []
            post(cid, f"{'🚀' if q['day'] > 0 else '📉'} **{q['t']} {q['day']:+.1f}% today** · ${q['price']:,.2f} · {q['name']}"
                      f"{news_lines(q['t'], q['name'], items)}\n{DISCLAIMER}")
            seen[f"{q['t']}:{today}"] = today
        try:
            import push
            names = ", ".join(f"{q['t']} {q['day']:+.0f}%" for q in hits[:4])
            push.send_all(f"Big move // {len(hits)} stock{'s' if len(hits) > 1 else ''}", names, "/")
        except Exception as e:
            log(f"  ! push failed: {e}")
    ALERTS_SEEN.parent.mkdir(exist_ok=True)
    ALERTS_SEEN.write_text(json.dumps(seen))
    log(f"alerts check: {len(qs)} quotes, {len(hits)} new alert(s)")
    return 0


if __name__ == "__main__":
    if "--alerts" in sys.argv:
        sys.exit(alerts())  # every 30 min: too frequent for the run history
    import runlog
    with runlog.run("stocks") as r:
        code, what = briefing(force="--force" in sys.argv)
        r["summary"] = what
        if code:
            r.update(status="fail", error=what)
    sys.exit(code)
