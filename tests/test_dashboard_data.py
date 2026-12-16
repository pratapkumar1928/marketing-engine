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
    assert s["platforms"]["youtube"] == {"videos": 2, "avg_views": 30.0, "likes": 2, "comments": None, "shares": 0,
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
