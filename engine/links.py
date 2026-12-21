"""Per-platform tagged Play links for profile bios: Play Console splits installs by UTM source.

Captions can't carry clickable links on Shorts/Reels/TikTok, so attribution is per platform (the profile link).
"""
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

from engine.config import load_app


def install_link(app: dict, platform: str) -> str:
    url = app["store_url"]
    q = parse_qs(urlparse(url).query)
    if not q.get("id"):
        raise ValueError("store_url needs a Play ?id= parameter")
    if "referrer" in q:
        raise ValueError("store_url already has a referrer: keep it plain")
    ref = urlencode({"utm_source": platform, "utm_medium": "profile", "utm_campaign": "marketing-engine"})
    return f"{url}&{urlencode({'referrer': ref})}"


def main(root: Path, name: str) -> int:
    app = load_app(root, name)
    for p, cfg in (app.get("platforms") or {}).items():
        if cfg.get("enabled"):
            print(f"{p}: {install_link(app, p)}")
    return 0
