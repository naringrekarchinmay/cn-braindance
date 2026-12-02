#!/usr/bin/env python3
"""Builds docs/architecture.html (editable source) for the README diagram.

Render to PNG with any Chromium:
  chrome --headless=new --hide-scrollbars --force-device-scale-factor=2 --window-size=1640,1200 \
         --virtual-time-budget=4000 --screenshot=docs/architecture.png docs/architecture.html
  then crop to 3280x2020 (the headless window reserves some height for its frame)

Icons: Simple Icons (CC0) for brands, Tabler Icons (MIT) for the rest. Pass the folder they were
downloaded to (si-<name>.svg / tb-<name>.svg) as the first argument.
"""
import re
import sys
from pathlib import Path

ICONS = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("icons")
OUT = Path(__file__).resolve().parent / "architecture.html"

BG, PANEL, LINE, TEXT, DIM, MUTE = "#0a0a0c", "#111114", "#2c2c2c", "#e9e9e4", "#c4c4bc", "#8a8a80"
Y, C, R = "#fcee0a", "#00f0ff", "#ff003c"
W, H = 1640, 1010


def icon(name, x, y, size=26, color=TEXT):
    """Inline a 24×24 icon at (x, y). Brands are filled paths; Tabler icons are strokes."""
    src = (ICONS / name).read_text()
    inner = re.search(r"<svg[^>]*>(.*)</svg>", src, re.S).group(1)
    inner = re.sub(r"<title>.*?</title>", "", inner, flags=re.S)
    if name.startswith("si-"):
        return f'<svg x="{x}" y="{y}" width="{size}" height="{size}" viewBox="0 0 24 24" fill="{color}">{inner}</svg>'
    inner = re.sub(r'<path stroke="none" d="M0 0h24v24H0z" fill="none"\s*/>', "", inner)
    return (f'<svg x="{x}" y="{y}" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{inner}</svg>')


def box(x, y, w, h, accent=LINE, fill=PANEL, cut=14, dash=False):
    pts = f"{x},{y} {x + w - cut},{y} {x + w},{y + cut} {x + w},{y + h} {x},{y + h}"
    d = ' stroke-dasharray="6 5"' if dash else ""
    return (f'<polygon points="{pts}" fill="{fill}" stroke="{LINE}" stroke-width="1"{d}/>'
            f'<rect x="{x}" y="{y}" width="3" height="{h}" fill="{accent}"/>')


def text(x, y, s, size=15, color=TEXT, font="head", weight=700, anchor="start", spacing=0.04):
    fam = {"head": "Rajdhani", "mono": "Share Tech Mono", "body": "Chakra Petch"}[font]
    return (f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{size}" font-weight="{weight}" fill="{color}" '
            f'text-anchor="{anchor}" letter-spacing="{spacing}em">{s}</text>')


def card(x, y, w, h, icons, title, lines, accent=LINE, title_color=TEXT, dash=False):
    out = box(x, y, w, h, accent, dash=dash)
    ix = x + 16
    for name, color in icons:
        out += icon(name, ix, y + 15, 24, color)
        ix += 32
    out += text(ix + 4, y + 34, title, 17, title_color)
    for i, ln in enumerate(lines):
        out += text(x + 16, y + 58 + i * 17, ln, 12.5, DIM, "mono", 400, spacing=0.02)
    return out


def arrow(pts, color="#5c5c56", label=None, lx=None, ly=None, both=False, dash=False):
    d = "M" + " L".join(f"{x},{y}" for x, y in pts)
    mk = ' marker-end="url(#ah)"' + (' marker-start="url(#ah)"' if both else "")
    dd = ' stroke-dasharray="5 4"' if dash else ""
    out = f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.6"{mk}{dd}/>'
    if label:
        out += (f'<rect x="{lx - 4}" y="{ly - 12}" width="{len(label) * 6.6 + 8}" height="16" fill="{BG}"/>'
                + text(lx, ly, label, 11.5, MUTE, "mono", 400, spacing=0.03))
    return out


bg = [f'<rect width="{W}" height="{H}" fill="{BG}"/>', f'<rect width="{W}" height="{H}" fill="url(#scan)"/>']
parts, wires = [], []  # wires are drawn first so cards sit on top of them

# ── header + legend ──
parts += [text(40, 58, "CN BRAINDANCE", 40, Y, spacing=0.03),
          text(40, 84, "// ARCHITECTURE · 24/7 PERSONAL BRIEFING MACHINE ON A 2017 THINKPAD", 14, C, "mono", 400, spacing=0.08)]
lx = 1080
for col, lab in [(C, "RUNS LOCALLY"), (Y, "CLOUD LLM"), (R, "PRIVATE · NEVER SENT TO AN LLM")]:
    parts += [f'<rect x="{lx}" y="46" width="14" height="14" fill="{col}"/>', text(lx + 22, 58, lab, 12.5, DIM, "mono", 400)]
    lx += {"RUNS LOCALLY": 150, "CLOUD LLM": 120}.get(lab, 0)

