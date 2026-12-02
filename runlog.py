"""Each scheduled job records one line per run in data/runs.jsonl, for the System screen."""
import json
import time
from contextlib import contextmanager
from pathlib import Path

RUNS = Path(__file__).resolve().parent / "data" / "runs.jsonl"
KEEP = 400  # lines


@contextmanager
def run(job):
    """Usage: `with run("news") as r: ...; r["summary"] = "17 stories"`. Set r["status"] = "fail" to flag a soft failure."""
    rec = {"job": job, "start": round(time.time()), "status": "ok"}
    try:
        yield rec
    except BaseException as e:
        rec["status"] = "fail"
        rec["error"] = f"{type(e).__name__}: {e}"[:300]
        raise
    finally:
        rec["end"] = round(time.time())
        RUNS.parent.mkdir(exist_ok=True)
        lines = RUNS.read_text().splitlines() if RUNS.exists() else []
        lines.append(json.dumps(rec))
        RUNS.write_text("\n".join(lines[-KEEP:]) + "\n")


def recent(job=None, n=10):
    if not RUNS.exists():
        return []
    rows = [json.loads(l) for l in RUNS.read_text().splitlines() if l.strip()]
    return [r for r in rows if job is None or r["job"] == job][-n:][::-1]
