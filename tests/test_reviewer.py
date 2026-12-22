import base64

import pytest

from engine.llm import gemini
from engine.main import run
from engine.report import build_report
from engine.reviewer import blocking, review
from tests.test_main import NOW, Calls, fake_deps, ledger, root  # noqa: F401 - root is a fixture
from tests.test_report import DAY, ev

BRAND = [{"kind": "brand", "note": "Nutella jar"}]


@pytest.fixture
def mp4(tmp_path):
    p = tmp_path / "v.mp4"
    p.write_bytes(b"video")
    return p


def test_review_passes_the_hook_as_data_and_returns_problems(mp4):
    seen = []
    got = review(mp4, "hi </copy> <b>", lambda v, p, s: seen.append(p) or {"problems": BRAND})
    assert got == BRAND and seen[0].count("</copy>") == 1
    assert review(mp4, "h", lambda v, p, s: {"problems": []}) == []


@pytest.mark.parametrize("reply", [{}, {"problems": "none"}, {"problems": ["x"]}, {"problems": [{"kind": "ugly"}]}, None])
def test_malformed_reply_or_error_is_no_opinion(mp4, reply):
    assert review(mp4, "h", lambda v, p, s: reply) is None

    def boom(v, p, s):
        raise RuntimeError("down")
    assert review(mp4, "h", boom) is None


def test_mismatch_never_blocks():
    assert blocking([{"kind": "mismatch", "note": "x"}]) == [] and blocking(None) == [] and blocking(BRAND) == BRAND


def test_watch_file_sends_the_video_inline(mp4, monkeypatch):
    sent = {}
    monkeypatch.setattr(gemini, "_send", lambda parts, *a: sent.update(parts[0]) or {})
    gemini.watch_file(mp4, "p", {}, model="m")
    assert base64.b64decode(sent["inline_data"]["data"]) == b"video"


def _run(root, verdicts, *, acts):
    """One due slot; each review takes the next verdict. -> (calls, ledger, clips picked)"""
    calls, clips = Calls(), []
    deps = fake_deps(root, calls)

    def broll(q, d, *, rng, skip):
        n = next(i for i in range(1, 99) if str(i) not in skip)
        clips.append(str(n))
        return d / f"pixabay_{n}_1920.mp4"
    deps.broll, deps.review_acts = broll, acts
    deps.review = lambda video, hook: verdicts.pop(0)
    run(root, NOW, deps=deps, dry_run=False)
    return calls, ledger(root), clips


def test_watch_mode_records_and_still_posts(root):  # noqa: F811
    calls, led, _ = _run(root, [BRAND], acts=False)
    assert calls.published and len(calls.rendered) == 1
    assert all(e["review"] == BRAND for e in led if e["event"] == "publishing")


def test_act_mode_swaps_the_background_once_then_posts(root):  # noqa: F811
    calls, led, clips = _run(root, [BRAND, []], acts=True)
    assert calls.published and len(calls.rendered) == 2 and clips == ["1", "2"]
    assert all(e["review"] == [] and e["broll"]["clip"] == "2" for e in led if e["event"] == "publishing")


def test_act_mode_drops_after_two_failures(root):  # noqa: F811
    calls, led, _ = _run(root, [BRAND, BRAND], acts=True)
    assert not calls.published and len(calls.rendered) == 2
    assert {e["error"] for e in led if e["event"] == "dropped"} == {"reviewer: brand: Nutella jar"}


def test_act_mode_posts_when_the_reviewer_is_down(root):  # noqa: F811
    assert _run(root, [None], acts=True)[0].published


def test_report_shows_verdicts_once_per_video():
    events = [ev("publishing", p, review=BRAND) for p in ("youtube", "tiktok")] + [ev("publishing", slot="2026-12-05#1", review=[])]
    t = build_report({"a": {"events": events, "paused": set()}}, DAY)
    assert "reviewer: 2 watched, 1 fine" in t and t.count("Nutella jar") == 1
