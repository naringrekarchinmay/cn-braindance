#!/usr/bin/env python3
"""Schedule sync (every 15 min): read calendar feeds from secrets/calendars.json, write site/schedule.json
(last 3 days → next 14), detect new/moved assignments, and push a reminder 24h before each deadline.

Calendar data stays on this laptop: no LLM or cloud service ever sees it."""
import json
import re
import time
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

import icalendar
import recurring_ical_events

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "site"
DATA = ROOT / "data"
FEEDS = ROOT / "secrets" / "calendars.json"
OUT = SITE / "schedule.json"
REMINDED = DATA / "reminded.json"
CLASSES = ROOT / "classes.json"
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
CHANGES = DATA / "schedule_changes.json"
LOCAL = datetime.now().astimezone().tzinfo
BACK, AHEAD = timedelta(days=3), timedelta(days=14)
REMIND_BEFORE = timedelta(hours=24)
QUIET = (23, 7)  # no pushes 11 PM – 7 AM; the next tick after 7 AM catches anything still due


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def fetch(url):
    req = urllib.request.Request(url.replace("webcal://", "https://"), headers={"User-Agent": "cn-braindance/0.1"})
    with urllib.request.urlopen(req, timeout=45) as r:
        return icalendar.Calendar.from_ical(r.read())


def as_local(v, all_day_end=False):
    """ICS date/datetime → aware local datetime. All-day dates become 23:59 (deadlines) or 00:00."""
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=LOCAL)).astimezone(LOCAL)
    t = (23, 59) if all_day_end else (0, 0)
    return datetime(v.year, v.month, v.day, *t, tzinfo=LOCAL)


def course_code(name):
    m = re.search(r"\b([A-Z]{2,5})[-\s]?(\d{3}[A-Z]?)\b", name or "")
    return f"{m.group(1)} {m.group(2)}" if m else (name or "")[:24]


def normalize(source, ev):
    summary = str(ev.get("SUMMARY", "")).strip()
    url = str(ev.get("URL", "")) or None
    uid = str(ev.get("UID", ""))
    course = None
    m = re.search(r"\s*\[([^\]]+)\]\s*$", summary)  # Canvas appends "[Course name]"
    if m:
        course, summary = m.group(1), summary[: m.start()]
    raw_start = ev["DTSTART"].dt
    all_day = not isinstance(raw_start, datetime)
    is_assignment = source == "canvas" and ("assignment" in uid or "/assignments/" in (url or ""))
    start = as_local(raw_start, all_day_end=is_assignment)
    end = as_local(ev["DTEND"].dt) if ev.get("DTEND") else start
    return {
        "uid": f"{source}:{uid}:{start.date().isoformat() if not is_assignment else ''}",
        "source": source, "kind": "assignment" if is_assignment else "event",
        "title": summary, "course": course_code(course) if course else None, "course_full": course,
        "start": start.isoformat(), "end": end.isoformat(), "all_day": all_day,
        "url": url, "location": str(ev.get("LOCATION", "")) or None,
    }


ICS_KEYS = ("canvas", "outlook")


