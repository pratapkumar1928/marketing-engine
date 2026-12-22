import html as htmllib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from engine.config import load_app
from engine.renderer.hyperframes import SAFE_BOX, build_html, render, stage_assets, timeline
from engine.types import Copy

ROOT = Path(__file__).parent.parent
APP = load_app(ROOT, "scrollsmack")
ROAST = {"id": "grandma-3", "persona": "The Grandma", "headline": "You'll ruin your eyes & ears",
         "subtitle": "Staring at that thing since dinner."}
FACT = {"id": "no_internet", "text": "ScrollSmack has no internet permission."}
CLIP = {"id": "skit_couple", "file": "skit_couple.mp4", "dur": 7.93, "desc": "x", "floor": True}
COPY = Copy(hook="it's 1am. reel #400.", texts={"hook": "it's 1am. reel #400.", "problem": "3 hours. gone."},
            caption="c", hashtags=[])
NEWAPP = load_app(ROOT / "tests" / "fixtures", "newapp")  # no blocks/: gets the default line card
SRCS = {"broll": "assets/broll.mp4", "music": "assets/music.wav", "clip": "assets/clip.mp4", "icon": "assets/icon.png"}


def recipe(name):
    p = ROOT / "recipes" / f"{name}.json"
    if not p.exists():
        p = ROOT / "apps" / "scrollsmack" / "recipes" / f"{name}.json"
    return json.loads(p.read_text())


def test_roast_text_verbatim_in_html():
    h = build_html(recipe("roast_card"), COPY, ROAST, APP, SRCS)
    assert htmllib.escape(ROAST["headline"]) in h and htmllib.escape(ROAST["subtitle"]) in h
    assert "{{" not in h and "PERSONA: The Grandma" in h


def test_missing_broll_uses_dark_bg():
    h = build_html(recipe("fact_card"), COPY, FACT, APP, {**SRCS, "broll": None})
    assert "<video" not in h and "bg-dark" in h


def test_broll_video_present_when_available():
    h = build_html(recipe("fact_card"), COPY, FACT, APP, SRCS)
    assert 'src="assets/broll.mp4"' in h and "muted" in h


def test_total_duration_matches_recipe():
    h = build_html(recipe("roast_card"), COPY, ROAST, APP, SRCS)
    assert 'data-duration="7.2"' in h  # 2.2 + 3.4 + 1.6 on the root
    assert [round(d, 2) for _b, _t, d in timeline(recipe("clip_remix"), CLIP)] == [7.93, 1.8]


def test_clip_audio_track_and_floor_fade():
    h = build_html(recipe("clip_remix"), COPY, CLIP, APP, SRCS)
    assert re.search(r'<audio[^>]+src="assets/clip.mp4"', h) and "floor-fade" in h


def test_text_blocks_inside_safe_box():
    for name, content in [("roast_card", ROAST), ("fact_card", FACT), ("problem_app", FACT), ("clip_remix", CLIP),
                          ("riddle_countdown", ROAST)]:
        h = build_html(recipe(name), COPY, content, APP, SRCS)
        boxes = re.findall(r'class="txt[^"]*" style="left:(\d+)px;top:(\d+)px;width:(\d+)px', h)
        assert boxes, name
        for left, top, width in map(lambda b: map(int, b), boxes):
            assert left >= SAFE_BOX["left"] and top >= SAFE_BOX["top"], name
            assert left + width <= SAFE_BOX["left"] + SAFE_BOX["width"], name
            assert top <= SAFE_BOX["top"] + SAFE_BOX["height"], name


def test_every_block_type_renders():
    r = {"id": "all", "content": "fact", "weight": 1, "beats": [
        {"block": b, "dur": 1.5, "bg": "broll", "text": "hook"} for b in
        ["hook_text", "text_beat", "broll", "fact", "app_overlay", "app_clip"]] + [{"block": "end_card", "dur": 2}]}
    content = {**FACT, **ROAST, **CLIP}
    h = build_html(r, COPY, content, APP, SRCS)
    assert h.count('class="clip') >= 7 and "window.__timelines" in h


def test_user_text_is_escaped():
    evil = Copy(hook='<img src=x onerror=alert(1)>', texts={"hook": '<img src=x onerror=alert(1)>'}, caption="", hashtags=[])
    h = build_html(recipe("fact_card"), evil, FACT, APP, SRCS)
    assert "<img src=x" not in h


