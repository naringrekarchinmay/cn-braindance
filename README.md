# CN Braindance

**A personal morning-briefing machine running 24/7 on an old laptop.** Every morning it reads the last 24 hours of AI news, picks research papers that fit my own GitHub projects, reviews those projects, syncs my Canvas coursework, and hands it all to my phone at 5 AM — as a Cyberpunk-styled web app, push notifications, and a Discord bot.

The hardware is a 2017 ThinkPad X1 Yoga (i5-7300U, 16 GB RAM, no GPU, battery mostly dead). Everything is built around what that machine can actually do.

<p align="center">
  <img src="docs/screenshots/hub-mac.png" width="820" alt="Hub home screen: five hexagon nodes around a sync-status core">
</p>

<p align="center">
  <img src="docs/screenshots/hub-phone.jpg" width="250" alt="Hub on iPhone">
  &nbsp;
  <img src="docs/screenshots/news-phone.jpg" width="250" alt="News brief on iPhone">
  &nbsp;
  <img src="docs/screenshots/schedule-phone.jpg" width="250" alt="Schedule on iPhone (demo data)">
</p>

## What it does

| Module | What happens | Where the AI runs |
|---|---|---|
| **News** | 13 RSS feeds → last 24 h → each article summarized → an editor pass merges duplicate coverage, drops off-topic items, ranks, and writes a 3–5 bullet "What to know" | Summaries: **local** Qwen3 1.7B · Editor: Hermes Agent → DeepSeek (≈ $0.004/call) |
| **Research** | arXiv topic searches tuned to my repos + Hugging Face trending → 5 papers "for your projects" and 3 "trending", each with a brief and *why it matters to you*. One tap downloads the PDF and writes a deep brief (method, results, limitations, an experiment to try in my code) | Hermes → DeepSeek |
| **Projects** | GitHub API snapshot of my public repos (commits, languages, README) → a status line, a concrete next step, and related papers per repo | Hermes → DeepSeek |
| **Schedule** | Canvas API (assignments, quizzes, discussions, submission status, announcements) + a weekly class timetable → timeline, new/moved detection, push 24 h before a deadline and 30 min before class | **No AI. Never leaves the laptop.** |
| **System** | CPU temperature history, memory/disk, battery and AC power, every scheduled job's last runs and logs, AI spend, run-now buttons | — |
| **Discord: Neuromancer** | Chat bot with long-term memory (`!remember`, `!memories`, `!forget`), automatic fact extraction, recall by meaning | **Local**: Qwen3 1.7B chat, Gemma3 4B fact extraction, all-MiniLM embeddings |
| **Discord: stocks** | Weekday 2 PM briefing of a 47-ticker AI supply-chain watchlist: prices, 1D/5D/1M moves, biggest movers with headlines; ±5% intraday alerts | None: verbatim headlines (a small model summarizing them invented causes) |

Morning run (systemd timers): **4:20** projects → **4:30** news → **4:40** research → **5:00** push notification. Total cloud cost ≈ $0.30–0.50 a month.

## Architecture

<p align="center"><img src="docs/architecture.png" width="100%" alt="CN Braindance architecture: sources → jobs on the ThinkPad → local models / cloud LLM → app, push and Discord"></p>

<details><summary>Text version (Mermaid)</summary>

```mermaid
flowchart LR
  subgraph SRC["Sources"]
    RSS["13 AI news RSS feeds"]
    ARX["arXiv API +<br/>Hugging Face daily papers"]
    GH["GitHub API"]
    CAN["Canvas LMS API"]
    YF["Yahoo Finance<br/>quotes + RSS"]
  end

  subgraph BOX["ThinkPad · Ubuntu · runs 24/7 (systemd user timers)"]
    direction TB
    subgraph JOBS["Scheduled jobs"]
      NEWS["build_digest.py<br/>4:30"]
      RES["research.py<br/>4:40"]
      PROJ["projects.py<br/>4:20"]
      SCH["schedule.py<br/>every 15 min"]
      STK["stocks.py<br/>2 PM + alerts"]
    end
    OLL["Ollama (CPU)<br/>qwen3:1.7b · gemma3:4b · all-minilm"]
    HER["Hermes Agent<br/>(hermes -z, no tools)"]
    DATA[("site/*.json<br/>data/ SQLite + logs")]
    SRV["server.py<br/>static app + push API"]
    BOT["discord_bot.py<br/>Neuromancer + memory"]
    PUSH["push.py<br/>Web Push (VAPID)"]
  end

  OR["OpenRouter →<br/>DeepSeek V4.1 Flash"]
  TS["tailscale serve<br/>HTTPS, tailnet-only"]
  DC["Discord"]
  APN["Apple Push"]
  PHONE["iPhone PWA<br/>(home-screen app)"]
  MAC["Mac browser"]

  RSS --> NEWS
  ARX --> RES
  GH --> PROJ
  CAN --> SCH
  YF --> STK

  NEWS -- "per-article summaries" --> OLL
  NEWS -- "editor pass" --> HER
  RES --> HER
  PROJ --> HER
  HER --> OR

  NEWS & RES & PROJ & SCH --> DATA
  DATA --> SRV --> TS --> PHONE & MAC
  SCH -- "deadline + class reminders" --> PUSH
  DATA -- "5 AM summary" --> PUSH
  PUSH --> APN --> PHONE

  BOT <--> DC
  BOT --> OLL
  STK --> DC

  classDef local fill:#111114,stroke:#00f0ff,color:#e9e9e4
  classDef cloud fill:#111114,stroke:#fcee0a,color:#e9e9e4
  classDef private fill:#111114,stroke:#ff003c,color:#e9e9e4
  class OLL,BOT,SRV,DATA,PUSH local
  class OR,HER cloud
  class SCH,CAN private
```

