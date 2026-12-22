"""Music slot. A provider is engine/music/<name>.py exposing
make_track(seconds, out, *, seed, style=None, cut=0.0, recent=()) -> Path. style = the planned music style (per-element
learning), cut = time of the video's first cut, recent = track ids already used; a provider ignores what it can't use."""
import importlib


def get(cfg: dict):
    return importlib.import_module(f"engine.music.{cfg['provider']}").make_track
