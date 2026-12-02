"""Everything the home-screen hub shows, gathered in one call (GET /api/hub)."""
import json
import os
import shutil
import threading
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "site"
DATA = ROOT / "data"
VISITS = DATA / "visits.json"
_lock = threading.Lock()
_spend_cache = {"at": 0.0, "value": None}


def _read_json(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def _age_hours(iso):
    return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds() / 3600


def record_visit():
    """Count today as a reading day (local time: the laptop and the reader are both in New York)."""
    with _lock:
        DATA.mkdir(exist_ok=True)
        days = set(_read_json(VISITS, []))
        days.add(date.today().isoformat())
        keep = (date.today() - timedelta(days=400)).isoformat()
        VISITS.write_text(json.dumps(sorted(d for d in days if d >= keep)))


def streak():
    days = set(_read_json(VISITS, []))
    d, n = date.today(), 0
    if d.isoformat() not in days:  # not opened yet today: the streak is still alive from yesterday
        d -= timedelta(days=1)
    while d.isoformat() in days:
        n += 1
        d -= timedelta(days=1)
    return n


def key_info():
    """OpenRouter key usage (spend today/week/month, limit), cached for 10 minutes. None if unreadable."""
    if time.time() - _spend_cache["at"] < 600:
        return _spend_cache["value"]
    value = None
    try:
        env = (Path.home() / ".hermes" / ".env").read_text()
        key = next(l.split("=", 1)[1].strip().strip("\"'") for l in env.splitlines() if l.startswith("OPENROUTER_API_KEY="))
        req = urllib.request.Request("https://openrouter.ai/api/v1/key", headers={"Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(req, timeout=10) as r:
            value = json.load(r)["data"]
    except Exception:
        value = _spend_cache["value"]
    _spend_cache.update(at=time.time(), value=value)
    return value


def monthly_spend():
    info = key_info()
    return round(float(info["usage_monthly"]), 4) if info and info.get("usage_monthly") is not None else None


def cpu_temp():
    """Package temperature in °C (x86_pkg_temp), falling back to the hottest thermal zone."""
    best = None
    for z in Path("/sys/class/thermal").glob("thermal_zone*"):
        try:
            t = int((z / "temp").read_text()) / 1000
            if (z / "type").read_text().strip() == "x86_pkg_temp":
                return round(t)
            best = max(best or 0, t)
        except (OSError, ValueError):
            continue
    return round(best) if best is not None else None


def schedule_summary():
    """Counts for the hub node + the 5 AM notification. None until a calendar is connected."""
    snap = _read_json(SITE / "schedule.json", None)
    if not snap:
        return None
    now = datetime.now().astimezone()
    today_end = now.replace(hour=23, minute=59, second=59)
    upcoming = [i for i in snap["items"] if datetime.fromisoformat(i["end" if i["kind"] == "event" else "start"]) >= now]
    due = [i for i in upcoming if i["kind"] == "assignment" and not (i.get("submitted") or i.get("excused"))]
    return {
        "due_week": sum(1 for i in due if datetime.fromisoformat(i["start"]) <= now + timedelta(days=7)),
        "due_today": [i for i in due if datetime.fromisoformat(i["start"]) <= today_end],
        "events_today": [i for i in upcoming if i["kind"] == "event" and datetime.fromisoformat(i["start"]) <= today_end],
        "ok": _age_hours(snap["generated_at"]) < 2,
        "generated_at": snap["generated_at"],
    }


def _projects(profile):
    snap = _read_json(SITE / "projects.json", None)
    if not snap:
        return {"count": len(profile.get("projects", {})), "active_week": None}
    week = sum(1 for r in snap["repos"] if _age_hours(r["pushed_at"].replace("Z", "+00:00")) < 24 * 7)
    return {"count": len(snap["repos"]), "active_week": week}


def status():
    news = _read_json(SITE / "news.json", None)
    research = _read_json(SITE / "research.json", None)
    library = _read_json(SITE / "papers" / "library.json", [])
    profile = _read_json(ROOT / "research_profile.json", {})

    news_ok = bool(news) and _age_hours(news["generated_at"]) < 26
    research_ok = bool(research) and _age_hours(research["generated_at"]) < 26
    temp = cpu_temp()
    disk = shutil.disk_usage("/")
    uptime_h = float(Path("/proc/uptime").read_text().split()[0]) / 3600

    return {
        "now": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sync": "ok" if news_ok and research_ok else ("partial" if news_ok or research_ok else "fail"),
        "last_sync": news["generated_at"] if news else None,
        "streak": streak(),
        "papers_read": len(library),
        "spend_month": monthly_spend(),
        "news": {"count": len(news["items"]) if news else 0, "ok": news_ok,
                 "generated_at": news and news["generated_at"],
                 "top": news["briefing"][0] if news and news.get("briefing") else None},
        "research": {"count": len(research["papers"]) if research else 0, "ok": research_ok,
                     "generated_at": research and research["generated_at"]},
        "projects": _projects(profile),
        "schedule": (lambda s: s and {"due_week": s["due_week"], "due_today": len(s["due_today"]),
                                      "events_today": len(s["events_today"]), "ok": s["ok"]})(schedule_summary()),
        "system": {"temp_c": temp, "hot": temp is not None and temp >= 90, "load": round(os.getloadavg()[0], 2),
                   "disk_free_gb": round(disk.free / 1e9), "uptime_h": round(uptime_h, 1)},
    }
