#!/usr/bin/env python3
"""Daily research picks: gather fresh papers (arXiv topic searches tuned to research_profile.json,
plus Hugging Face trending), let Hermes pick the ones worth reading, write site/research.json."""
import json
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hermes_client import ask_json

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "site"
SEEN_FILE = ROOT / "research_seen.json"
UA = "cn-braindance/0.1 (personal research digest)"
ATOM = {"a": "http://www.w3.org/2005/Atom"}
FRESH = timedelta(days=4)  # arXiv doesn't announce on weekends, so look back a few days
SEEN_DAYS = 45             # don't re-recommend a paper within this many days


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for n in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception:
            if n == 2:
                raise
            time.sleep(10 * (n + 1))


def clean(s):
    return " ".join((s or "").split())


def arxiv_search(topic, query, cutoff):
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({
        "search_query": query, "sortBy": "submittedDate", "sortOrder": "descending", "max_results": 15})
    out = []
    for e in ET.fromstring(get(url)).findall("a:entry", ATOM):
        published = datetime.fromisoformat(e.find("a:published", ATOM).text.replace("Z", "+00:00"))
        if published < cutoff:
            continue
        pid = e.find("a:id", ATOM).text.rsplit("/", 1)[-1].split("v")[0]
        out.append({
            "id": pid, "topic": topic, "title": clean(e.find("a:title", ATOM).text),
            "abstract": clean(e.find("a:summary", ATOM).text),
            "authors": [clean(a.find("a:name", ATOM).text) for a in e.findall("a:author", ATOM)],
            "published": published.isoformat(), "upvotes": None, "source": "arXiv",
        })
    return out


def hf_trending(cutoff):
    out = []
    for p in json.loads(get("https://huggingface.co/api/daily_papers?limit=50")):
        pp = p["paper"]
        published = datetime.fromisoformat(pp["publishedAt"].replace("Z", "+00:00"))
        if published < cutoff - timedelta(days=3):  # trending lags submission a little
            continue
        out.append({
            "id": pp["id"], "topic": "Trending", "title": clean(pp["title"]), "abstract": clean(pp.get("summary")),
            "authors": [a.get("name", "") for a in pp.get("authors", [])],
            "published": published.isoformat(), "upvotes": pp.get("upvotes", 0), "source": "Hugging Face",
        })
    return sorted(out, key=lambda p: -(p["upvotes"] or 0))[:25]


def project_notes(profile):
    """Repo → short description. Live from projects.json (so new repos count), else the hand-written profile."""
    try:
        repos = json.loads((SITE / "projects.json").read_text())["repos"]
        return {r["name"]: f"{r['summary']} (topics: {', '.join(r['topics']) or '-'}; {r['status']})" for r in repos}
    except (OSError, ValueError, KeyError):
        return profile["projects"]


PROMPT = """You pick research papers for one reader and brief them. Reader profile:
{about}

Their projects:
{projects}

Candidate papers (id | topic | title | abstract):
{papers}

Choose:
- "for_you": the {n_you} papers most useful for the reader's projects and learning. Favour practical methods
  they could try (evaluation, leakage, forecasting intervals, EHR modelling, recommenders, RAG, LLM judging).
  Skip papers that are only loosely related.
- "trending": the {n_trend} most important general AI/ML papers among the "Trending" topic ones (not already in for_you).

For each pick write, in plain English for a student:
- "brief": 3 sentences: the problem, the idea, the result.
- "why": 1 sentence. For for_you, name the specific project it helps and how. For trending, why it matters to the field.
- "level": "Intro", "Intermediate" or "Advanced" (how hard the paper is to read).
Use only facts from the abstract. Reply with ONLY JSON:
{{"for_you": [{{"id": "...", "brief": "...", "why": "...", "level": "..."}}],
  "trending": [{{"id": "...", "brief": "...", "why": "...", "level": "..."}}]}}"""


def main():
    t0 = time.time()
    profile = json.loads((ROOT / "research_profile.json").read_text())
    now = datetime.now(timezone.utc)
    cutoff = now - FRESH
    seen = json.loads(SEEN_FILE.read_text()) if SEEN_FILE.exists() else {}

    cands = {}
    for topic, query in profile["arxiv_queries"]:
        try:
            got = arxiv_search(topic, query, cutoff)
            log(f"  arXiv {topic}: {len(got)} fresh")
            for p in got:
                cands.setdefault(p["id"], p)
        except Exception as e:
            log(f"  ! arXiv {topic}: {e}")
        time.sleep(3)  # arXiv API etiquette: one request every 3 seconds
    try:
        got = hf_trending(cutoff)
        log(f"  Hugging Face trending: {len(got)}")
        for p in got:
            cands.setdefault(p["id"], p)
    except Exception as e:
        log(f"  ! Hugging Face: {e}")

    cands = {k: v for k, v in cands.items() if k not in seen}
    log(f"{len(cands)} new candidates")
    if not cands:
        log("Nothing new — keeping yesterday's research.json")
        return 1

    listing = "\n".join(f"{p['id']} | {p['topic']} | {p['title']} | {p['abstract'][:900]}" for p in cands.values())
    projects = "\n".join(f"- {k}: {v}" for k, v in project_notes(profile).items())
    picks, cost = ask_json(PROMPT.format(about=profile["about"], projects=projects, papers=listing,
                                         n_you=profile["picks_for_you"], n_trend=profile["picks_trending"]), "research")
    log(f"  research editor cost ≈ ${cost}")

    papers = []
    for section in ("for_you", "trending"):
        for pick in picks.get(section, []):
            p = cands.get(str(pick.get("id", "")).split("v")[0])
            if not p or any(x["id"] == p["id"] for x in papers):
                continue
            papers.append({
                "id": p["id"], "section": section, "topic": p["topic"], "title": p["title"],
                "authors": p["authors"][:3] + (["et al."] if len(p["authors"]) > 3 else []),
                "published": p["published"], "upvotes": p["upvotes"],
                "brief": pick.get("brief", ""), "why": pick.get("why", ""), "level": pick.get("level", ""),
                "url": f"https://arxiv.org/abs/{p['id']}", "pdf": f"https://arxiv.org/pdf/{p['id']}",
            })
            seen[p["id"]] = now.date().isoformat()

    out = {"generated_at": now.isoformat(timespec="seconds"), "papers": papers}
    payload = json.dumps(out, indent=1, ensure_ascii=False)
    tmp = SITE / "research.json.tmp"
    tmp.write_text(payload)
    tmp.replace(SITE / "research.json")
    (SITE / "archive").mkdir(exist_ok=True)
    (SITE / "archive" / f"research-{datetime.now():%Y-%m-%d}.json").write_text(payload)

    keep = (now - timedelta(days=SEEN_DAYS)).date().isoformat()
    SEEN_FILE.write_text(json.dumps({k: v for k, v in seen.items() if v >= keep}))
    log(f"Done in {time.time() - t0:.0f}s: {len(papers)} papers → site/research.json")


if __name__ == "__main__":
    import runlog
    with runlog.run("research") as r:
        code = main()
        r["summary"] = f"{len(json.loads((SITE / 'research.json').read_text())['papers'])} papers"
        if code:
            r.update(status="fail", error="no new candidate papers")
    raise SystemExit(code)