# ── sources ──
SX, SW, SH = 40, 262, 112
rows = [150, 310, 470, 630, 790]
parts.append(text(SX, 135, "> SOURCES", 14, Y, "mono", 400, spacing=0.12))
parts += [
    card(SX, rows[0], SW, SH, [("si-rss.svg", "#f26522")], "RSS feeds", ["13 AI news sources", "TechCrunch, Verge, Ars, OpenAI…"]),
    card(SX, rows[1], SW, SH, [("si-arxiv.svg", "#b31b1b"), ("si-huggingface.svg", "#ffd21e")], "arXiv + Hugging Face",
         ["topic searches tuned to my repos", "+ daily trending papers"]),
    card(SX, rows[2], SW, SH, [("si-github.svg", TEXT)], "GitHub API", ["my public repos: commits,", "languages, READMEs"]),
    card(SX, rows[3], SW, SH, [("si-instructure.svg", R)], "Canvas LMS API", ["assignments, submission status,", "announcements + class timetable"],
         accent=R, dash=True),
    card(SX, rows[4], SW, SH, [("si-yahoo.svg", "#a78bfa")], "Yahoo Finance", ["47-ticker AI supply-chain", "watchlist: quotes + headlines"]),
]

# ── the box ──
BX, BY, BW, BH = 352, 112, 860, 840
bg.append(box(BX, BY, BW, BH, Y, fill="#0d0d10", cut=22))  # background layer: wires run on top of the panel
parts += [icon("si-lenovo.svg", BX + 18, BY + 14, 22, "#e2231a"), icon("si-ubuntu.svg", BX + 48, BY + 14, 22, "#e95420"),
          text(BX + 80, BY + 32, "THINKPAD X1 YOGA · I5-7300U · 16 GB · NO GPU · UBUNTU · ON 24/7", 15, TEXT, spacing=0.06)]

JX, JW, JH = 384, 236, 84
jobs = [("build_digest.py", "news · 4:30 AM", C), ("research.py", "papers · 4:40 AM", C), ("projects.py", "repos · 4:20 AM", C),
        ("schedule.py", "every 15 min · plain code", R), ("stocks.py", "2 PM + ±5% alerts", C)]