def test_stage_assets_maps_only_present_files(tmp_path):
    b = tmp_path / "b.mp4"
    b.write_bytes(b"x")
    srcs, files = stage_assets(broll=b, music=None, clip=None, icon=APP["dir"] / "brand/icon.png")
    assert srcs["broll"] == "assets/broll.mp4" and srcs["music"] is None
    assert set(files) == {"broll.mp4", "icon.png"}


def test_subprocess_env_has_no_secrets(monkeypatch):
    from engine.renderer import hyperframes as hf
    monkeypatch.setenv("ENGINE_SECRETS", '{"X":"y"}')
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("SCROLLSMACK_META_PAGE_TOKEN", "t")
    monkeypatch.setenv("NEWAPP_PAGE_AUTH", "z")  # secret with an innocent name: allowlist must still drop it
    monkeypatch.setenv("HYPERFRAMES_BROWSER_PATH", "/usr/bin/google-chrome")
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(hf.subprocess, "run", fake_run)
    hf._run(["npx", "x"], Path("."))
    env = seen["env"]
    assert "ENGINE_SECRETS" not in env and "GEMINI_API_KEY" not in env and "SCROLLSMACK_META_PAGE_TOKEN" not in env
    assert "NEWAPP_PAGE_AUTH" not in env and env["HYPERFRAMES_BROWSER_PATH"] == "/usr/bin/google-chrome"
    assert "PATH" in env or "Path" in env


@pytest.mark.slow
def test_real_render_each_seed(tmp_path):
    from engine.music.synth import make_track
    clipf = APP["dir"] / "footage" / CLIP["file"]
    for name, content in [("roast_card", ROAST), ("fact_card", FACT), ("clip_remix", CLIP)]:
        music = make_track(12, tmp_path / f"{name}.wav", seed=1)
        srcs, files = stage_assets(broll=None, music=music, clip=clipf if name == "clip_remix" else None,
                                   icon=APP["dir"] / "brand/icon.png")
        out = ROOT / "out" / "seed-check" / f"{name}.mp4"
        render(build_html(recipe(name), COPY, content, APP, srcs), files, tmp_path / name, out, "0.8.106")
        probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                "stream=codec_name,pix_fmt,width,height", "-of", "csv=p=0", str(out)],
                               capture_output=True, text=True).stdout.strip()
        assert probe == "h264,1080,1920,yuv420p", (name, probe)


def test_riddle_countdown_shows_3_2_1_then_ai_lines():
    c = Copy(hook="h", texts={"hook": "h", "riddle_question": "which one is lying?", "riddle_reveal_its_you": "you."},
             caption="c", hashtags=[])
    h = build_html(recipe("riddle_countdown"), c, ROAST, APP, SRCS)
    nums = re.findall(r'class="txt display count"[^>]*>(\d)<', h)
    assert nums == ["3", "2", "1"] and "which one is lying?" in h and ">you.<" in h
    assert 'data-start="4.7" data-duration="0.5"' in h  # third number: 2.2 + 2.0 + 2 * 0.5


def test_cutaway_clip_is_silent_and_keeps_music_up():
    h = build_html(recipe("roast_cutaway"), COPY, ROAST, APP, SRCS)
    assert '<video id="v1"' in h and not re.search(r'<audio[^>]+src="assets/clip.mp4"', h)
    assert re.search(r'id="music"[^>]+data-volume="0.8"', h)


def _with_end(ending):
    r = recipe("roast_card")
    r["beats"][-1] = {**r["beats"][-1], "ending": ending}
    return r


def test_end_card_shows_ending_text():
    h = build_html(_with_end({"text": "Search ScrollSmack on Google Play", "dur": 1.6, "icon_hold": False}),
                   COPY, ROAST, APP, SRCS)
    assert "SEARCH SCROLLSMACK ON GOOGLE PLAY" in h and 'class="end-icon"' in h
    assert "FREE ON GOOGLE PLAY" in build_html(recipe("roast_card"), COPY, ROAST, APP, SRCS)


def test_icon_hold_ending_enlarges_icon():
    h = build_html(_with_end({"text": "Free on Google Play", "dur": 2.5, "icon_hold": True}), COPY, ROAST, APP, SRCS)
    assert re.search(r'<img[^>]+class="end-icon end-icon-hold"', h)


