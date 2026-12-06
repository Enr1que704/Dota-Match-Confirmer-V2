from __future__ import annotations

import json
import secrets
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS_PATH = ROOT / "settings.json"
CACHE_DIR = ROOT / "cache"
RECORDINGS_DIR = ROOT / "recordings"
TEMPLATE_PATH = CACHE_DIR / "accept_template.png"
TEMPLATE_META_PATH = CACHE_DIR / "accept_template.json"
SORT_LABEL_PATH = CACHE_DIR / "sort_attributes.png"
BAN_BANNER_PATH = CACHE_DIR / "ban_banner.png"

# Typical pick order: pos 4/5 first, pos 1/3 second, pos 2 last.
ROUND_FOR_POSITION = {4: 1, 5: 1, 1: 2, 3: 2, 2: 3}


@dataclass
class Settings:
    position: int = 1
    hero_ids: list[int] = field(default_factory=list)  # preference order, max 3
    telegram_token: str = ""
    telegram_chat_id: str = ""
    dry_run: bool = True  # detect and report, but never press Enter or click
    turbo: bool = False   # everyone picks at once instead of 2-2-1
    gsi_port: int = 4242
    gsi_token: str = field(default_factory=lambda: secrets.token_hex(16))

    @classmethod
    def load(cls, path: Path = SETTINGS_PATH) -> "Settings":
        if not path.exists():
            return cls()
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(**{k: v for k, v in raw.items() if k in cls.__dataclass_fields__})

    def save(self, path: Path = SETTINGS_PATH) -> None:
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
