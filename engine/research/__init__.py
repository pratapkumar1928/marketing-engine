"""Research source slot. A source is engine/research/<name>.py exposing
fetch(terms, since, *, exclude, n, http) -> list[{video_id, url, title, views, duration_s}]."""
import importlib


class ResearchError(Exception):
    """A source failed. The message names the step and HTTP status only (never keys or URLs)."""


def get(name: str):
    return importlib.import_module(f"engine.research.{name}")
