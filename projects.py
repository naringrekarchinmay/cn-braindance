#!/usr/bin/env python3
"""Daily snapshot of the GitHub projects: repo facts from the GitHub API, then one Hermes call that
writes a status line + next step per repo and links related papers. Writes site/projects.json.

Runs before research.py, which reads the repo list from here so new projects get paper picks too."""
import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from hermes_client import ask_json

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "site"
from config import CFG

USER = CFG["github_user"]
API = "https://api.github.com"
UA = "cn-braindance/0.1"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def gh(path, raw=False):
    headers = {"User-Agent": UA, "Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json"}
    req = urllib.request.Request(API + path, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read()
    return body.decode("utf-8", "replace") if raw else json.loads(body)


def readme_excerpt(md):
    md = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", md)             # images / badges
    md = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", md)          # links → text
    md = re.sub(r"<[^>]+>", "", md)
    return re.sub(r"\n{3,}", "\n\n", md).strip()[:1800]


def fetch_repos():
    repos = []
    for r in gh(f"/users/{USER}/repos?per_page=100&sort=pushed"):
        if r["fork"] or r["archived"]:
            continue
        name = r["name"]
        try:
            commits = [{"date": c["commit"]["author"]["date"], "msg": c["commit"]["message"].splitlines()[0][:120],
                        "url": c["html_url"]} for c in gh(f"/repos/{USER}/{name}/commits?per_page=6")]
        except Exception:
            commits = []
        try:
            langs = gh(f"/repos/{USER}/{name}/languages")
        except Exception:
            langs = {}
        try:
            readme = readme_excerpt(gh(f"/repos/{USER}/{name}/readme", raw=True))
        except Exception:
            readme = ""
        total = sum(langs.values()) or 1
        repos.append({
            "name": name, "url": r["html_url"], "homepage": r.get("homepage") or None,
            "description": r.get("description") or "", "topics": r.get("topics") or [],
            "language": r.get("language"), "languages": {k: round(100 * v / total) for k, v in langs.items()},
            "stars": r["stargazers_count"], "open_issues": r["open_issues_count"],
            "pushed_at": r["pushed_at"], "created_at": r["created_at"],
            "commits": commits, "readme": readme,
        })
        log(f"  {name}: {len(commits)} commits, {len(langs)} languages, readme {len(readme)} chars")
    return repos


def paper_pool():
    """Papers the reader has seen recently (daily picks archive) plus everything saved to the library."""
    pool = {}
    for f in sorted((SITE / "archive").glob("research-*.json"))[-21:]:
        for p in json.loads(f.read_text())["papers"]:
            pool[p["id"]] = {"id": p["id"], "title": p["title"], "brief": p["brief"][:400], "url": p["url"]}
    lib = SITE / "papers" / "library.json"
    for e in (json.loads(lib.read_text()) if lib.exists() else []):
        pool.setdefault(e["id"], {"id": e["id"], "title": e["title"], "brief": "", "url": f"https://arxiv.org/abs/{e['id']}"})
    return pool


PROMPT = """You are a mentor reviewing a data analytics / ML student's GitHub projects each morning.

REPOS:
{repos}

RECENT RESEARCH PAPERS (id | title | brief):
{papers}

For EVERY repo return:
- "summary": one sentence, what the project is (plain English).
- "status": one short sentence on where it stands, based on the recent commits and README (e.g. "Active: added CI and a live dashboard last week").
- "next_step": 1-2 sentences: one concrete, small, high-value thing to do next (a specific experiment, test, doc, or feature).
  Tie it to a paper when one genuinely fits.
- "papers": up to 3 paper ids from the list that are genuinely relevant to this repo ([] if none).
Reply with ONLY JSON: {{"repos": [{{"name": "...", "summary": "...", "status": "...", "next_step": "...", "papers": ["..."]}}]}}"""


def main():
    t0 = time.time()
    log("Fetching GitHub repos…")
    repos = fetch_repos()
    if not repos:
        log("No repos returned — keeping the previous projects.json")
        return 1
    pool = paper_pool()

    def describe(r):
        commits = "\n".join(f"    {c['date'][:10]} {c['msg']}" for c in r["commits"][:5])
        return (f"## {r['name']} ({r['language']}; topics: {', '.join(r['topics']) or '-'})\n"
                f"Description: {r['description'] or '-'}\nRecent commits:\n{commits or '    (none)'}\n"
                f"README excerpt:\n{r['readme'][:1200]}\n")
    papers = "\n".join(f"{p['id']} | {p['title']} | {p['brief']}" for p in pool.values()) or "(none yet)"
    notes = {}
    try:
        out, cost = ask_json(PROMPT.format(repos="\n".join(map(describe, repos)), papers=papers), "projects")
        notes = {n.get("name"): n for n in out.get("repos", [])}
        log(f"  projects editor cost ≈ ${cost}")
    except Exception as e:
        log(f"  ! Hermes notes failed, publishing repo facts only: {e}")

    for r in repos:
        n = notes.get(r["name"], {})
        r["summary"] = n.get("summary") or r["description"]
        r["status"] = n.get("status", "")
        r["next_step"] = n.get("next_step", "")
        r["papers"] = [pool[i] for i in n.get("papers", []) if i in pool][:3]
        del r["readme"]  # only needed for the prompt

    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "user": USER, "repos": repos}
    tmp = SITE / "projects.json.tmp"
    tmp.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    tmp.replace(SITE / "projects.json")
    log(f"Done in {time.time() - t0:.0f}s: {len(repos)} repos → site/projects.json")


if __name__ == "__main__":
    import runlog
    with runlog.run("projects") as r:
        code = main()
        r["summary"] = f"{len(json.loads((SITE / 'projects.json').read_text())['repos'])} repos"
        if code:
            r.update(status="fail", error="GitHub returned no repos")
    raise SystemExit(code)
