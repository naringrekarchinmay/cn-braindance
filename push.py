#!/usr/bin/env python3
"""Web Push helpers + the 5:00 AM "brief ready" notification.

Run directly (`push.py`) to notify every subscriber about the current site/news.json.
"""
import json
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

from pywebpush import WebPushException, webpush

ROOT = Path(__file__).resolve().parent
SECRETS = ROOT / "secrets"
SUBS_FILE = SECRETS / "subscriptions.json"
# Apple's push service requires a contact URI in the VAPID claims
from config import CFG

VAPID_CLAIMS = {"sub": CFG["public_url"]}
_lock = threading.Lock()


def public_key():
    return (SECRETS / "vapid_public.txt").read_text().strip()


def load_subs():
    return json.loads(SUBS_FILE.read_text()) if SUBS_FILE.exists() else []


def _save_subs(subs):
    tmp = SUBS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(subs, indent=1))
    tmp.chmod(0o600)
    tmp.replace(SUBS_FILE)


def add_subscription(sub):
    with _lock:
        subs = [s for s in load_subs() if s["endpoint"] != sub["endpoint"]]
        subs.append({"endpoint": sub["endpoint"], "keys": sub["keys"]})
        _save_subs(subs)


def remove_subscription(endpoint):
    with _lock:
        _save_subs([s for s in load_subs() if s["endpoint"] != endpoint])


def send_all(title, body, url="/"):
    payload = json.dumps({"title": title, "body": body, "url": url})
    sent, dead = 0, []
    for sub in load_subs():
        try:
            webpush(sub, payload, vapid_private_key=str(SECRETS / "vapid_private.pem"),
                    vapid_claims=dict(VAPID_CLAIMS), ttl=6 * 3600, headers={"Urgency": "normal"})
            sent += 1
        except WebPushException as e:
            code = getattr(e.response, "status_code", None)
            if code in (404, 410):  # subscription expired or app removed from home screen
                dead.append(sub["endpoint"])
            print(f"push failed ({code}): {e}", file=sys.stderr)
    for ep in dead:
        remove_subscription(ep)
    return sent


def morning_notification():
    if not 4 <= datetime.now().hour < 10:
        print("outside 4–10 AM (late timer after sleep?) — morning notification skipped")
        return -1
    news = json.loads((ROOT / "site" / "news.json").read_text())
    age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(news["generated_at"])).total_seconds() / 3600
    if age_h > 3:
        return send_all("Braindance // stale", "Today's brief didn't build. Showing yesterday's. Check the laptop.")
    top = [i["title"] for i in news["items"][:3]]
    body = " · ".join(top) if top else "Quiet day — nothing major in AI."
    try:
        import hub
        s = hub.schedule_summary()
        if s:
            bits = [f"{e['title']} {datetime.fromisoformat(e['start']).strftime('%-I:%M %p')}" for e in s["events_today"][:2]]
            bits += [f"{i['course'] + ' ' if i['course'] else ''}{i['title']} due {datetime.fromisoformat(i['start']).strftime('%-I:%M %p')}"
                     for i in s["due_today"][:2]]
            body = f"Today: {' · '.join(bits) if bits else 'nothing due'}\n{body}"
    except Exception:
        pass  # the news alert must still go out
    title = f"Braindance // {len(news['items'])} stories"
    try:
        research = json.loads((ROOT / "site" / "research.json").read_text())
        fresh = (datetime.now(timezone.utc) - datetime.fromisoformat(research["generated_at"])).total_seconds() < 6 * 3600
        if fresh and research["papers"]:
            title += f" · {len(research['papers'])} papers"
    except (OSError, ValueError, KeyError):
        pass
    return send_all(title, body, "/#/news")


if __name__ == "__main__":
    import runlog
    with runlog.run("notify") as r:
        n = morning_notification()
        r["summary"] = "skipped: outside 4–10 AM" if n < 0 else f"sent to {n} device(s)"
        if n == 0:
            r["status"] = "warn"
    print(f"sent to {n} device(s)")