</details>

Diagram source: [`docs/make_architecture.py`](docs/make_architecture.py) → `docs/architecture.html` → PNG.

**Design decisions worth knowing**

- **Local where it's fast enough, cloud where it isn't.** Hermes sends ~4–8K tokens of instructions per step; at ~36 tok/s prompt processing on this CPU that's minutes per step, so the agent's "brain" is a cheap cloud model while the bulk per-article work stays local.
- **Laptop-only data stays laptop-only.** Canvas and the timetable are processed with plain code. Nothing schedule-related is ever sent to an LLM.
- **Facts over vibes for money.** The stock briefing shows prices and verbatim headlines and never recommends trades.
- **Built to survive sleep and power loss.** The battery lasts ~1 h, so the app alerts (push + Discord DM) the moment AC drops; jobs wait for Wi-Fi after resume; a failed feed keeps its last good data instead of vanishing (and can't fake "new" items); morning jobs refuse to fire at 7 PM after a long sleep.
- **Private by network, not by login.** The app is bound to `127.0.0.1` and published only inside a Tailscale tailnet with HTTPS (`tailscale serve`), which also makes iOS push and the installable PWA work.

## Screens

| | |
|---|---|
| ![Boot](docs/screenshots/boot.png) **Boot**: real status lines (feeds, models, thermals) on the first open of the day | ![News](docs/screenshots/news-mac.png) **News**: "What to know" + ranked, de-duplicated stories with every source |
| ![Research](docs/screenshots/research-mac.png) **Research**: papers matched to my repos, with "why for you" and one-tap PDF + deep brief | ![Projects](docs/screenshots/projects-mac.png) **Projects**: status and next step per repo from its real commits |
| ![Schedule](docs/screenshots/schedule-mac.png) **Schedule** (demo data): submission status, missing work, announcements, class timetable | ![System](docs/screenshots/system-mac.png) **System**: here flagging a real failed morning alert after a power outage |

The Schedule screenshots use made-up courses; real coursework never leaves the laptop.

## Setup (sketch)

Tested on Ubuntu 26.04 with Python 3.14.

1. **Ollama** + models: `ollama pull qwen3:1.7b gemma3:4b all-minilm`
2. **Hermes Agent** (Nous Research) with an OpenRouter key and a cheap default model (`hermes setup`, then `hermes config set model.default deepseek/deepseek-v4.1-flash`).
3. **Python env**: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
4. **Your config** (all git-ignored):
   - `cp config.example.json config.local.json` (your name, GitHub user, tailnet URL)
   - `cp research_profile.example.json research_profile.json`, plus `classes.example.json` → `classes.json`, `stocks.example.json` → `stocks.json`
   - `.venv/bin/python setup_calendars.py` for Canvas (token typed hidden, stored in `secrets/`)
   - `.venv/bin/python setup_discord.py` for the bot (optional)
5. **Push keys**: generate a VAPID key pair into `secrets/` (see `push.py`).
6. **Services**: `deploy/install.sh`, then `loginctl enable-linger $USER`.
7. **Publish privately**: `tailscale serve --bg 8080`, open the URL on your phone in Safari → Share → Add to Home Screen → Enable alerts.

`secrets/`, `data/`, `logs/`, generated `site/*.json`, saved PDFs and personal configs are excluded by an allowlist `.gitignore`.

## License

[MIT](LICENSE). Visual style inspired by *Cyberpunk 2077*'s HUD; fan project, not affiliated with CD PROJEKT RED.

## Credits

Fonts: Rajdhani, Share Tech Mono and Chakra Petch (Google Fonts). Diagram icons: [Simple Icons](https://simpleicons.org) (CC0) and [Tabler Icons](https://tabler.io/icons) (MIT); brand logos belong to their owners. Agent: [Hermes Agent](https://github.com/NousResearch/hermes-agent) by Nous Research. Local models via [Ollama](https://ollama.com).
