"""Laptop health, job history and AI spend for the System screen (GET /api/system)."""
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import hub
import runlog

ROOT = Path(__file__).resolve().parent
METRICS = ROOT / "data" / "metrics.jsonl"
COSTS = ROOT / "logs" / "costs.jsonl"
BAT = Path("/sys/class/power_supply/BAT0")
SAMPLE_EVERY = 300           # seconds
KEEP_SAMPLES = 7 * 24 * 12   # a week of 5-minute samples

JOBS = [  # id, systemd unit stem, label
    ("projects", "ai-news-projects", "GitHub projects"),
    ("news", "ai-news-digest", "News brief"),
    ("research", "ai-news-research", "Research picks"),
    ("notify", "ai-news-notify", "Morning alert"),
    ("schedule", "ai-news-schedule", "Schedule sync · every 15 min"),
    ("stocks", "ai-news-stocks", "Stock briefing · weekdays 2 PM"),
]
RUNNABLE = {"news": "ai-news-digest", "research": "ai-news-research", "projects": "ai-news-projects",
            "schedule": "ai-news-schedule", "stocks": "ai-news-stocks"}


def _read(path, default=None):
    try:
        return path.read_text().strip()
    except OSError:
        return default


def memory():
    info = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        k, v = line.split(":", 1)
        info[k] = int(v.split()[0]) * 1024
    return {"total_gb": round(info["MemTotal"] / 1e9, 1), "used_gb": round((info["MemTotal"] - info["MemAvailable"]) / 1e9, 1)}


def battery():
    if not BAT.exists():
        return None
    full, design = _read(BAT / "energy_full"), _read(BAT / "energy_full_design")
    return {
        # this old pack reports >100% once calibration drifts, so clamp for display
        "percent": min(100, int(_read(BAT / "capacity", "0"))),
        "status": _read(BAT / "status", "Unknown"),
        "on_ac": _read(Path("/sys/class/power_supply/AC/online")) == "1",
        "health_pct": round(100 * int(full) / int(design)) if full and design else None,
        "cycles": int(_read(BAT / "cycle_count", "0") or 0),
        "stop_at": int(_read(BAT / "charge_control_end_threshold", "100") or 100),
    }


def services():
    def active(args):
        r = subprocess.run(["systemctl", *args], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() == "active"
    out = {
        "web": active(["--user", "is-active", "ai-news-web"]),
        "ollama": active(["is-active", "ollama"]),
        "tailscale": active(["is-active", "tailscaled"]),
    }
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=3) as r:
            out["models_loaded"] = [m["name"] for m in json.load(r).get("models", [])]
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=3) as r:
            out["models_installed"] = [m["name"] for m in json.load(r).get("models", [])]
    except Exception:
        out["models_loaded"], out["models_installed"] = [], []
    return out


def _unit_props(unit, props):
    r = subprocess.run(["systemctl", "--user", "show", unit, "-p", ",".join(props), "--timestamp=unix"],
                       capture_output=True, text=True, timeout=5)
    return dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)


def _unix(v):
    return int(v.lstrip("@")) if v and v.lstrip("@").isdigit() else None


def jobs():
    out = []
    for job, stem, label in JOBS:
        timer = _unit_props(f"{stem}.timer", ["NextElapseUSecRealtime"])
        svc = _unit_props(f"{stem}.service", ["ActiveState"])
        log = ROOT / "logs" / f"{job}.log"
        tail = log.read_text(errors="replace").splitlines()[-12:] if log.exists() else []
        out.append({
            "id": job, "label": label, "runnable": job in RUNNABLE,
            "running": svc.get("ActiveState") in ("activating", "active"),
            "next": _unix(timer.get("NextElapseUSecRealtime")),
            "runs": _schedule_runs() if job == "schedule" else runlog.recent(job, 7),
            "log": tail,
        })
    return out


def _schedule_runs():
    last = ROOT / "data" / "schedule_last.json"
    return [json.loads(last.read_text())] if last.exists() else []