def test_every_recipe_valid_with_every_ending():
    from engine.ingredients import endings, with_ending
    from engine.recipes import validate_recipe
    files = list((ROOT / "recipes").glob("*.json")) + list((ROOT / "apps/scrollsmack/recipes").glob("*.json"))
    assert files and endings(APP)
    for f in files:
        for e in endings(APP).values():
            r = with_ending(json.loads(f.read_text()), e)
            r["beats"] = [{k: v for k, v in b.items() if k != "ending"} for b in r["beats"]]
            assert validate_recipe(r) == [], (f.name, e)


@pytest.mark.slow
def test_real_render_each_ending(tmp_path):
    from engine.ingredients import endings, with_ending
    for eid, e in endings(APP).items():
        r = with_ending(recipe("roast_card"), e)
        srcs, files = stage_assets(broll=None, music=None, clip=None, icon=APP["dir"] / "brand/icon.png")
        out = ROOT / "out" / "ending-check" / f"{eid}.mp4"
        render(build_html(r, COPY, ROAST, APP, srcs), files, tmp_path / eid, out, "0.8.106")
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                    str(out)], capture_output=True, text=True).stdout.strip())
        assert abs(dur - sum(float(b["dur"]) for b in r["beats"])) < 0.2, (eid, dur)


def test_default_card_shows_headline_and_subtitle():
    h = build_html(recipe("roast_card"), COPY, {"id": "t-1", "headline": "Save first", "subtitle": "Then spend"}, NEWAPP, SRCS)
    assert "SAVE FIRST" in h.upper() and "Then spend" in h and "{{" not in h and "None" not in h
    assert 'id="lc-card"' in h  # the default partial, not the fact-card fallback


def test_default_card_without_subtitle_or_persona():
    h = build_html(recipe("roast_card"), COPY, {"id": "t-2", "headline": "Only this"}, NEWAPP, SRCS)
    assert "Only this" in h and "None" not in h
    assert re.search(r'id="lc-chip"></span>', h) and re.search(r'id="lc-sub"></span>', h)  # empty = hidden by :empty
    assert "#lc-chip:empty, #lc-sub:empty { display: none; }" in h


def test_default_card_persona_chip():
    h = build_html(recipe("roast_card"), COPY, {"id": "c-1", "persona": "Coach", "headline": "Go"}, NEWAPP, SRCS)
    assert '<span id="lc-chip">Coach</span>' in h


def test_default_card_escapes():
    line = {"id": "t-3", "headline": 'Tom & <b>"Jerry"</b>', "subtitle": "a < b"}
    h = build_html(recipe("roast_card"), COPY, line, NEWAPP, SRCS)
    assert htmllib.escape(line["headline"]) in h and "<b>" not in h and htmllib.escape("a < b") in h


def test_default_card_inside_safe_box():
    h = build_html(recipe("roast_card"), COPY, {"id": "t-1", "headline": "Save first", "subtitle": "x"}, NEWAPP, SRCS)
    left, top, width = map(int, re.search(r'id="lc-card" class="txt" style="left:(\d+)px;top:(\d+)px;width:(\d+)px', h).groups())
    assert left >= SAFE_BOX["left"] and top >= SAFE_BOX["top"] and left + width <= SAFE_BOX["left"] + SAFE_BOX["width"]


@pytest.mark.slow
def test_real_render_default_card(tmp_path):
    srcs, files = stage_assets(broll=None, music=None, clip=None, icon=NEWAPP["dir"] / "brand/icon.png")
    out = ROOT / "out" / "default-card" / "roast_card.mp4"
    line = {"id": "tip-1", "headline": "Save first", "subtitle": "Then spend what is left."}
    render(build_html(recipe("roast_card"), COPY, line, NEWAPP, srcs), files, tmp_path / "r", out, "0.8.106")
    frame = tmp_path / "mid.png"
    subprocess.run(["ffmpeg", "-v", "error", "-ss", "3.6", "-i", str(out), "-frames:v", "1", str(frame)], check=True)
    assert frame.stat().st_size > 20_000  # a blank frame compresses to a few KB


def test_headline_shrinks_for_a_long_word():
    # the real failure: "ACHIEVEMENT:" at 112px overflowed the 870px card, so that line could never render
    from engine.renderer.hyperframes import headline_size
    assert headline_size("Achievement: vegetable") == 92
    assert [headline_size(h) for h in ("Timeout's over", "Substitute yourself", "Feeding time approaches")] == [128, 112, 92]
    assert headline_size("Antidisestablishmentarianism") < 60 and headline_size("") == 128
