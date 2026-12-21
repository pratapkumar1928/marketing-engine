import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("dashboard_data",
                                              Path(__file__).parent.parent / "tools" / "dashboard_data.py")
dd = importlib.util.module_from_spec(spec)
sys.modules["dashboard_data"] = dd
spec.loader.exec_module(dd)

PUB_YT = {"ts": "2026-12-13T17:00:00+00:00", "event": "published", "platform": "youtube", "post_id": "abc",
          "recipe": "roast_card", "hook": "h1", "caption_text": "You bypassed three warnings.",
          "url": "https://youtube.com/shorts/abc"}


def test_youtube_videos_newest_stage_once():
    stats = [{"post_id": "abc", "at": 3, "views": 10, "avp": 50.0, "likes": 1, "shares": 0, "recipe": "roast_card",
              "hook": "h1"},
             {"post_id": "abc", "at": 7, "views": 40, "avp": 60.0, "likes": 2, "shares": 1, "recipe": "roast_card",
              "hook": "h1"}]
    vids = dd.youtube_videos(stats, [PUB_YT])
    assert vids == [{"platform": "youtube", "format": "roast_card", "hook": "h1", "posted": "2026-12-13",
                     "views": 40, "likes": 2, "comments": None, "shares": 1, "watch": 60.0,
                     "url": "https://youtube.com/shorts/abc"}]


def test_match_format_by_caption():
    ev = [{**PUB_YT, "platform": "tiktok", "event": "publishing"}, PUB_YT]
    assert dd.match_format("You bypassed three warnings.\n\n#screentime #android", ev) == ("roast_card", "h1")
    assert dd.match_format("", ev) == ("unmatched", "")
    assert dd.match_format("Totally different words about cooking pasta tonight", ev) == ("unmatched", "")


def v(platform, fmt, posted, views, likes=0, comments=None, shares=0, watch=None):
    return {"platform": platform, "format": fmt, "hook": "", "posted": posted, "views": views, "likes": likes,
            "comments": comments, "shares": shares, "watch": watch, "url": f"u{views}"}


def test_summarize():
    vids = [v("youtube", "roast_card", "2026-12-13", 40, likes=2, watch=60.0),
            v("youtube", "fact_card", "2026-12-13", 20, watch=40.0),
            v("tiktok", "roast_card", "2026-12-14", 100, comments=3)]
    s = dd.summarize(vids)
    assert s["platforms"]["youtube"] == {"videos": 2, "views": 60, "avg_views": 30.0, "likes": 2, "comments": None, "shares": 0,
                                         "avg_watch": 50.0}
    assert s["platforms"]["tiktok"]["comments"] == 3 and s["platforms"]["tiktok"]["avg_watch"] is None
    assert {"date": "2026-12-13", "platform": "youtube", "views": 60} in s["daily"]
    assert {"format": "roast_card", "platform": "tiktok", "videos": 1, "avg_views": 100.0} in s["formats"]
    assert [x["views"] for x in s["top"]] == [100, 40, 20]


def test_ingredients():
    stats = [{"post_id": "a", "at": 3, "views": 10, "ingredients": {"music": "lofi", "persona": "mom"}},
             {"post_id": "b", "at": 3, "views": 30, "ingredients": {"music": "lofi"}},
             {"post_id": "c", "at": 3, "views": 5}]
    rows = dd.ingredients(stats)
    assert {"kind": "music", "option": "lofi", "videos": 2, "avg_views": 20.0} in rows
    assert {"kind": "persona", "option": "mom", "videos": 1, "avg_views": 10.0} in rows


# ---- Task 2: live sources, login health, stale fallback ----
import json  # noqa: E402
from datetime import datetime, timedelta, timezone  # noqa: E402

NOW = datetime(2026, 12, 16, 20, 0, tzinfo=timezone.utc)
APP = {"slug": "a", "dir": "apps/a", "meta": {"token_secret": "T"}, "tiktok": {"token_key_secret": "K"},
       "platforms": {"instagram": {"enabled": True}, "tiktok": {"enabled": True}, "youtube": {"enabled": True}}}
IG_PUB = [{"ts": "2026-12-15T17:00:00+00:00", "event": "published", "platform": "instagram", "post_id": p,
           "recipe": "clip_remix", "hook": "h", "url": f"https://ig/{p}"} for p in ("r1", "r2")]


class Resp:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self.payload


