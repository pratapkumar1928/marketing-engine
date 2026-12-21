from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import yaml

from engine import links
from engine.links import install_link

ROOT = Path(__file__).parent.parent
STORE = "https://play.google.com/store/apps/details?id=com.demo.app"


def test_install_link_format():
    assert install_link({"store_url": STORE}, "youtube") == (
        STORE + "&referrer=utm_source%3Dyoutube%26utm_medium%3Dprofile%26utm_campaign%3Dmarketing-engine")


def test_link_roundtrip():
    q = parse_qs(urlparse(install_link({"store_url": STORE}, "instagram")).query)
    assert q["id"] == ["com.demo.app"]
    assert parse_qs(q["referrer"][0]) == {"utm_source": ["instagram"], "utm_medium": ["profile"],
                                          "utm_campaign": ["marketing-engine"]}


def test_store_url_without_id_rejected():
    with pytest.raises(ValueError):
        install_link({"store_url": "https://example.com/app"}, "youtube")


def test_links_only_enabled_platforms(tmp_path, capsys):
    d = tmp_path / "apps" / "a"
    d.mkdir(parents=True)
    (d / "app.yaml").write_text(yaml.safe_dump({"name": "A", "store_url": STORE, "platforms": {
        "youtube": {"enabled": True}, "tiktok": {"enabled": False}}}))
    assert links.main(tmp_path, "a") == 0
    out = capsys.readouterr().out
    assert "youtube: " + STORE in out and "tiktok" not in out


def test_store_url_with_referrer_rejected():
    with pytest.raises(ValueError):
        install_link({"store_url": STORE + "&referrer=utm_source%3Dx"}, "youtube")
