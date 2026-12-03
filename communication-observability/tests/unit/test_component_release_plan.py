"""Release planning must be deterministic and fail closed on unknown paths."""

import importlib.util
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[2] / "scripts/deploy/plan_components.py"
spec = importlib.util.spec_from_file_location("plan_components", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_manifest_sources_exist_and_dependencies_resolve():
    manifest = module.load_manifest()
    for component in manifest["components"]:
        for path in component["source_paths"]:
            assert (module.ROOT / path).exists(), path


def test_shared_runtime_source_selects_every_owner_without_activation():
    manifest = module.load_manifest()
    path = "communication-observability/services/voice/runner.py"
    result = module.plan(manifest, [path, path])
    assert [component["id"] for component in result["components"]] == [
        "core-api-workers",
        "voice-homer",
    ]
    assert all(component["changed_paths"] == [path] for component in result["components"])
    assert all(component["approval_required"] for component in result["components"])
    assert "zabbix-integration" in result["dependency_checks"]
    assert result["policy"] == "planning-only; no activation"


def test_shared_compose_requires_all_component_reviews():
    manifest = module.load_manifest()
    result = module.plan(manifest, ["communication-observability/docker/compose.prod.yaml"])
    assert {component["id"] for component in result["components"]} == {
        component["id"] for component in manifest["components"]
    }


def test_assurance_change_selects_shared_core_image_and_application_owner():
    result = module.plan(
        module.load_manifest(),
        ["communication-observability/services/assurance/correlator.py"],
    )
    assert {component["id"] for component in result["components"]} == {
        "application-observability",
        "core-api-workers",
    }


def test_dependency_checks_include_transitive_services():
    result = module.plan(module.load_manifest(), ["network observability/server/core/nginx.conf"])
    assert {
        "core-api-workers",
        "investigation-portal",
        "network-platform",
        "database-migrations",
    }.issubset(result["dependency_checks"])


def test_unknown_or_unsafe_path_fails_closed():
    manifest = module.load_manifest()
    result = module.plan(
        manifest, ["unexpected/service.py", "../escape", ".github/workflows/ci.yml"]
    )
    assert result["unmapped_paths"] == ["../escape", "unexpected/service.py"]
    assert result["review_only_paths"] == [".github/workflows/ci.yml"]


def test_invalid_dependency_rejected(tmp_path):
    manifest = module.load_manifest()
    manifest["components"][0]["depends_on"] = ["does-not-exist"]
    candidate = tmp_path / "manifest.json"
    import json

    candidate.write_text(json.dumps(manifest))
    try:
        module.load_manifest(candidate)
    except ValueError as error:
        assert "unknown dependency" in str(error)
    else:
        raise AssertionError("unknown dependency was accepted")
