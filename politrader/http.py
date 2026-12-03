from __future__ import annotations

import requests

from .config import Settings


def session(settings: Settings) -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": settings.user_agent})
    return s


def get(session: requests.Session, url: str, *, timeout: float = 30, **kwargs):
    resp = session.get(url, timeout=timeout, **kwargs)
    resp.raise_for_status()
    return resp
