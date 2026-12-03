#!/usr/bin/env python3
"""Plan affected Nawari components from a Git diff; never activate a release."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
MANIFEST = ROOT / "communication-observability/deploy/component-manifest.json"


def load_manifest(path: Path = MANIFEST) -> dict[str, Any]:
    manifest = json.loads(path.read_text())
    if manifest.get("schema_version") != 1:
        raise ValueError("unsupported component manifest schema")
    components = manifest.get("components", [])
    ids = [component["id"] for component in components]
    if len(ids) != len(set(ids)) or not ids:
        raise ValueError("component IDs must be unique and nonempty")
    for component in components:
        if not component["source_paths"]:
            raise ValueError(f"component has no source paths: {component['id']}")
        if not set(component["depends_on"]).issubset(ids):
            raise ValueError(f"unknown dependency for {component['id']}")
    return manifest


def plan(manifest: dict[str, Any], changed_paths: list[str]) -> dict[str, Any]:
    """Select every owning component; shared configs require all components."""
    components = {component["id"]: component for component in manifest["components"]}
    selected: dict[str, set[str]] = {}
    review_only: list[str] = []
    unmapped: list[str] = []
    for path in sorted(set(changed_paths)):
        if not path or path.startswith("/") or ".." in Path(path).parts:
            unmapped.append(path)
            continue
        if any(path.startswith(prefix) for prefix in manifest.get("shared_paths", [])):
            for component_id in components:
                selected.setdefault(component_id, set()).add(path)
            continue
        matches = [
            component["id"]
            for component in manifest["components"]
            for prefix in component["source_paths"]
            if path.startswith(prefix)
        ]
        if matches:
            for component_id in matches:
                selected.setdefault(component_id, set()).add(path)
        elif any(path.startswith(prefix) for prefix in manifest.get("review_only_paths", [])):
            review_only.append(path)
        else:
            unmapped.append(path)
    dependency_checks: set[str] = set()
    pending = [
        dependency
        for component_id in selected
        for dependency in components[component_id]["depends_on"]
    ]
    while pending:
        dependency = pending.pop()
        if dependency in selected or dependency in dependency_checks:
            continue
        dependency_checks.add(dependency)
        pending.extend(components[dependency]["depends_on"])

    return {
        "policy": "planning-only; no activation",
        "components": [
            {
                "id": component_id,
                "changed_paths": sorted(paths),
                "depends_on": components[component_id]["depends_on"],
                "approval_required": True,
            }
            for component_id, paths in sorted(selected.items())
        ],
        "dependency_checks": sorted(dependency_checks),
        "review_only_paths": review_only,
        "unmapped_paths": unmapped,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="base Git revision")
    parser.add_argument("--target", required=True, help="target Git revision")
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    args = parser.parse_args()
    result = subprocess.run(
        ["git", "-C", str(ROOT), "diff", "--name-only", "--no-renames", args.base, args.target],
        check=True,
        capture_output=True,
        text=True,
    )
    release_plan = plan(load_manifest(args.manifest), result.stdout.splitlines())
    release_plan["base"] = args.base
    release_plan["target"] = args.target
    print(json.dumps(release_plan, sort_keys=True, indent=2))
    return 2 if release_plan["unmapped_paths"] else 0


if __name__ == "__main__":
    sys.exit(main())
