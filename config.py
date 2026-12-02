"""Personal settings live in config.local.json (never committed). config.example.json shows the shape."""
import json
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
_DEFAULTS = {
    "owner_name": "the owner",
    "owner_about": "",
    "machine": "an old laptop",
    "github_user": "",
    "public_url": "https://localhost",
}


def load():
    cfg = dict(_DEFAULTS)
    f = _ROOT / "config.local.json"
    if f.exists():
        cfg.update(json.loads(f.read_text()))
    return cfg


CFG = load()
