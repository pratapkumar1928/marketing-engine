"""Weekly Google Play installs for the Sunday report, from Play Console's Cloud Storage export
(gs://<bucket>/stats/installs/installs_<package>_<YYYYMM>_overview.csv, UTF-16, "Daily User Installs").

Read with a service account that has "View app information and download bulk reports" in Play Console.
Any failure -> None (the report says "unavailable"); errors are logged by type only (keys must never leak)."""
import base64
import csv
import io
import json
import logging
import time
from datetime import date, timedelta
from urllib.parse import parse_qs, quote, urlparse

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from engine.config import secret

log = logging.getLogger(__name__)
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/devstorage.read_only"
OBJECT_URL = "https://storage.googleapis.com/storage/v1/b/{bucket}/o/{name}"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _token(sa: dict, http) -> str:
    now = int(time.time())
    head = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = _b64(json.dumps({"iss": sa["client_email"], "scope": SCOPE, "aud": TOKEN_URL,
                              "iat": now, "exp": now + 3600}).encode())
    key = serialization.load_pem_private_key(sa["private_key"].encode(), password=None)
    sig = key.sign(f"{head}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())
    r = http.post(TOKEN_URL, data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                   "assertion": f"{head}.{claims}.{_b64(sig)}"}, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def _month(bucket: str, package: str, ym: str, token: str, http) -> dict[date, int]:
    name = quote(f"stats/installs/installs_{package}_{ym}_overview.csv", safe="")
    r = http.get(OBJECT_URL.format(bucket=bucket, name=name), headers={"Authorization": f"Bearer {token}"},
                 params={"alt": "media"}, timeout=60)
    r.raise_for_status()
    out = {}
    for row in csv.DictReader(io.StringIO(r.content.decode("utf-16"))):
        out[date.fromisoformat(row["Date"])] = int(row.get("Daily User Installs") or 0)
    return out


def weekly_installs(app: dict, day: date, *, http=requests) -> tuple[int, int] | None:
    """(installs day-6..day, installs the 7 days before)."""
    cfg = app.get("play_reports")
    if not cfg:
        return None
    try:
        package = parse_qs(urlparse(app["store_url"]).query)["id"][0]
        token = _token(json.loads(secret(cfg["sa_secret"])), http)
        bucket = secret(cfg["bucket_secret"]).strip().removeprefix("gs://").split("/")[0]  # tolerate a pasted URI
        start = day - timedelta(days=13)
        months = sorted({f"{d:%Y%m}" for d in (start, day)})
        daily: dict[date, int] = {}
        for ym in months:
            try:
                daily.update(_month(bucket, package, ym, token, http))
            except Exception as e:  # noqa: BLE001
                status = getattr(getattr(e, "response", None), "status_code", None)
                if not (status == 404 and ym == months[-1] and len(months) > 1):
                    raise
                # this month's file isn't exported yet (first days of a month): count what exists
        this = sum(n for d, n in daily.items() if day - timedelta(days=6) <= d <= day)
        prev = sum(n for d, n in daily.items() if start <= d < day - timedelta(days=6))
        return this, prev
    except Exception as e:  # noqa: BLE001 - messages may hold keys or tokens: type only
        log.warning("%s: installs unavailable: %s", app.get("slug"), type(e).__name__)
        return None
