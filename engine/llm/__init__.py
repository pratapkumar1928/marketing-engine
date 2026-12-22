"""LLM slot. A provider is engine/llm/<name>.py exposing generate(prompt, schema, *, model) -> dict, and for the
video_understanding slot watch(url, prompt, schema, *, model) -> dict, and for the review slot
watch_file(path, prompt, schema, *, model) -> dict."""
import functools
import importlib


def get(cfg: dict):
    mod = importlib.import_module(f"engine.llm.{cfg['provider']}")
    return functools.partial(mod.generate, model=cfg["model"])


def get_watch(cfg: dict):
    mod = importlib.import_module(f"engine.llm.{cfg['provider']}")
    return functools.partial(mod.watch, model=cfg["model"])


def get_watch_file(cfg: dict):
    mod = importlib.import_module(f"engine.llm.{cfg['provider']}")
    return functools.partial(mod.watch_file, model=cfg["model"])
