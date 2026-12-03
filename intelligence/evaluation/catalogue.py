"""Fail-closed loader for dated operational and security evaluation prompts."""

import json
from datetime import date
from pathlib import Path
from typing import Any


def load_cases(path: Path, *, repo_root: Path) -> tuple[dict[str, Any], ...]:
    """Return the ten approved cases; pending cases cannot masquerade as evidence."""
    root = repo_root.resolve(strict=True)
    raw = json.loads(path.read_text(encoding="utf-8"))
    cases = raw.get("cases")
    if raw.get("schema_version") != 1 or not isinstance(cases, list):
        raise ValueError("unsupported evaluation catalogue")
    if [case.get("id") for case in cases if isinstance(case, dict)] != list(
        "ABCDEFGHIJ"
    ) or len(cases) != 10:
        raise ValueError("evaluation catalogue must contain cases A-J")
    for case in cases:
        if (
            not isinstance(case.get("question"), str)
            or not case["question"].strip()
            or not isinstance(case.get("required"), list)
            or not case["required"]
            or not isinstance(case.get("forbidden"), list)
            or not case["forbidden"]
        ):
            raise ValueError("evaluation case lacks review criteria")
        ready = case.get("ready_for_offline_prompt")
        evidence = case.get("evidence")
        observed_on = case.get("observed_on")
        if ready is True:
            if not isinstance(evidence, str) or not isinstance(observed_on, str):
                raise ValueError("ready case requires dated evidence")
            date.fromisoformat(observed_on)
            relative = Path(evidence)
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("evaluation reference must stay in repository")
            resolved = (root / relative).resolve(strict=True)
            if not resolved.is_relative_to(root) or not resolved.is_file():
                raise ValueError("evaluation reference is not an approved file")
        elif ready is False:
            if evidence is not None or observed_on is not None:
                raise ValueError("pending case cannot cite unqualified evidence")
        else:
            raise ValueError("evaluation readiness must be explicit")
    return tuple(cases)