def canvas_get(base, token, path):
    """GET every page of a Canvas API list (read-only)."""
    url, out = f"{base}/api/v1/{path}", []
    while url:
        req = urllib.request.Request(url, headers={"User-Agent": "cn-braindance/0.1", "Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=45) as r:
            out += json.load(r)
            nxt = re.search(r'<([^>]+)>;\s*rel="next"', r.headers.get("Link", ""))
        url = nxt.group(1) if nxt else None
    return out


def canvas_api(base, token, now):
    """Planner items (assignments/quizzes/discussions/events with submission status) + recent announcements."""
    courses = {c["id"]: c for c in canvas_get(base, token, "courses?enrollment_state=active&per_page=50") if "id" in c}
    q = f"start_date={(now - BACK - timedelta(days=1)).date().isoformat()}&end_date={(now + AHEAD + timedelta(days=2)).date().isoformat()}&per_page=100"
    items = []
    for it in canvas_get(base, token, f"planner/items?{q}"):
        kind_raw = it.get("plannable_type")
        if kind_raw in ("announcement", "planner_note", "wiki_page"):
            continue
        pl = it.get("plannable") or {}
        when = pl.get("due_at") or pl.get("todo_date") or pl.get("start_at") or it.get("plannable_date")
        if not when:
            continue
        start = datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(LOCAL)
        if not (now - BACK <= start <= now + AHEAD):
            continue
        end = datetime.fromisoformat(pl["end_at"].replace("Z", "+00:00")).astimezone(LOCAL) if pl.get("end_at") else start
        course = courses.get(it.get("course_id"), {})
        sub_ = it.get("submissions") or {}
        is_event = kind_raw == "calendar_event"
        items.append({
            "uid": f"canvas:{kind_raw}:{it.get('plannable_id')}",
            "source": "canvas", "kind": "event" if is_event else "assignment", "type": kind_raw,
            "title": pl.get("title") or pl.get("name") or "Untitled",
            "course": course_code(course.get("course_code") or it.get("context_name")), "course_full": it.get("context_name"),
            "start": start.isoformat(), "end": end.isoformat(), "all_day": bool(pl.get("all_day")),
            "url": base + it["html_url"] if str(it.get("html_url", "")).startswith("/") else it.get("html_url"),
            "location": pl.get("location_name") or None,
            "points": pl.get("points_possible"),
            "submitted": bool(sub_.get("submitted")), "graded": bool(sub_.get("graded")),
            "missing": bool(sub_.get("missing")), "late": bool(sub_.get("late")), "excused": bool(sub_.get("excused")),
        })
    announcements = []
    if courses:
        codes = "&".join(f"context_codes[]=course_{cid}" for cid in courses)
        since = (now - timedelta(days=7)).date().isoformat()
        for a in canvas_get(base, token, f"announcements?{codes}&start_date={since}&end_date={(now + timedelta(days=1)).date().isoformat()}&per_page=50"):
            cid = int(str(a.get("context_code", "course_0")).split("_")[-1])
            announcements.append({
                "title": a.get("title", ""), "posted_at": a.get("posted_at"), "url": a.get("html_url"),
                "course": course_code(courses.get(cid, {}).get("course_code", "")),
                "author": (a.get("author") or {}).get("display_name"),
            })
        announcements.sort(key=lambda a: a["posted_at"] or "", reverse=True)
    return items, announcements


def class_sessions(now):
    """Weekly class meetings from classes.json, expanded over the window and clipped to the term."""
    if not CLASSES.exists():
        return [], 0
    cfg = json.loads(CLASSES.read_text())
    term = (date.fromisoformat(cfg["term_start"]), date.fromisoformat(cfg["term_end"]))
    skip = set(cfg.get("skip", []))
    out, day = [], (now - BACK).date()
    while day <= (now + AHEAD).date():
        for c in cfg["classes"]:
            if WEEKDAYS[day.weekday()] != c["weekday"] or not (term[0] <= day <= term[1]) or day.isoformat() in skip:
                continue
            (sh, sm), (eh, em) = map(int, c["start"].split(":")), map(int, c["end"].split(":"))
            start = datetime(day.year, day.month, day.day, sh, sm, tzinfo=LOCAL)
            out.append({
                "uid": f"class:{c['course']}:{day.isoformat()}", "source": "timetable", "kind": "event", "type": "class",
                "title": f"{c['course']} class", "course": c["course"], "course_full": None,
                "start": start.isoformat(), "end": start.replace(hour=eh, minute=em).isoformat(), "all_day": False,
                "url": c.get("link"), "location": c.get("where"),
            })
        day += timedelta(days=1)
    return out, int(cfg.get("reminder_min", 0))


def sync():
    feeds = json.loads(FEEDS.read_text()) if FEEDS.exists() else {}
    now = datetime.now(LOCAL)
    items, sources, announcements = [], {}, []
    use_api = bool(feeds.get("canvas_base") and feeds.get("canvas_token"))
    if use_api:
        try:
            got, announcements = canvas_api(feeds["canvas_base"], feeds["canvas_token"], now)
            items += got
            sources["canvas"] = {"ok": True, "count": len(got), "via": "api"}
            log(f"  canvas api: {len(got)} planner items, {len(announcements)} announcements")
        except Exception as e:
            sources["canvas"] = {"ok": False, "error": f"{type(e).__name__} {getattr(e, 'code', '')}".strip(), "via": "api"}
            log(f"  ! canvas api: {type(e).__name__}: {e}")
    for source in ICS_KEYS:
        url = feeds.get(source)
        if not url or (source == "canvas" and use_api and sources["canvas"]["ok"]):
            continue
        try:
            cal = fetch(url)
            evs = recurring_ical_events.of(cal).between(now - BACK, now + AHEAD)
            got = [normalize(source, e) for e in evs]
            items += got
            sources[source] = {"ok": True, "count": len(got)}
            log(f"  {source}: {len(got)} events in window")
        except Exception as e:
            sources[source] = {"ok": False, "error": f"{type(e).__name__}"}
            log(f"  ! {source}: {type(e).__name__}: {e}")
    classes, _ = class_sessions(now)
    if classes:
        items += classes
        sources["timetable"] = {"ok": True, "count": len(classes)}
    items.sort(key=lambda i: i["start"])
    return items, sources, announcements


def diff(prev, items):
    """New assignments and moved deadlines since the previous sync."""
    if prev is None:
        return []
    before = {i["uid"]: i for i in prev if i["kind"] == "assignment"}
    now = datetime.now(LOCAL).isoformat(timespec="seconds")
    out = []
    for i in items:
        if i["kind"] != "assignment":
            continue
        old = before.get(i["uid"])
        if old is None:
            out.append({"t": now, "type": "new", "title": i["title"], "course": i["course"], "due": i["start"], "url": i["url"]})
        elif old["start"] != i["start"]:
            out.append({"t": now, "type": "moved", "title": i["title"], "course": i["course"],
                        "from": old["start"], "due": i["start"], "url": i["url"]})
    return out


def remind(items):
    import push  # needs pywebpush from the venv; only imported when there is something to send
    now = datetime.now(LOCAL)
    if now.hour >= QUIET[0] or now.hour < QUIET[1]:
        return 0
    sent_keys = json.loads(REMINDED.read_text()) if REMINDED.exists() else {}
    sent = 0
    for i in items:
        due = datetime.fromisoformat(i["start"])
        key = f"{i['uid']}@{i['start']}"  # a moved deadline gets a fresh reminder
        done = i.get("submitted") or i.get("excused")
        if i["kind"] != "assignment" or done or key in sent_keys or not (now < due <= now + REMIND_BEFORE):
            continue
        hours = max(1, round((due - now).total_seconds() / 3600))
        when = due.strftime("%a %-I:%M %p")
        push.send_all(f"Due in {hours}h // {i['course'] or 'Canvas'}", f"{i['title']} — {when}", "/#/schedule")
        sent_keys[key] = now.isoformat(timespec="seconds")
        sent += 1
    _, lead = class_sessions(now)
    for i in items:
        if i.get("type") != "class" or not lead:
            continue
        start = datetime.fromisoformat(i["start"])
        key = f"{i['uid']}@{i['start']}"
        if key in sent_keys or not (now < start <= now + timedelta(minutes=lead)):
            continue
        mins = max(1, round((start - now).total_seconds() / 60))
        push.send_all(f"Class in {mins} min // {i['course']}", f"{start.strftime('%-I:%M %p')} · {i['location'] or ''}".strip(" ·"),
                      i["url"] or "/#/schedule")
        sent_keys[key] = now.isoformat(timespec="seconds")
        sent += 1
    keep = (now - timedelta(days=30)).isoformat()
    REMINDED.write_text(json.dumps({k: v for k, v in sent_keys.items() if v >= keep}))
    return sent


def main():
    DATA.mkdir(exist_ok=True)
    if not FEEDS.exists():
        log("No calendars configured yet (run setup_calendars.py)")
        return 0
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    items, sources, announcements = sync()
    if sources and not any(s["ok"] for s in sources.values()):
        log("Every feed failed — keeping the previous schedule.json")
        return 1

    # A source that failed this run (e.g. Wi-Fi not back after sleep) keeps its last known items instead of
    # vanishing; and change detection only compares sources that worked in BOTH runs, so a flaky fetch
    # can't make existing assignments look "new".
    old_sources = old.get("sources", {})
    for name, st in sources.items():
        if not st["ok"] and old_sources.get(name, {}).get("ok"):
            kept = [i for i in old.get("items", []) if i["source"] == name]
            items += kept
            st.update(stale=True, kept=len(kept))
            if name == "canvas":
                announcements = old.get("announcements", [])
            log(f"  {name} failed — kept {len(kept)} items from the last good sync")
    items.sort(key=lambda i: i["start"])
    # stale entries carry the last good items, so they're a valid baseline too
    comparable = {n for n, st in sources.items()
                  if st["ok"] and (old_sources.get(n, {}).get("ok") or old_sources.get(n, {}).get("stale"))}
    prev = [i for i in old.get("items", []) if i["source"] in comparable] if comparable else None
    items_cmp = [i for i in items if i["source"] in comparable]

    changes = json.loads(CHANGES.read_text()) if CHANGES.exists() else []
    changes = diff(prev, items_cmp) + changes
    cutoff = (datetime.now(LOCAL) - timedelta(days=7)).isoformat()
    changes = [c for c in changes if c["t"] >= cutoff][:30]
    CHANGES.write_text(json.dumps(changes))

    out = {"generated_at": datetime.now(LOCAL).isoformat(timespec="seconds"), "sources": sources,
           "items": items, "changes": changes, "announcements": announcements[:15]}
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    tmp.replace(OUT)
    n = remind(items)
    log(f"{len(items)} items, {len(changes)} recent changes, {n} reminder(s) sent")
    return 0


if __name__ == "__main__":
    # runs 96×/day, so keep only the latest result (runs.jsonl would push out the daily jobs' history)
    t0, rec = time.time(), {"status": "ok"}
    try:
        code = main()
        snap = json.loads(OUT.read_text()) if OUT.exists() else None
        rec["summary"] = f"{len(snap['items'])} items · {sum(1 for s in snap['sources'].values() if s['ok'])} feed(s) OK" if snap else "no calendars connected"
        if code:
            rec.update(status="fail", error="every calendar feed failed")
    except Exception as e:
        rec.update(status="fail", error=f"{type(e).__name__}: {e}"[:300]); code = 1
    rec.update(job="schedule", start=round(t0), end=round(time.time()))
    (DATA / "schedule_last.json").write_text(json.dumps(rec))
    raise SystemExit(code)
