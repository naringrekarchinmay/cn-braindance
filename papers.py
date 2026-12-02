"""Save an arXiv paper to the laptop and write a deep reading brief from its full text.

Files live in site/papers/: <id>.pdf, <id>.json (status + brief), library.json (index for the app).
"""
import io
import json
import re
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from pypdf import PdfReader

from hermes_client import ask_json

ROOT = Path(__file__).resolve().parent
DIR = ROOT / "site" / "papers"
ARXIV_ID = re.compile(r"^\d{4}\.\d{4,5}$")
MAX_PDF = 40 * 1024 * 1024
_lock = threading.Lock()
_running = set()

PROMPT = """You are helping a data analytics / ML student read a research paper.
Their projects: {projects}

Paper: {title}
Full text (may be truncated):
{text}

Write a reading brief. Plain English, concrete, no hype. Reply with ONLY JSON:
{{"tldr": "2 sentences",
  "key_ideas": ["3-5 bullets, each one sentence"],
  "method": "3-4 sentences on how it works",
  "results": "2-3 sentences with the main numbers",
  "limitations": "1-2 sentences",
  "try_it": "2-3 sentences: a specific, small experiment they could run in one of their projects",
  "read_first": "which sections/figures to read first if short on time",
  "glossary": [{{"term": "...", "meaning": "one short sentence"}}]}}"""


def _write(pid, data):
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = DIR / f"{pid}.json.tmp"
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    tmp.replace(DIR / f"{pid}.json")


def _library_add(entry):
    with _lock:
        path = DIR / "library.json"
        lib = json.loads(path.read_text()) if path.exists() else []
        lib = [e for e in lib if e["id"] != entry["id"]] + [entry]
        path.write_text(json.dumps(lib, indent=1, ensure_ascii=False))


def _work(pid, title):
    status = {"id": pid, "title": title, "status": "downloading", "started": time.time()}
    _write(pid, status)
    try:
        req = urllib.request.Request(f"https://arxiv.org/pdf/{pid}", headers={"User-Agent": "cn-braindance/0.1"})
        with urllib.request.urlopen(req, timeout=120) as r:
            pdf = r.read(MAX_PDF + 1)
        if len(pdf) > MAX_PDF or not pdf.startswith(b"%PDF"):
            raise ValueError("not a PDF or too large")
        (DIR / f"{pid}.pdf").write_bytes(pdf)

        status["status"] = "reading"
        _write(pid, status)
        reader = PdfReader(io.BytesIO(pdf))
        text = "\n".join((pg.extract_text() or "") for pg in reader.pages[:30])
        text = re.sub(r"[ \t]+", " ", text)[:90_000]

        profile = json.loads((ROOT / "research_profile.json").read_text())
        projects = "; ".join(f"{k} ({v})" for k, v in profile["projects"].items())
        brief, cost = ask_json(PROMPT.format(projects=projects, title=title, text=text), "paper", timeout=900)

        status.update(status="done", brief=brief, pages=len(reader.pages), cost=cost,
                      saved=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        _write(pid, status)
        _library_add({"id": pid, "title": title, "saved": status["saved"], "pages": len(reader.pages)})
    except Exception as e:
        status.update(status="error", error=str(e)[:300])
        _write(pid, status)
    finally:
        _running.discard(pid)


def save(pid, title):
    """Start saving in the background. Returns False for an invalid id."""
    pid = pid.split("v")[0]
    if not ARXIV_ID.match(pid):
        return False
    current = DIR / f"{pid}.json"
    if pid in _running or (current.exists() and json.loads(current.read_text()).get("status") == "done"):
        return True
    _running.add(pid)
    threading.Thread(target=_work, args=(pid, str(title)[:300]), daemon=True).start()
    return True
