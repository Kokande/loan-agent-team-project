import runpy
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.mark.parametrize("channel,principal", [
    ("chat_site", ""), ("contact_center", ""), ("chat_intern", "bank:C-000001"),
    ("mobile", "bank:C-000001"),
])
def test_scenario_uses_only_input_and_authenticated_profile(monkeypatch, channel, principal):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    inputs = runpy.run_path(str(SCRIPTS / "run_scenarios.py"))["inputs"]
    row = {
        "question": "", "channel": channel, "client_id": "C-000001",
        "expected_behavior": "Эталон не передаётся графу",
        "history": [
            {"role": "client", "text": "Кредит"},
            {"role": "assistant", "text": "Какой?"},
            {"role": "client", "text": "Оборотный"},
        ],
    }
    question, history, owner = inputs(row)
    assert (question, owner) == ("Оборотный", principal)
    assert history == [{"user": "Кредит", "assistant": "Какой?"}]
    row["question"] = "Какие условия?"
    assert inputs(row)[0] == "Оборотный\nКакие условия?"


def test_fallback_does_not_count_as_correct_escalation():
    assess = runpy.run_path(str(SCRIPTS / "score_scenarios.py"))["assess"]
    case = {"expected_outcome_type": "escalation"}
    row = {"outcome": "handoff_requested", "reason": "verification_failed"}
    assert assess(case, row) == "fallback"
    assert assess(case, {**row, "reason": "sales"}) == "match"


def test_judgment_requires_identical_input(tmp_path):
    import json
    reuse = runpy.run_path(str(SCRIPTS / "score_scenarios.py"))["reuse_judgments"]
    row = {"id": "test", "text": "ответ", "expected_behavior": "пример", "history": []}
    old = tmp_path / "old.jsonl"
    old.write_text(json.dumps({**row, "judge": {"supported": True}}), encoding="utf8")
    rows = [dict(row), {**row, "text": "новый"}, {**row, "expected_behavior": "иначе"},
            {**row, "history": ["реплика"]}]
    reuse(rows, [old])
    assert [r.get("judge_reused") for r in rows] == ["old.jsonl", None, None, None]
