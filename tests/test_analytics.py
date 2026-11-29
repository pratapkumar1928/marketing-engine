from datetime import date

import pytest

from engine.analytics import AnalyticsError, fetch_stats
from tests.test_publishers_youtube import ACCESS, APP, FakeHTTP, Resp, secrets  # noqa: F401 - fixture

TOKEN = ("POST", "oauth2.googleapis.com/token", Resp({"access_token": ACCESS}))
REPORTS = "https://youtubeanalytics.googleapis.com/v2/reports"
HEADERS = [{"name": n} for n in ["video", "views", "averageViewPercentage", "likes", "shares", "subscribersGained"]]
D0, D1 = date(2026, 11, 25), date(2026, 11, 29)


def report(rows):
    return ("GET", REPORTS, Resp({"columnHeaders": HEADERS, "rows": rows}))


def test_fetch_parses_rows():
    http = FakeHTTP([TOKEN, report([["abc", 120, 45.5, 3, 1, 0]])])
    assert fetch_stats(APP, ["abc", "zzz"], D0, D1, http=http) == {
        "abc": {"views": 120, "avp": 45.5, "likes": 3, "shares": 1, "subs": 0}}


def test_request_shape():
    http = FakeHTTP([TOKEN, report([])])
    fetch_stats(APP, ["abc", "zzz"], D0, D1, http=http)
    method, url, kw = http.calls[1]
    assert method == "GET" and url == REPORTS
    assert ACCESS not in url and kw["headers"]["Authorization"] == f"Bearer {ACCESS}"
    assert kw["params"] == {"ids": "channel==MINE", "dimensions": "video", "filters": "video==abc,zzz",
                            "startDate": "2026-11-25", "endDate": "2026-11-29",
                            "metrics": "views,averageViewPercentage,likes,shares,subscribersGained",
                            "sort": "-views", "maxResults": 50}


def test_chunks_of_50_ids():
    http = FakeHTTP([TOKEN, report([]), report([]), report([])])
    fetch_stats(APP, [f"v{i}" for i in range(120)], D0, D1, http=http)
    assert len(http.calls) == 4  # one token + three report calls


def test_error_hides_token():
    http = FakeHTTP([TOKEN, ("GET", REPORTS, Resp({"error": ACCESS}, status=403))])
    with pytest.raises(AnalyticsError) as e:
        fetch_stats(APP, ["abc"], D0, D1, http=http)
    assert "403" in str(e.value) and ACCESS not in str(e.value) and e.value.__cause__ is None


def test_no_ids_no_calls():
    http = FakeHTTP([])
    assert fetch_stats(APP, [], D0, D1, http=http) == {}
