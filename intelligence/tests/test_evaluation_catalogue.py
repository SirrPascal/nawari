"""Evaluation prompts may cite only checked-in, dated evidence or test fixtures."""

import json
from pathlib import Path

import pytest

from intelligence.evaluation import load_cases


def test_ten_case_catalogue_separates_ready_evidence_from_pending_cases():
    root = Path(__file__).resolve().parents[2]
    cases = load_cases(root / "intelligence/evaluation/cases.json", repo_root=root)
    assert [case["id"] for case in cases] == list("ABCDEFGHIJ")
    assert {case["id"] for case in cases if case["ready_for_offline_prompt"]} == {
        "A",
        "C",
        "F",
        "G",
        "H",
    }
    assert all(
        case["evidence"] is None
        for case in cases
        if not case["ready_for_offline_prompt"]
    )
    assert all(case["required"] and case["forbidden"] for case in cases)


@pytest.mark.parametrize(
    ("case_id", "replacement"),
    [
        ("A", {"evidence": "../private.md"}),
        ("B", {"evidence": "intelligence/tests/test_broker.py"}),
    ],
)
def test_catalogue_rejects_unqualified_evidence(tmp_path, case_id, replacement):
    root = Path(__file__).resolve().parents[2]
    source = json.loads((root / "intelligence/evaluation/cases.json").read_text())
    case = next(case for case in source["cases"] if case["id"] == case_id)
    case.update(replacement)
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(source))

    with pytest.raises(ValueError):
        load_cases(path, repo_root=root)
