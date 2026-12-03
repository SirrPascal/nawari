"""Fail closed when host-group deletion evidence is incomplete or stale."""

import csv
import hashlib
import sys
from pathlib import Path

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from audit_hostgroup_references import collect_rows, referenced_group_ids  # noqa: E402
import remove_empty_hostgroups as cleanup  # noqa: E402


def test_reference_audit_requires_complete_served_dashboard_inventory(tmp_path):
    class NoApiCalls:
        def call(self, *_):
            raise AssertionError("API should not be queried with incomplete Grafana inventory")

    with pytest.raises(RuntimeError, match="unavailable"):
        collect_rows(NoApiCalls(), tmp_path / "missing")
    (tmp_path / "dashboard.json").write_text("{}")
    with pytest.raises(RuntimeError, match="incomplete"):
        collect_rows(NoApiCalls(), tmp_path)


def test_group_selectors_and_nested_group_ids_are_found():
    value = {
        "pages": [
            {
                "widgets": [
                    {
                        "fields": [
                            {"name": "groupids.0", "value": "38"},
                            {"name": "unrelated", "value": "99"},
                            {"groupids": ["41"]},
                        ]
                    }
                ]
            }
        ]
    }
    assert list(referenced_group_ids(value)) == ["38", "41"]


def test_deletion_rejects_stale_group_identity(tmp_path, monkeypatch):
    dump = tmp_path / "before-legacy-delete.dump"
    dump.write_bytes(b"backup")
    (tmp_path / "SHA256SUMS-legacy-delete").write_text(
        f"{hashlib.sha256(dump.read_bytes()).hexdigest()}  {dump.name}\n"
    )
    audit = tmp_path / "audit.csv"
    with audit.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["name", "groupid", "host_count"])
        writer.writeheader()
        writer.writerows(
            [
                {"name": "DNS and Network Security Services", "groupid": "41", "host_count": "0"},
                {"name": "Cloud and External Applications", "groupid": "42", "host_count": "0"},
            ]
        )
    monkeypatch.setattr(
        cleanup,
        "collect_rows",
        lambda *_: (
            [
                {"name": "DNS and Network Security Services", "groupid": "99", "host_count": 0},
                {"name": "Cloud and External Applications", "groupid": "42", "host_count": 0},
            ],
            29,
        ),
    )

    with pytest.raises(RuntimeError, match="identity changed"):
        cleanup.main(object(), audit, tmp_path, tmp_path, "dry-run")
