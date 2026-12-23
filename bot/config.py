import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def _env(name, default=""):
    return os.getenv(name, default).strip()


@dataclass
class Config:
    token: str = ""
    channel: str = ""
    admin: str = ""
    gemini_key: str = ""
    model: str = "gemini-3.5-flash-lite"
    healthcheck: str = ""
    interval_min: int = 30
    max_age_h: int = 18
    max_posts: int = 6
    max_per_topic: int = 3
    data_dir: Path = ROOT / "data"
    telegram_api: str = "https://api.telegram.org"
    gemini_api: str = "https://generativelanguage.googleapis.com"
    send_delay: float = 4.0
    sources: list = field(default_factory=list)
    trusted: list = field(default_factory=list)


def load():
    load_dotenv(ROOT / ".env")
    raw = yaml.safe_load((ROOT / "config" / "sources.yaml").read_text(encoding="utf-8"))
    return Config(
        token=_env("TELEGRAM_BOT_TOKEN"), channel=_env("TELEGRAM_CHANNEL_ID"),
        admin=_env("ADMIN_CHAT_ID"), gemini_key=_env("GEMINI_API_KEY"),
        model=_env("GEMINI_MODEL") or "gemini-3.5-flash-lite",
        healthcheck=_env("HEALTHCHECK_URL"),
        interval_min=int(_env("CHECK_INTERVAL_MINUTES") or 30),
        max_age_h=int(_env("MAX_AGE_HOURS") or 18),
        max_posts=int(_env("MAX_POSTS_PER_CYCLE") or 6),
        max_per_topic=int(_env("MAX_PER_TOPIC_6H") or 3),
        data_dir=Path(_env("DATA_DIR") or ROOT / "data"),
        sources=raw["sources"], trusted=raw["trusted_domains"],
    )