class Http:
    """IG: request(); TikTok: post(). debug_expires = unix ts, or None to fail debug_token."""
    def __init__(self, reels=None, debug_expires=None, tt_pages=(), ig_raises=False):
        self.reels, self.debug_expires, self.tt_pages, self.ig_raises = reels or {}, debug_expires, list(tt_pages), ig_raises
        self.calls = []

    def request(self, method, url, headers=None, timeout=None, params=None, **kw):
        self.calls.append(url)
        if self.ig_raises:
            raise ConnectionError("SECRET123 in message")
        if url.endswith("/debug_token"):
            if self.debug_expires is None:
                return Resp({}, 400)
            return Resp({"data": {"data_access_expires_at": self.debug_expires}})
        mid = url.split("/")[-2]
        if mid not in self.reels:
            return Resp({}, 400)
        return Resp({"data": [{"name": k, "values": [{"value": v}]} for k, v in self.reels[mid].items()]})

    def post(self, url, params=None, headers=None, json=None, timeout=None):
        self.calls.append(url)
        return Resp(self.tt_pages.pop(0))


def setup(monkeypatch, tmp_path, *, tt_expires=NOW + timedelta(hours=5), prev=None, stats=(), events=IG_PUB):
    monkeypatch.setattr(dd, "secret", lambda n: {"T": "SECRET123", "K": "key"}[n])
    monkeypatch.setattr(dd, "load_app", lambda root, slug: APP)
    monkeypatch.setattr(dd, "load_token", lambda p, k: {"access_token": "SECRET123", "refresh_token": "r",
                                                         "access_expires_at": tt_expires.isoformat()})
    st = tmp_path / "state" / "a"
    st.mkdir(parents=True)
    (st / "ledger.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    (st / "stats.jsonl").write_text("".join(json.dumps(s) + "\n" for s in stats), encoding="utf-8")
    if prev is not None:
        (tmp_path / "cache").mkdir()
        (tmp_path / "cache" / "dashboard_a.json").write_text(json.dumps(prev), encoding="utf-8")


def reel(views):
    return {"views": views, "likes": 1, "comments": 0, "shares": 0, "saved": 0, "ig_reels_avg_watch_time": 3000}


def tt_page(videos):
    return {"data": {"videos": videos, "has_more": False}, "error": {"code": "ok"}}


def tt_vid(views, desc=""):
    return {"id": "1", "create_time": int(NOW.timestamp()) - 3600, "view_count": views, "like_count": 0,
            "comment_count": 1, "share_count": 0, "share_url": "https://tt/1", "video_description": desc}


def test_tiktok_expired_token_never_refreshed_and_stale(monkeypatch, tmp_path):
    old = {"platform": "tiktok", "format": "unmatched", "hook": "", "posted": "2026-12-10", "views": 7, "likes": 0,
           "comments": 0, "shares": 0, "watch": None, "url": "https://tt/old"}
    prev = {"videos": [old], "sources": {"tiktok": {"status": "ok", "as_of": "2026-12-10"}}}
    setup(monkeypatch, tmp_path, tt_expires=NOW + timedelta(minutes=5), prev=prev)
    http = Http(reels={"r1": reel(5), "r2": reel(6)}, debug_expires=int((NOW + timedelta(days=90)).timestamp()))
    out = dd.collect(tmp_path, "a", http=http, now=NOW, installs=None)
    assert not any("tiktok" in u for u in http.calls)
    assert out["sources"]["tiktok"]["status"] == "stale" and out["sources"]["tiktok"]["as_of"] == "2026-12-10"
    assert old in out["videos"] and any("TikTok" in w for w in out["warnings"])


def test_first_run_failing_source_is_failed(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path)
    http = Http(ig_raises=True, tt_pages=[tt_page([tt_vid(9)])])
    out = dd.collect(tmp_path, "a", http=http, now=NOW, installs=None)
    assert out["sources"]["instagram"]["status"] == "failed"
    assert not [x for x in out["videos"] if x["platform"] == "instagram"]
    assert out["sources"]["tiktok"]["status"] == "ok"


def test_deleted_reel_skipped(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path)
    http = Http(reels={"r1": reel(50)}, tt_pages=[tt_page([])])
    out = dd.collect(tmp_path, "a", http=http, now=NOW, installs=None)
    ig = [x for x in out["videos"] if x["platform"] == "instagram"]
    assert len(ig) == 1 and ig[0]["views"] == 50 and ig[0]["watch"] == 3.0 and ig[0]["format"] == "clip_remix"
    assert out["sources"]["instagram"]["status"] == "ok"
    assert out["sources"]["instagram"]["note"] == "1 of 2 Reels unreadable (deleted, or refused for now)"
    assert any("1 of 2 Reels unreadable" in w for w in out["warnings"])


def test_all_reels_failing_is_failed(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path)
    out = dd.collect(tmp_path, "a", http=Http(tt_pages=[tt_page([])]), now=NOW, installs=None)
    assert out["sources"]["instagram"]["status"] == "failed"


def test_expiry_warning_within_14_days(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path)
    soon = Http(reels={"r1": reel(1)}, debug_expires=int((NOW + timedelta(days=10)).timestamp()),
                tt_pages=[tt_page([])])
    out = dd.collect(tmp_path, "a", http=soon, now=NOW, installs=None)
    assert any("Instagram login expires 2026-12-26" in w for w in out["warnings"])
    later = Http(reels={"r1": reel(1)}, debug_expires=int((NOW + timedelta(days=30)).timestamp()),
                 tt_pages=[tt_page([])])
    assert not [w for w in dd.collect(tmp_path, "a", http=later, now=NOW, installs=None)["warnings"]
                if "login expires" in w]
    broken = Http(reels={"r1": reel(1)}, debug_expires=None, tt_pages=[tt_page([])])
    out = dd.collect(tmp_path, "a", http=broken, now=NOW, installs=None)
    assert out["sources"]["instagram"]["expires"] is None and out["sources"]["instagram"]["status"] == "ok"


def test_tiktok_matched_by_caption(monkeypatch, tmp_path):
    ev = IG_PUB + [{"ts": "2026-12-15T17:00:00+00:00", "event": "published", "platform": "tiktok",
                    "recipe": "riddle_countdown", "hook": "hq", "caption_text": "Which one is procrastinating?"}]
    setup(monkeypatch, tmp_path, events=ev)
    http = Http(reels={}, tt_pages=[tt_page([tt_vid(30, "Which one is procrastinating? #screentime"),
                                             tt_vid(4)])])
    tt = [x for x in dd.collect(tmp_path, "a", http=http, now=NOW, installs=None)["videos"]
          if x["platform"] == "tiktok"]
    assert sorted(x["format"] for x in tt) == ["riddle_countdown", "unmatched"]


def test_output_has_no_token(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path)
    for http in (Http(reels={"r1": reel(1)}, tt_pages=[tt_page([tt_vid(3)])]), Http(ig_raises=True, tt_pages=[{}])):
        out = dd.collect(tmp_path, "a", http=http, now=NOW, installs=None)
        assert "SECRET123" not in json.dumps(out)


def test_installs_carry_over(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path, prev={"installs": {"total": 30, "as_of": "2026-12-14"}})
    out = dd.collect(tmp_path, "a", http=Http(tt_pages=[tt_page([])]), now=NOW, installs=None)
    assert out["installs"] == {"total": 30, "as_of": "2026-12-14"}
    out = dd.collect(tmp_path, "a", http=Http(tt_pages=[tt_page([])]), now=NOW, installs=({"total": 31}, "2026-12-16"))
    assert out["installs"] == {"total": 31, "as_of": "2026-12-16"}


def test_youtube_health_stale_after_2_days():
    assert dd.youtube_health([{"ts": "2026-12-16T10:00:00+00:00"}], NOW)["status"] == "ok"
    h = dd.youtube_health([{"ts": "2026-12-12T10:00:00+00:00"}], NOW)
    assert h["status"] == "stale" and "2026-12-12" in h["note"]


def test_render_page_embeds_data_safely():
    page = dd.render_page({"hook": "</script><script>alert(1)</script>", "n": 1})
    assert "__DATA__" not in page and "</script><script>alert" not in page
    assert "<!--<script" not in dd.render_page({"x": "<!--<script>"})
    blob = page.split('<script type="application/json" id="data">')[1].split("</script>")[0]
    assert json.loads(blob)["hook"] == "</script><script>alert(1)</script>"


def test_match_format_short_or_empty_never_misattributed():
    ev = [PUB_YT, {**PUB_YT, "recipe": "emoji_only", "caption_text": "🔥🔥"}]
    assert dd.match_format("You", ev) == ("unmatched", "")
    assert dd.match_format("Lol", ev) == ("unmatched", "")
    assert dd.match_format("You bypassed three warnings.", ev) == ("roast_card", "h1")


def test_never_worked_source_stays_failed(monkeypatch, tmp_path):
    prev = {"videos": [], "sources": {"instagram": {"status": "failed", "as_of": "2026-12-15"}}}
    setup(monkeypatch, tmp_path, prev=prev)
    out = dd.collect(tmp_path, "a", http=Http(ig_raises=True, tt_pages=[tt_page([])]), now=NOW, installs=None)
    assert out["sources"]["instagram"]["status"] == "failed"


def test_stale_keeps_previous_expiry_warning(monkeypatch, tmp_path):
    prev = {"videos": [], "sources": {"instagram": {"status": "ok", "as_of": "2026-12-15", "expires": "2026-12-20"}}}
    setup(monkeypatch, tmp_path, prev=prev)
    out = dd.collect(tmp_path, "a", http=Http(ig_raises=True, tt_pages=[tt_page([])]), now=NOW, installs=None)
    assert out["sources"]["instagram"]["expires"] == "2026-12-20"
    assert any("Instagram login expires 2026-12-20" in w for w in out["warnings"])


def test_past_expiry_says_expired(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path)
    http = Http(reels={"r1": reel(1), "r2": reel(1)}, debug_expires=int((NOW - timedelta(days=2)).timestamp()),
                tt_pages=[tt_page([])])
    w = dd.collect(tmp_path, "a", http=http, now=NOW, installs=None)["warnings"]
    assert any("Instagram login expired 2026-12-14: re-mint now" in x for x in w)
    assert not any("login expires" in x for x in w)


def test_corrupt_previous_file_is_ignored(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path, prev={})
    (tmp_path / "cache" / "dashboard_a.json").write_text('{"half', encoding="utf-8")
    out = dd.collect(tmp_path, "a", http=Http(reels={"r1": reel(1)}, tt_pages=[tt_page([])]), now=NOW, installs=None)
    assert out["installs"] is None


def test_malformed_items_skipped_not_crash(monkeypatch, tmp_path):
    stats = [{"post_id": "zz", "at": 3, "views": 5}]  # no ts, no ledger event
    setup(monkeypatch, tmp_path, stats=stats)
    http = Http(reels={"r1": reel(1)}, tt_pages=[tt_page([{"id": "bad"}, tt_vid(7)])])
    out = dd.collect(tmp_path, "a", http=http, now=NOW, installs=None)
    assert [x["views"] for x in out["videos"] if x["platform"] == "tiktok"] == [7]
    yt = [x for x in out["videos"] if x["platform"] == "youtube"]
    assert yt[0]["posted"] is None and all(d["date"] for d in out["daily"])


def test_write_is_atomic(tmp_path):
    f = tmp_path / "x.json"
    dd.write_atomic(f, "new")
    assert f.read_text(encoding="utf-8") == "new" and list(tmp_path.iterdir()) == [f]


def test_parse_installs_forms():
    assert dd.parse_installs("31") == {"total": 31}
    assert dd.parse_installs("youtube=1,instagram=0,tiktok=0,other=3") == {
        "total": 4, "by_platform": {"youtube": 1, "instagram": 0, "tiktok": 0, "other": 3}}


def test_parse_installs_rejects():
    import pytest
    for bad in ("youtube=-1", "yt=2", "youtube=x", "", "-3", "youtube=1,youtube=2", "facebook=1"):
        with pytest.raises(ValueError):
            dd.parse_installs(bad)


def test_main_bad_installs_writes_nothing(monkeypatch, tmp_path):
    import pytest
    monkeypatch.setattr(dd, "REPO_ROOT", tmp_path)
    with pytest.raises(SystemExit):
        dd.main(["a", "--installs", "yt=2", "--installs-date", "2026-12-21"])
    assert not (tmp_path / "cache" / "dashboard_a.json").exists()


def test_platform_installs_stored(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path)
    inst = dd.parse_installs("youtube=2,other=1")
    out = dd.collect(tmp_path, "a", http=Http(tt_pages=[tt_page([])]), now=NOW, installs=(inst, "2026-12-21"))
    assert out["installs"] == {"total": 3, "by_platform": {"youtube": 2, "other": 1}, "as_of": "2026-12-21"}
    assert all("views" in v for v in out["platforms"].values())
