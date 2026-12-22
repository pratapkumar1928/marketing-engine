import random
import re
import shutil
import wave

import pytest

from engine.main import load_config, ROOT
from engine.music import get, library, synth


def test_every_track_is_cc0_and_present():
    ts = library.tracks()
    assert len({t["id"] for t in ts}) == len(ts)
    for t in ts:
        assert re.fullmatch(r"[a-z0-9_]+", t["id"]) and (library.DIR / f"{t['id']}.mp3").is_file()
        assert t["licence"] == "CC0-1.0" and t["url"].startswith("https://freemusicarchive.org/") and 0 <= t["drop"] <= 6
    assert {p.stem for p in library.DIR.glob("*.mp3")} == {t["id"] for t in ts}
    assert all(sum(t["style"] == s for t in ts) >= 2 for s in library.styles())
    assert not set(library.styles()) & set(synth.STYLES)  # old synth results must not steer the new styles


def test_least_recently_used_track_wins():
    opts = [{"id": x} for x in "abc"]
    assert library.choose(opts, ["a", "b", "a"], random.Random(0))["id"] == "c"
    assert library.choose(opts, ["c", "b", "a", "c"], random.Random(0))["id"] == "b"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_makes_a_track_of_the_right_length_and_style(tmp_path):
    p = library.make_track(9.0, tmp_path / "app_2026-12-22_0.wav", seed=1, style="rock", cut=2.2)
    tid = p.stem.partition(".")[2]
    assert next(t for t in library.tracks() if t["id"] == tid)["style"] == "rock"
    with wave.open(str(p)) as w:
        assert abs(w.getnframes() / w.getframerate() - 9.0) < 0.05


def test_the_drop_lands_on_the_first_cut(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(library.subprocess, "run", lambda cmd, **k: seen.append(float(cmd[cmd.index("-ss") + 1])))
    monkeypatch.setattr(library, "tracks", lambda: [{"id": "x", "style": "s", "drop": 5.0}])
    library.make_track(9.0, tmp_path / "a.wav", seed=1, style="s", cut=2.2)
    library.make_track(9.0, tmp_path / "a.wav", seed=1, style="s", cut=8.0)  # drop is earlier than the cut: from the top
    assert seen == [2.8, 0.0]


def test_failure_falls_back_to_the_synth(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise FileNotFoundError("ffmpeg")
    monkeypatch.setattr(library.subprocess, "run", boom)
    p = library.make_track(1.0, tmp_path / "a.wav", seed=1, style="rock", cut=2.2)
    assert p.name == "a.wav" and p.stat().st_size > 1000


def test_config_uses_the_library():
    assert get(load_config(ROOT)["music"]) is library.make_track
