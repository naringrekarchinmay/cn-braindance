"""One-shot Hermes calls that must come back as JSON. Shared by the news and research jobs."""
import json
import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HERMES = str(Path.home() / ".local/bin/hermes")
MAX_PROMPT = 120_000  # Linux caps a single argv string at 128 KiB


def ask_json(prompt, tag, timeout=600):
    """Run `hermes -z` with no dangerous tools; return (parsed JSON, estimated cost in USD or None)."""
    usage = ROOT / "logs" / f"{tag}-usage.json"
    usage.parent.mkdir(exist_ok=True)
    prompt = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", prompt)  # PDF text often has NULs; argv can't
    cmd = [HERMES, "-z", prompt[:MAX_PROMPT], "-t", "todo", "--ignore-rules", "--usage-file", str(usage)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=ROOT)
    text = r.stdout.strip()
    m = re.search(r"\{.*\}", text, re.S)  # tolerate stray prose or ``` fences around the JSON
    if r.returncode or not m:
        raise RuntimeError(f"hermes exit {r.returncode}: {(r.stderr or text)[-300:]}")
    try:
        cost = json.loads(usage.read_text()).get("estimated_cost_usd")
    except Exception:
        cost = None
    with open(ROOT / "logs" / "costs.jsonl", "a") as f:  # per-call history for the System screen
        f.write(json.dumps({"t": round(time.time()), "tag": tag, "cost": cost}) + "\n")
    return json.loads(m.group(0)), cost
