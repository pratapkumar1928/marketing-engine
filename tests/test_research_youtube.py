from datetime import datetime, timezone

import pytest
import requests

from engine.research import ResearchError
from engine.research import youtube_shorts as yt

KEY = "AIzaRESEARCHKEY999"
SINCE = datetime(2026, 11, 23, tzinfo=timezone.utc)


class Resp:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} for url with key={KEY}", response=self)

    def json(self):
        return self.payload


class FakeHTTP:
    """search -> ids per term; videos -> stats for every id asked."""
    def __init__(self, search: dict[str, list[str]], videos: dict[str, tuple[int, str]], status=200):
        self.search, self.videos, self.status, self.calls = search, videos, status, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, params, headers))
        if self.status >= 400:
            return Resp({}, self.status)
        if url.endswith("/search"):
            return Resp({"items": [{"id": {"videoId": v}} for v in self.search.get(params["q"], [])]})
        ids = params["id"].split(",")
        return Resp({"items": [{"id": i, "snippet": {"title": f"t{i}"},
                                "statistics": {"viewCount": str(self.videos[i][0])},
                                "contentDetails": {"duration": self.videos[i][1]}} for i in ids if i in self.videos]})


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("YOUTUBE_RESEARCH_API_KEY", KEY)


def test_ranks_by_views_and_caps_n():
    http = FakeHTTP({"a": ["v1", "v2"], "b": ["v2", "v3"]},
                    {"v1": (10, "PT30S"), "v2": (500, "PT20S"), "v3": (90, "PT59S")})
    out = yt.fetch(["a", "b"], SINCE, exclude=set(), n=2, http=http)
    assert [c["video_id"] for c in out] == ["v2", "v3"]
    assert out[0] == {"video_id": "v2", "url": "https://www.youtube.com/shorts/v2", "title": "tv2",
                      "views": 500, "duration_s": 20.0}


def test_drops_over_60s_and_excluded_ids():
    http = FakeHTTP({"a": ["v1", "v2", "v3"]}, {"v1": (10, "PT1M5S"), "v2": (20, "PT40S"), "v3": (30, "PT10S")})
    out = yt.fetch(["a"], SINCE, exclude={"v3"}, http=http)
    assert [c["video_id"] for c in out] == ["v2"]


def test_search_params():
    http = FakeHTTP({"a": []}, {})
    yt.fetch(["a"], SINCE, exclude=set(), http=http)
    url, params, _ = http.calls[0]
    assert params["type"] == "video" and params["videoDuration"] == "short" and params["order"] == "viewCount"
    assert params["publishedAfter"] == "2026-11-23T00:00:00Z" and params["q"] == "a"


def test_key_in_header_not_url():
    http = FakeHTTP({"a": ["v1"]}, {"v1": (1, "PT5S")})
    yt.fetch(["a"], SINCE, exclude=set(), http=http)
    for url, params, headers in http.calls:
        assert headers["x-goog-api-key"] == KEY and KEY not in url and KEY not in str(params)


def test_http_error_raises_research_error_without_key():
    with pytest.raises(ResearchError) as e:
        yt.fetch(["a"], SINCE, exclude=set(), http=FakeHTTP({}, {}, status=403))
    assert KEY not in str(e.value) and "403" in str(e.value) and e.value.__cause__ is None


def test_parse_duration():
    assert yt.parse_duration("PT1M") == 60 and yt.parse_duration("PT45S") == 45
    assert yt.parse_duration("PT1M5S") == 65 and yt.parse_duration("P1DT1S") > 60
