import json
import shutil
from pathlib import Path

import yaml

from engine.recipes import load_recipes, validate_recipe

ROOT = Path(__file__).parent.parent


def seed_files():
    return list((ROOT / "recipes").glob("*.json")) + list((ROOT / "apps" / "scrollsmack" / "recipes").glob("*.json"))


def r(beats, content="fact"):
    return {"id": "t", "content": content, "weight": 1, "beats": beats}


END = {"block": "end_card", "dur": 2}


def test_seeds_valid():
    files = seed_files()
    assert {f.stem for f in files} >= {"fact_card", "problem_app", "roast_card", "clip_remix"}
    for f in files:
        assert validate_recipe(json.loads(f.read_text())) == [], f.name


def test_too_short_rejected():
    errs = validate_recipe(r([{"block": "fact", "dur": 3}, END]))
    assert any("length" in e for e in errs)


def test_too_long_rejected():
    errs = validate_recipe(r([{"block": "fact", "dur": 30}, END]))
    assert any("length" in e for e in errs)


def test_no_app_block_rejected():
    errs = validate_recipe(r([{"block": "hook_text", "dur": 6}, END]))
    assert any("app" in e for e in errs)


def test_must_end_with_end_card():
    errs = validate_recipe(r([{"block": "fact", "dur": 4}, {"block": "hook_text", "dur": 4}]))
    assert any("end_card" in e for e in errs)


def test_unknown_block_rejected():
    assert validate_recipe(r([{"block": "dance", "dur": 6}, END])) != []


def test_clip_duration_counts_as_clip_max():
    assert validate_recipe(r([{"block": "app_clip", "dur": "clip"}, END], content="clip")) == []


def _app(tmp_path, name, files):
    d = tmp_path / "apps" / name
    for rel, data in files.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(data if isinstance(data, str) else yaml.safe_dump(data), encoding="utf-8")
    shutil.copytree(ROOT / "recipes", tmp_path / "recipes", dirs_exist_ok=True)
    return {"slug": name, "dir": d}


def test_facts_only_app_gets_only_fact_recipes(tmp_path):
    app = _app(tmp_path, "newapp", {"facts.yaml": [{"id": "f1", "text": "Free."}]})
    assert {x["id"] for x in load_recipes(tmp_path, app)} == {"fact_card", "problem_app"}


def test_app_recipe_overrides_shared_by_id(tmp_path):
    override = r([{"block": "fact", "dur": 9}, END])
    override["id"] = "fact_card"
    override["weight"] = 7
    app = _app(tmp_path, "a", {"facts.yaml": [{"id": "f1", "text": "x"}], "recipes/fact_card.json": json.dumps(override)})
    [fc] = [x for x in load_recipes(tmp_path, app) if x["id"] == "fact_card"]
    assert fc["weight"] == 7


def test_too_many_beats_rejected():
    beats = [{"block": "fact", "dur": 0.5}] * 13 + [END]
    assert validate_recipe(r(beats)) != []


def test_tiny_beat_rejected():
    assert validate_recipe(r([{"block": "fact", "dur": 0.1}, {"block": "fact", "dur": 6}, END])) != []


def test_non_finite_numbers_rejected(tmp_path):
    bad = '{"id":"nan","content":"fact","weight":NaN,"beats":[{"block":"fact","dur":Infinity},{"block":"end_card","dur":2}]}'
    app = _app(tmp_path, "a", {"facts.yaml": [{"id": "f1", "text": "x"}], "recipes/nan.json": bad})
    assert "nan" not in {x["id"] for x in load_recipes(tmp_path, app)}


def test_unreadable_recipe_file_skipped(tmp_path):
    app = _app(tmp_path, "a", {"facts.yaml": [{"id": "f1", "text": "x"}]})
    (app["dir"] / "recipes").mkdir(exist_ok=True)
    (app["dir"] / "recipes" / "bin.json").write_bytes(b"\xff\xfe\x00garbage")
    assert {x["id"] for x in load_recipes(tmp_path, app)} == {"fact_card", "problem_app"}


def test_pool_drops_malformed_items(tmp_path):
    from engine.recipes import pool
    app = _app(tmp_path, "a", {"facts.yaml": [{"id": "ok_1", "text": "x"}, {"id": "a:b", "text": "y"}, "str", {"text": "no id"}]})
    assert [i["id"] for i in pool(app, "fact")] == ["ok_1"]


def test_invalid_recipe_skipped(tmp_path):
    bad = r([{"block": "fact", "dur": 1}])
    bad["id"] = "bad"
    app = _app(tmp_path, "a", {"facts.yaml": [{"id": "f1", "text": "x"}], "recipes/bad.json": json.dumps(bad)})
    assert "bad" not in {x["id"] for x in load_recipes(tmp_path, app)}


def test_no_recipe_uses_roast_kind():
    files = list((ROOT / "recipes").glob("*.json")) + list((ROOT / "apps").glob("*/recipes/*.json"))
    assert files and all(json.loads(f.read_text())["content"] != "roast" for f in files)
    assert validate_recipe(r([{"block": "fact", "dur": 6, "text": "content"}, END], content="roast")) != []


def test_newapp_gets_line_formats(tmp_path):
    from engine.config import load_app
    fix = ROOT / "tests" / "fixtures" / "apps" / "newapp"
    shutil.copytree(fix, tmp_path / "apps" / "newapp")
    shutil.copytree(ROOT / "recipes", tmp_path / "recipes")
    shutil.copy(ROOT / "config.yaml", tmp_path / "config.yaml")
    ids = {x["id"] for x in load_recipes(tmp_path, load_app(tmp_path, "newapp"))}
    assert ids >= {"roast_card", "roast_cutaway", "riddle_countdown", "fact_card"}
    (tmp_path / "apps" / "newapp" / "copy" / "lines.yaml").unlink()
    ids = {x["id"] for x in load_recipes(tmp_path, load_app(tmp_path, "newapp"))}
    assert not ids & {"roast_card", "roast_cutaway", "riddle_countdown"}