def run_job(job):
    stem = RUNNABLE.get(job)
    if not stem:
        return False
    subprocess.run(["systemctl", "--user", "start", "--no-block", f"{stem}.service"], timeout=10)
    return True


def spend():
    key = hub.key_info() or {}
    calls = []
    if COSTS.exists():
        calls = [json.loads(l) for l in COSTS.read_text().splitlines()[-200:] if l.strip()]
    return {
        "month": key.get("usage_monthly"), "week": key.get("usage_weekly"), "day": key.get("usage_daily"),
        "limit": key.get("limit"), "remaining": key.get("limit_remaining"),
        "recent": calls[-8:][::-1],
        "calls_30d": sum(1 for c in calls if c["t"] > time.time() - 30 * 86400),
    }


def history(hours=24):
    if not METRICS.exists():
        return []
    cutoff = time.time() - hours * 3600
    return [s for s in (json.loads(l) for l in METRICS.read_text().splitlines() if l.strip()) if s["t"] >= cutoff]


def status():
    disk = shutil.disk_usage("/")
    uptime = float(Path("/proc/uptime").read_text().split()[0])
    return {
        "host": {"model": "ThinkPad X1 Yoga (2nd gen)", "cpu": "i5-7300U · 2C/4T", "os": "Ubuntu 26.04"},
        "temp_c": hub.cpu_temp(), "load": [round(x, 2) for x in os.getloadavg()],
        "memory": memory(), "disk": {"free_gb": round(disk.free / 1e9), "total_gb": round(disk.total / 1e9)},
        "uptime_h": round(uptime / 3600, 1), "battery": battery(), "services": services(),
        "jobs": jobs(), "spend": spend(), "history": history(),
    }


def _notify_power(on_ac, pct):
    """Push + Discord DM on AC loss/restore. Best effort: the network may be the thing that went down."""
    if on_ac:
        title, body = "Power restored // ThinkPad", f"Back on AC · battery {pct}%"
    else:
        title, body = "ThinkPad on battery // plug in", f"AC power lost · battery {pct}% · it lasts ~1h, then sleeps"
    try:
        import push
        push.send_all(title, body, "/#/system")
    except Exception:
        pass
    try:
        cfg = json.loads((ROOT / "secrets" / "discord.json").read_text())
        h = {"Authorization": f"Bot {cfg['token']}", "User-Agent": "cn-os-bot (local, 0.1)", "Content-Type": "application/json"}
        post = lambda url, body: json.load(urllib.request.urlopen(urllib.request.Request(url, json.dumps(body).encode(), h), timeout=15))
        dm = post("https://discord.com/api/v10/users/@me/channels", {"recipient_id": str(cfg["user_id"])})
        post(f"https://discord.com/api/v10/channels/{dm['id']}/messages", {"content": f"{'🔌' if on_ac else '🔋'} **{title}** · {body}"})
    except Exception:
        pass


def _power_watch():
    last = None
    while True:
        try:
            b = battery()
            if b is not None:
                if last is not None and b["on_ac"] != last:
                    _notify_power(b["on_ac"], b["percent"])
                last = b["on_ac"]
        except Exception:
            pass
        time.sleep(30)


def _sampler():
    while True:
        try:
            METRICS.parent.mkdir(exist_ok=True)
            m = memory()
            row = {"t": round(time.time()), "temp": hub.cpu_temp(), "load": round(os.getloadavg()[0], 2),
                   "mem": round(100 * m["used_gb"] / m["total_gb"])}
            lines = METRICS.read_text().splitlines() if METRICS.exists() else []
            lines.append(json.dumps(row))
            METRICS.write_text("\n".join(lines[-KEEP_SAMPLES:]) + "\n")
        except Exception:
            pass
        time.sleep(SAMPLE_EVERY)


def start_sampler():
    threading.Thread(target=_sampler, daemon=True).start()
    threading.Thread(target=_power_watch, daemon=True).start()
