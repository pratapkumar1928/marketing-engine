"""Gemini watches each finished video before it posts. Spec: docs/superpowers/specs/2026-12-22-video-reviewer-design.md

Fails open: a broken reviewer or a malformed reply means "no opinion" (None), never a lost post.
"""
import logging
from pathlib import Path

from engine.copywriter import PROMPTS, _fence

log = logging.getLogger(__name__)
NOTED_ONLY = {"mismatch"}  # a matter of taste: reported, never blocks
KINDS = ("brand", "dated", "offputting", "unreadable", "cut_off", "broken", "mismatch")
SCHEMA = {"type": "object", "required": ["problems"], "properties": {"problems": {"type": "array", "items": {
    "type": "object", "required": ["kind", "note"],
    "properties": {"kind": {"type": "string", "enum": list(KINDS)}, "note": {"type": "string"}}}}}}


def review(video: Path, hook: str, watch) -> list[dict] | None:
    """[{kind, note}] ([] = fine), or None when the reviewer couldn't give a usable answer."""
    try:
        prompt = (PROMPTS / "reviewer.md").read_text(encoding="utf-8").format_map({"hook": _fence(hook)})
        problems = watch(video, prompt, SCHEMA)["problems"]
        if not isinstance(problems, list) or not all(isinstance(p, dict) and p.get("kind") in KINDS for p in problems):
            raise ValueError("malformed review")
        return [{"kind": p["kind"], "note": " ".join(str(p.get("note", "")).split())[:120]} for p in problems]
    except Exception as e:  # noqa: BLE001 - see the module docstring
        log.warning("reviewer skipped: %s", type(e).__name__)
        return None


def blocking(problems: list[dict] | None) -> list[dict]:
    return [p for p in problems or [] if p["kind"] not in NOTED_ONLY]


def text(problems: list[dict]) -> str:
    return "; ".join(f"{p['kind']}: {p['note']}" for p in problems)
