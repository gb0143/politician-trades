from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _path(env: str, default: Path) -> Path:
    raw = os.environ.get(env)
    return Path(raw) if raw else default


class Settings:
    def __init__(self) -> None:
        self.db_path: Path = _path("POLITRADER_DB", PROJECT_ROOT / "data" / "politrader.db")
        self.raw_dir: Path = _path("POLITRADER_RAW_DIR", PROJECT_ROOT / "raw")
        self.user_agent = os.environ.get(
            "POLITRADER_USER_AGENT",
            "politrader/0.1 (+official-disclosure-tracking; contact: dev@example.invalid)",
        )
        self.http_timeout = float(os.environ.get("POLITRADER_HTTP_TIMEOUT", "30"))
        self.base_path = os.environ.get("POLITRADER_BASE_PATH", "/")
        if not self.base_path.endswith("/"):
            self.base_path += "/"
        self.house_base = "https://disclosures-clerk.house.gov/public_disc"
        self.senate_base = "https://efdsearch.senate.gov"
        self.oge_base = "https://extapps2.oge.gov/201/Presiden.nsf"


def load() -> Settings:
    return Settings()
