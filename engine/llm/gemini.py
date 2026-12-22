"""Gemini via REST. The key travels in a header, never the URL; errors never echo it."""
import base64
import json
from pathlib import Path

import requests

from engine.config import secret

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def _upper_types(schema):
    """Gemini's responseSchema wants OpenAPI-style upper-case type names."""
    if isinstance(schema, dict):
        return {k: (v.upper() if k == "type" and isinstance(v, str) else _upper_types(v)) for k, v in schema.items()}
    if isinstance(schema, list):
        return [_upper_types(x) for x in schema]
    return schema


def _send(parts: list[dict], schema: dict, model: str, http, timeout: int) -> dict:
    body = {
        "contents": [{"parts": parts}],
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": _upper_types(schema)},
    }
    try:
        r = http.post(URL.format(model=model), headers={"x-goog-api-key": secret("GEMINI_API_KEY")},
                      json=body, timeout=timeout)
        r.raise_for_status()
        text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:  # noqa: BLE001 - re-raise without message, which may carry the key
        raise RuntimeError(f"gemini call failed: {type(e).__name__}") from None
    return json.loads(text)  # JSONDecodeError is a ValueError: the caller counts it as a failed attempt


def generate(prompt: str, schema: dict, *, model: str, http=requests) -> dict:
    return _send([{"text": prompt}], schema, model, http, 90)


def watch(url: str, prompt: str, schema: dict, *, model: str, http=requests) -> dict:
    """video_understanding slot: Gemini watches a public YouTube URL and answers in JSON."""
    return _send([{"file_data": {"file_uri": url}}, {"text": prompt}], schema, model, http, 300)


def watch_file(path: Path, prompt: str, schema: dict, *, model: str, http=requests) -> dict:
    """review slot: Gemini watches a local mp4, sent inline.
    ponytail: inline requests are capped at ~20 MB and our videos are 1-3 MB; use the Files API if they outgrow it."""
    data = base64.b64encode(Path(path).read_bytes()).decode()
    return _send([{"inline_data": {"mime_type": "video/mp4", "data": data}}, {"text": prompt}], schema, model, http, 90)
