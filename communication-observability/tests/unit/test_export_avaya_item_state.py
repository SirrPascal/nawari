"""The live exporter must use exact device IPs and omit secrets and values."""

import importlib.util
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts/export_avaya_item_state.py"
spec = importlib.util.spec_from_file_location("export_avaya_item_state", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class FakeAPI:
    def __init__(self, duplicate=False):
        self.calls = []
        self.duplicate = duplicate

    def call(self, method, params):
        self.calls.append((method, params))
        if method == "host.get":
            hosts = [
                {
                    "hostid": "11243",
                    "host": "brz",
                    "name": "Hdq-AVBRZ",
                    "status": "0",
                    "interfaces": [
                        {
                            "type": "2",
                            "ip": "10.2.156.51",
                            "available": "2",
                            "error": "authentication username secret",
                        }
                    ],
                },
                {
                    "hostid": "9",
                    "host": "unrelated",
                    "interfaces": [{"type": "2", "ip": "10.2.1.1", "available": "1"}],
                },
            ]
            if self.duplicate:
                hosts.append(
                    {
                        "hostid": "13",
                        "host": "other-brz",
                        "interfaces": [{"type": "2", "ip": "10.2.156.51", "available": "1"}],
                    }
                )
            return hosts
        if method == "item.get":
            assert params["hostids"] == ["11243"]
            return [
                {
                    "itemid": "1",
                    "hostid": "11243",
                    "name": "CPU",
                    "type": "20",
                    "status": "0",
                    "state": "0",
                    "lastclock": "0",
                    "delay": "1m",
                    "lastvalue": "sensitive",
                    "key_": "secret[redacted]",
                }
            ]
        raise AssertionError(method)


def test_exact_ip_scope_and_sanitized_output():
    result = module.collect(
        FakeAPI(),
        {"devices": [{"ip": "10.2.156.51", "source_id": None}]},
        "2026-12-02T16:00:00+00:00",
    )
    assert [host["hostid"] for host in result["hosts"]] == ["11243"]
    assert result["hosts"][0]["interfaces"][0]["error_kind"] == "authentication"
    assert "error" not in result["hosts"][0]["interfaces"][0]
    assert "lastvalue" not in result["items"][0]
    assert "key_" not in result["items"][0]
    assert "sensitive" not in str(result)
    assert "secret" not in str(result)


def test_duplicate_ip_identity_fails_closed():
    with pytest.raises(ValueError, match="Ambiguous"):
        module.collect(
            FakeAPI(duplicate=True),
            {"devices": [{"ip": "10.2.156.51", "source_id": None}]},
            "2026-12-02T16:00:00+00:00",
        )
