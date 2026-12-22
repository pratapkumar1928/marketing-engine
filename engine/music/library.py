"""Real CC0 tracks from music/tracks.yaml, started so the beat drops on the video's first cut.

Within a style the least recently used track wins. Any problem falls back to the synth: music never drops a video.
"""
import logging
import random
import subprocess
from pathlib import Path

import yaml

from engine.music import synth

log = logging.getLogger(__name__)
DIR = Path(__file__).resolve().parents[2] / "music"


def tracks() -> list[dict]:
    return yaml.safe_load((DIR / "tracks.yaml").read_text(encoding="utf-8"))


def styles() -> list[str]:
    return sorted({t["style"] for t in tracks()})


def choose(options: list[dict], recent: list[str], rng: random.Random) -> dict:
    last = {t: i for i, t in enumerate(recent)}
    return min(rng.sample(options, len(options)), key=lambda t: last.get(t["id"], -1))


def make_track(seconds: float, out: Path, *, seed: int, style: str | None = None, cut: float = 0.0,
               recent: list[str] = ()) -> Path:
    """cut = when the video's first cut happens; recent = track ids used before, oldest first.
    The file is named <out stem>.<track id>.wav, so the caller can log which track it was."""
    out = Path(out)
    try:
        every = tracks()
        t = choose([x for x in every if x["style"] == style] or every, list(recent), random.Random(seed))
        start = max(0.0, float(t["drop"]) - cut)
        dest = out.with_name(f"{out.stem}.{t['id']}.wav")
        dest.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}",
                        "-i", str(DIR / f"{t['id']}.mp3"),
                        "-af", f"afade=t=in:d=0.03,afade=t=out:st={max(0.0, seconds - 0.6):.3f}:d=0.6", str(dest)],
                       check=True, timeout=60, stdin=subprocess.DEVNULL, capture_output=True)
        return dest
    except Exception as e:  # noqa: BLE001 - a missing file or ffmpeg must not cost the slot
        log.warning("music library failed (%s): using the synth", type(e).__name__)
        return synth.make_track(seconds, out, seed=seed)