for (name, sub, acc), ry in zip(jobs, rows):
    jy = ry + (SH - JH) // 2
    parts.append(card(JX, jy, JW, JH, [("tb-clock.svg", acc)], name, [sub], accent=acc, dash=acc == R))
    wires.append(arrow([(SX + SW, ry + SH // 2), (JX - 4, ry + SH // 2)]))

# middle column
MX, MW = 690, 250
HERMES = (MX, 150, MW, 112)
OLLAMA = (MX, 300, MW, 128)
STORE = (MX, 470, MW, 112)
BOT = (MX, 790, MW, 112)
parts += [
    card(*HERMES, [("tb-brain.svg", Y)], "Hermes Agent", ["editor + paper picks + repo notes", "hermes -z · no tools · $0.004/call"], accent=Y, title_color=Y),
    card(*OLLAMA, [("si-ollama.svg", C)], "Ollama · CPU", ["qwen3 1.7B   chat + summaries", "gemma3 4B    memory extraction", "all-MiniLM   recall by meaning"],
         accent=C, title_color=C),
    card(*STORE, [("tb-database.svg", C)], "Local data", ["site/*.json · bot memory (SQLite)", "run history · logs · metrics"], accent=C),
    card(*BOT, [("si-discord.svg", "#5865f2")], "Neuromancer bot", ["local chat + long-term memory", "!remember · !memories · !stocks"], accent=C),
]
# right column inside the box
RX, RW = 986, 200
SERVER = (RX, 470, RW, 112)
PUSH = (RX, 640, RW, 100)
parts += [
    card(*SERVER, [("tb-server.svg", C)], "server.py", ["web app + push API", "bound to 127.0.0.1"], accent=C),
    card(*PUSH, [("tb-bell.svg", C)], "push.py", ["Web Push (VAPID)", "5 AM · deadlines · class"], accent=C),
]

# ── outside, right ──
OX = 1262
CLOUD = (OX, 150, 338, 112)
TAIL = (OX, 470, 180, 112)
PHONE = (OX + 206, 430, 132, 92)
MAC = (OX + 206, 534, 132, 92)
APPLE = (OX, 640, 180, 100)
DISC = (OX, 790, 338, 112)
parts += [
    card(*CLOUD, [("si-openrouter.svg", Y), ("si-deepseek.svg", "#4d6bfe")], "OpenRouter → DeepSeek", ["V4.1 Flash · ~$0.30–0.50 / month", "never sees schedule or chat"],
         accent=Y, title_color=Y),
    card(*TAIL, [("si-tailscale.svg", TEXT)], "Tailscale", ["serve · HTTPS", "my devices only"], accent=C),
    card(*PHONE, [("si-apple.svg", TEXT)], "iPhone", ["home-screen app"]),
    card(*MAC, [("tb-device-laptop.svg", TEXT)], "Mac", ["browser"]),
    card(*APPLE, [("si-apple.svg", TEXT)], "Apple Push", ["web.push.apple.com"]),
    card(*DISC, [("si-discord.svg", "#5865f2")], "Discord · my private server", ["#general chat · #stocks-update", "DM alerts when AC power drops"]),
]

# ── wiring ──
mid = lambda b: b[1] + b[3] // 2
jy = lambda i: rows[i] + SH // 2
JR = JX + JW
wires += [
    arrow([(JR, jy(0) - 12), (MX - 4, mid(HERMES) - 12)], color=Y, label="editor", lx=JR + 10, ly=jy(0) - 22),
    arrow([(JR, jy(1)), (650, jy(1)), (650, mid(HERMES) + 18), (MX - 4, mid(HERMES) + 18)], color=Y),
    arrow([(JR, jy(2)), (662, jy(2)), (662, mid(HERMES) + 34), (MX - 4, mid(HERMES) + 34)], color=Y),
    arrow([(JR, jy(0) + 14), (636, jy(0) + 14), (636, mid(OLLAMA) - 20), (MX - 4, mid(OLLAMA) - 20)], color=C,
          label="per-article summaries", lx=520, ly=jy(0) + 52),
    arrow([(JR, jy(3)), (674, jy(3)), (674, mid(STORE) + 22), (MX - 4, mid(STORE) + 22)], color=R, dash=True),
    arrow([(JR, jy(2) + 22), (MX - 4, jy(2) + 22)]),
    arrow([(JR, jy(4) + 18), (662, jy(4) + 18), (662, 934), (OX + 60, 934), (OX + 60, DISC[1] + DISC[3] + 4)],
          label="posts briefings + alerts", lx=1000, ly=928),
    arrow([(MX + MW, mid(HERMES)), (OX - 4, mid(CLOUD))], color=Y, label="HTTPS", lx=1140, ly=mid(HERMES) - 8),
    arrow([(MX + MW, mid(STORE)), (RX - 4, mid(STORE))]),
    arrow([(RX + RW, mid(SERVER)), (OX - 4, mid(SERVER))]),
    arrow([(OX + TAIL[2], mid(TAIL) - 18), (PHONE[0] - 4, mid(PHONE))]),
    arrow([(OX + TAIL[2], mid(TAIL) + 18), (MAC[0] - 4, mid(MAC))]),
    arrow([(MX + MW - 60, STORE[1] + STORE[3]), (MX + MW - 60, mid(PUSH)), (RX - 4, mid(PUSH))], label="5 AM summary", lx=MX + MW - 50, ly=mid(PUSH) - 10),
    arrow([(JR, jy(3) + 20), (660, jy(3) + 20), (660, PUSH[1] + PUSH[3] - 18), (RX - 4, PUSH[1] + PUSH[3] - 18)], color=R, dash=True,
          label="deadline + class reminders", lx=JR + 12, ly=jy(3) + 46),
    arrow([(RX + RW, mid(PUSH)), (OX - 4, mid(APPLE))]),
    arrow([(OX + APPLE[2], mid(APPLE)), (OX + APPLE[2] + 26 + 40, mid(APPLE)), (OX + APPLE[2] + 66, PHONE[1] + PHONE[3] + 4)]),
    arrow([(MX + MW, mid(BOT)), (OX - 4, mid(DISC))], both=True, label="chat", lx=1110, ly=mid(BOT) - 10),
    arrow([(MX + MW // 2, BOT[1]), (MX + MW // 2, OLLAMA[1] + OLLAMA[3] + 4)], color=C, dash=True),
]
wires.append(text(MX + MW // 2 + 8, 770, "local inference", 11.5, MUTE, "mono", 400))

# ── footer: the privacy rule ──
parts += [f'<rect x="40" y="968" width="10" height="10" fill="{R}"/>',
          text(58, 978, "Coursework path: Canvas + timetable → schedule.py → phone. Plain code only: no LLM, local or cloud, ever reads it.",
               13, DIM, "mono", 400),
          text(W - 40, 978, "battery lasts ~1 h → AC loss pings phone + Discord", 13, MUTE, "mono", 400, anchor="end")]

svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
       '<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
       '<path d="M0,0 L10,5 L0,10 z" fill="#8a8a80"/></marker>'
       '<pattern id="scan" width="4" height="4" patternUnits="userSpaceOnUse"><rect width="4" height="1" fill="rgba(255,255,255,0.018)"/></pattern></defs>'
       + "".join(bg + wires + parts) + "</svg>")

OUT.write_text(f"""<!doctype html><html><head><meta charset="utf-8"><title>CN Braindance architecture</title>
<link href="https://fonts.googleapis.com/css2?family=Rajdhani:wght@500;700&family=Share+Tech+Mono&family=Chakra+Petch:wght@400&display=swap" rel="stylesheet">
<style>html,body{{margin:0;background:{BG}}}</style></head><body>{svg}</body></html>""")
print(f"wrote {OUT}")
