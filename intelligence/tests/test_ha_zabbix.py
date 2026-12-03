import sys
from pathlib import Path

import pytest

PLATFORM = Path(__file__).resolve().parents[2] / "network observability" / "platform"
if str(PLATFORM) not in sys.path:
    sys.path.insert(0, str(PLATFORM))

from nawari.ha_zabbix import ReadOnlyHAItems


class FakeConnector:
    def __init__(self, items):
        self.items = items
        self.calls = []

    def call(self, method, params):
        self.calls.append((method, params))
        return self.items


def test_adapter_queries_only_approved_host_and_keys_with_bounded_output():
    connector = FakeConnector(
        [
            {
                "itemid": "94482",
                "hostid": "10866",
                "name": "Current Active CM Node Code",
                "key_": "avaya.cm.vip.active_node_id",
                "lastvalue": "2",
                "lastclock": "1000",
                "status": "0",
                "state": "0",
                "type": "2",
                "delay": "0",
            },
            {"itemid": "99", "hostid": "999", "key_": "secret", "lastvalue": "leak"},
        ]
    )
    adapter = ReadOnlyHAItems(
        connector,
        allowed_host_ids={"10866"},
        allowed_keys={"avaya.cm.vip.active_node_id"},
        expected_intervals={"avaya.cm.vip.active_node_id": 60},
    )
    rows = adapter.get_items("10866", now=1060)
    assert len(rows) == 1
    assert rows[0]["source_item_id"] == "94482"
    assert rows[0]["source_system"] == "zabbix"
    assert rows[0]["observed_at"] == 1000
    assert rows[0]["freshness"] == "fresh"
    assert rows[0]["collection_method"] == "trapper"
    assert rows[0]["value"] == "2"
    assert connector.calls[0][0] == "item.get"
    assert connector.calls[0][1]["hostids"] == ["10866"]
    assert connector.calls[0][1]["filter"]["key_"] == ["avaya.cm.vip.active_node_id"]
    assert connector.calls[0][1]["limit"] == 100


def test_adapter_rejects_other_hosts_and_suppresses_stale_or_unsupported_values():
    connector = FakeConnector(
        [
            {
                "itemid": "1",
                "hostid": "10866",
                "key_": "role",
                "lastvalue": "active",
                "lastclock": "100",
                "status": "0",
                "state": "0",
                "type": "2",
                "delay": "60",
            }
        ]
    )
    adapter = ReadOnlyHAItems(
        connector, allowed_host_ids={"10866"}, allowed_keys={"role"}
    )
    with pytest.raises(PermissionError):
        adapter.get_items("999", now=1000)
    assert connector.calls == []
    rows = adapter.get_items("10866", now=1000)
    assert rows[0]["freshness"] == "stale"
    assert rows[0]["value"] is None
    connector.items[0]["state"] = "1"
    assert adapter.get_items("10866", now=110)[0]["freshness"] == "unsupported"
