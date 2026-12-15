import json
import logging
from datetime import date

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from engine import installs

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
SA = {"client_email": "reports@x.iam.gserviceaccount.com", "private_key": KEY}
APP = {"slug": "a", "store_url": "https://play.google.com/store/apps/details?id=com.demo.app",
       "play_reports": {"bucket_secret": "B", "sa_secret": "SA"}}


def csv_bytes(rows):
    head = "Date,Package Name,Daily Device Installs,Daily User Installs\n"
    return (head + "".join(f"{d},com.demo.app,{n + 1},{n}\n" for d, n in rows)).encode("utf-16")


class Resp:
    def __init__(self, payload=None, content=b""):
        self.payload, self.content = payload, content

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


class Http:
    def __init__(self, files, fail=None):
        self.files, self.fail, self.urls = files, fail, []

    def post(self, url, data=None, timeout=None):
        if self.fail:
            raise self.fail
        assert data["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer" and data["assertion"].count(".") == 2
        return Resp({"access_token": "tok"})

    def get(self, url, headers=None, params=None, timeout=None):
        self.urls.append(url)
        assert headers["Authorization"] == "Bearer tok"
        for name, body in self.files.items():
            if name in url:
                return Resp(content=body)
        raise RuntimeError("404")


def secrets(monkeypatch):
    vals = {"B": "pubsite_prod_123", "SA": json.dumps(SA)}
    monkeypatch.setattr(installs, "secret", lambda n: vals[n])


def test_sums_two_weeks_across_month_files(monkeypatch):
    secrets(monkeypatch)
    nov = [(f"2026-11-{d:02d}", 1) for d in range(20, 31)]
    dec = [(f"2026-12-{d:02d}", 10) for d in range(1, 8)]
    http = Http({"installs_com.demo.app_202611_overview.csv": csv_bytes(nov),
                 "installs_com.demo.app_202612_overview.csv": csv_bytes(dec)})
    # this week = Dec 1..7 (7 x 10); previous = Nov 24..30 (7 x 1)
    assert installs.weekly_installs(APP, date(2026, 12, 7), http=http) == (70, 7)
    assert all("pubsite_prod_123" in u and "stats%2Finstalls%2F" in u for u in http.urls)


def test_failure_returns_none_and_hides_secrets(monkeypatch, caplog):
    secrets(monkeypatch)
    caplog.set_level(logging.WARNING)
    http = Http({}, fail=RuntimeError(f"boom {KEY[40:80]}"))
    assert installs.weekly_installs(APP, date(2026, 12, 7), http=http) is None
    assert KEY[40:80] not in caplog.text and "RuntimeError" in caplog.text


def test_no_play_reports_block_is_none():
    assert installs.weekly_installs({"slug": "a"}, date(2026, 12, 7)) is None
