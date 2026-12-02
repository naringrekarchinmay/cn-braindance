#!/usr/bin/env python3
"""Store the Discord bot settings privately (secrets/discord.json, readable only by you).

Run it yourself:   .venv/bin/python setup_discord.py
The token is typed hidden and never printed. Press Enter to keep a saved value.
"""
import getpass
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

FILE = Path(__file__).resolve().parent / "secrets" / "discord.json"
# View Channels + Send Messages + Embed Links + Add Reactions + Read Message History
PERMISSIONS = 1024 | 2048 | 16384 | 64 | 65536


def whoami(token):
    req = urllib.request.Request("https://discord.com/api/v10/users/@me",
                                 headers={"Authorization": f"Bot {token}", "User-Agent": "cn-os-bot (local, 0.1)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def main():
    FILE.parent.mkdir(mode=0o700, exist_ok=True)
    data = json.loads(FILE.read_text()) if FILE.exists() else {}
    keep = lambda k: " [saved — Enter to keep]" if data.get(k) else ""

    token = getpass.getpass(f"Bot token (Developer Portal → Bot → Reset Token){keep('token')}: ").strip()
    token = token or data.get("token")
    if not token:
        print("  ✗ No token given. Nothing saved."); return
    try:
        me = whoami(token)
    except urllib.error.HTTPError as e:
        print(f"  ✗ Discord rejected that token (HTTP {e.code}). Copy it again with Reset Token. Nothing saved."); return
    data["token"] = token
    print(f"  ✓ Token works — bot account '{me['username']}'.")

    uid = input(f"Your Discord user ID (right-click your name → Copy User ID){keep('user_id')}: ").strip()
    if uid:
        if not uid.isdigit():
            print("  ✗ A user ID is only digits. Not saved.")
        else:
            data["user_id"] = int(uid)
    ch = input(f"Channel ID(s) for chat, comma-separated (right-click channel → Copy Channel ID){keep('channel_ids')}: ").strip()
    if ch:
        ids = [c.strip() for c in ch.split(",") if c.strip()]
        if all(c.isdigit() for c in ids):
            data["channel_ids"] = [int(c) for c in ids]
        else:
            print("  ✗ Channel IDs are only digits. Not saved.")

    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    os.chmod(tmp, 0o600)
    tmp.replace(FILE)
    print(f"\nSaved to {FILE} (only your user can read it).")
    print("\nNext: open this link, pick your server, and click Authorize to add the bot:\n")
    print(f"  https://discord.com/oauth2/authorize?client_id={me['id']}&scope=bot&permissions={PERMISSIONS}\n")


if __name__ == "__main__":
    main()
