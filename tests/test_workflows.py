import re
from pathlib import Path

import yaml

WF = Path(__file__).parent.parent / ".github" / "workflows"


def _steps(doc):
    for job in doc["jobs"].values():
        yield from job["steps"]


def test_workflows_pin_shas_and_no_expressions_in_run():
    files = sorted(WF.glob("*.yml"))
    assert {f.name for f in files} >= {"run.yml", "report.yml", "research.yml"}
    for f in files:
        doc = yaml.safe_load(f.read_text(encoding="utf-8"))
        for s in _steps(doc):
            if "uses" in s:
                assert re.search(r"@[0-9a-f]{40}$", s["uses"]), (f.name, s["uses"])
            assert "${{" not in s.get("run", ""), (f.name, s.get("name"))
        assert "pull_request_target" not in (doc.get(True) or doc.get("on") or {}), f.name


def test_research_workflow_is_isolated_from_posting():
    doc = yaml.safe_load((WF / "research.yml").read_text(encoding="utf-8"))
    assert doc["concurrency"]["group"] == "engine-research"
    assert doc["permissions"] == {"contents": "write"}
    on = doc.get(True) or doc.get("on")
    assert set(on) == {"schedule", "workflow_dispatch"} and on["workflow_dispatch"]["inputs"]["dry_run"]["default"] == "1"
    text = (WF / "research.yml").read_text(encoding="utf-8")
    assert "engine.main research" in text and "state/*/ledger" not in text
