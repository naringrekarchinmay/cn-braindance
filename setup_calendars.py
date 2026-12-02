#!/usr/bin/env python3
"""Store calendar/Canvas access privately on this laptop (secrets/calendars.json, readable only by you).

Run it yourself in a terminal:   .venv/bin/python setup_calendars.py
Secrets are typed hidden and never printed back. Press Enter on any question to keep the current value.
"""
import getpass
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import icalendar

SECRETS = Path(__file__).resolve().parent / "secrets"
FILE = SECRETS / "calendars.json"
UA = {"User-Agent": "cn-braindance/0.1"}


def test_feed(url):
    req = urllib.request.Request(url.replace("webcal://", "https://"), headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        cal = icalendar.Calendar.from_ical(r.read())
    return sum(1 for c in cal.walk("VEVENT"))


def test_canvas(base, token):
    req = urllib.request.Request(f"{base}/api/v1/courses?enrollment_state=active&per_page=50",
                                 headers={**UA, "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return len(json.load(r))


def ask(prompt, have, secret):
    note = " [saved — Enter to keep]" if have else ""
    return (getpass.getpass if secret else input)(f"{prompt}{note}: ").strip()


def main():
    SECRETS.mkdir(mode=0o700, exist_ok=True)
    data = json.loads(FILE.read_text()) if FILE.exists() else {}

    print("── Canvas (access token: assignments, submission status, announcements) ──")
    base = ask("Canvas web address, e.g. https://yourschool.instructure.com", data.get("canvas_base"), secret=False)
    if base:
        # keep only the site: "https://school.instructure.com/courses/123" → "https://school.instructure.com"
        u = urllib.parse.urlparse(base if "://" in base else "https://" + base)
        base = f"https://{u.netloc}"
        print(f"  using {base}")
    base = base or data.get("canvas_base")
    token = ask("Canvas access token (Account → Settings → + New Access Token)", data.get("canvas_token"), secret=True)
    if base and (token or data.get("canvas_token")):
        try:
            n = test_canvas(base, token or data["canvas_token"])
            data["canvas_base"] = base
            if token:
                data["canvas_token"] = token
            print(f"  ✓ Canvas API works — {n} active course(s). Saved.")
        except urllib.error.HTTPError as e:
            why = {401: "the token was rejected: copy it again (no spaces), or it may have expired",
                   403: "your school blocks API access for student tokens",
                   404: "that address isn't a Canvas site: use the address from your browser when you're on Canvas"}
            print(f"  ✗ Canvas: HTTP {e.code}: {why.get(e.code, 'unexpected response')}. Not saved.")
        except urllib.error.URLError as e:
            print(f"  ✗ Canvas: couldn't reach {base} ({e.reason}). Check the address. Not saved.")
        except Exception as e:
            print(f"  ✗ Canvas: {type(e).__name__}: {e}. Not saved.")
    elif not (base or data.get("canvas_base")):
        print("  (skipped: no Canvas address entered)")

    print("\n── Calendar feed links (optional; Enter to skip) ──")
    for key, prompt in [("canvas", "Canvas calendar feed URL (not needed if the token above works)"),
                        ("outlook", "Outlook published calendar ICS URL (only if your employer allows it)")]:
        url = ask(prompt, data.get(key), secret=True)
        if not url:
            continue
        if not url.startswith(("https://", "webcal://")):
            print(f"  ✗ {key}: that doesn't look like a calendar link. Not saved.")
            continue
        try:
            n = test_feed(url)
        except Exception as e:
            print(f"  ✗ {key}: couldn't read that feed ({type(e).__name__}). Not saved.")
            continue
        data[key] = url
        print(f"  ✓ {key}: feed works — {n} events found. Saved.")

    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    os.chmod(tmp, 0o600)
    tmp.replace(FILE)
    print(f"\nDone. Stored in {FILE} (only your user can read it).")


if __name__ == "__main__":
    main()
