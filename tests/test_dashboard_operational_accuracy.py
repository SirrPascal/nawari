"""Release dashboard model regressions. These tests use local JSON only."""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "docker/grafana/dashboards"


def load(uid):
    for path in ROOT.rglob("*.json"):
        dashboard = json.loads(path.read_text())
        if dashboard["uid"] == uid:
            return {panel["id"]: panel for panel in dashboard["panels"]}
    raise AssertionError(f"Missing release dashboard {uid}")


def test_homer_synthetic_panel_returns_only_selected_period_and_capture():
    import sqlite3

    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE hep_proto_1_call(create_date INTEGER, sid TEXT, protocol_header TEXT, data_header TEXT)")
    for stamp, sid, capture in [(1, "old", "nawari-avtest-lab"), (12, "live", "nawari-avaya-span-prod"), (13, "probe", "nawari-avtest-lab")]:
        db.execute("INSERT INTO hep_proto_1_call VALUES (?, ?, ?, '{}')", (stamp, sid, json.dumps({"captureId": capture})))
    query = load("nawari-voice-service-assurance")[18]["targets"][0]["rawSql"]
    rows = db.execute(query.replace("$__timeFilter(create_date)", "create_date BETWEEN 10 AND 20"))
    assert [row[1] for row in rows] == ["probe"]


def test_cm_active_node_identifies_the_two_processors_without_percent_units():
    for uid, panel_id in (("nawari-voice-correlation", 7), ("nawari-voice-intelligence", 14)):
        fields = load(uid)[panel_id]["fieldConfig"]["defaults"]
        assert fields["unit"] == "none"
        values = fields["mappings"][0]["options"]
        assert values["1"]["text"] == "Hdq-AVCM1 (10.2.156.26)"
        assert values["2"]["text"] == "Hdq-AVCM2 (10.2.156.27)"


def test_memory_gauge_and_trends_exclude_throughput_and_preserve_missing_values():
    panels = load("nawari-avaya-resources")
    for panel_id in (3, 8, 11):
        assert "Traffic" not in panels[panel_id]["targets"][0]["item"]["filter"]
    for panel_id in (2, 3):
        panel = panels[panel_id]
        fields = panel["fieldConfig"]["defaults"]
        assert panel["type"] == "gauge"
        assert (fields["min"], fields["max"], fields["unit"]) == (0, 100, "percent")
        assert fields["noValue"] == "No recent sample"
        assert panel["timeFrom"] == "5m"
        assert panel["options"]["reduceOptions"]["calcs"] == ["lastNotNull"]
    assert all(panels[panel_id]["type"] == "timeseries" for panel_id in (7, 8, 10, 11))


def test_sbce_throughput_uses_rate_units_and_keeps_source_identity():
    panels = load("nawari-sbce-health")
    for panel_id in (9, 10):
        panel = panels[panel_id]
        assert panel["fieldConfig"]["defaults"]["unit"] == "bps"
        assert panel["fieldConfig"]["defaults"]["displayName"] == "${__field.labels.host} | ${__field.labels.item}"
        assert panel["options"]["tooltip"]["mode"] == "multi"
        assert panel["options"]["legend"]["showLegend"]
        assert [t["item"]["filter"].split("Bits ")[-1] for t in panel["targets"]] == [
            "received/", "sent/"
        ]


def test_network_problem_panel_uses_the_plugin_problems_model():
    panel = load("nawari-net-overview")[10]
    assert panel["type"] == "alexanderzobnin-zabbix-triggers-panel"
    assert panel["options"]["showProblems"] == "problems"
    assert panel["targets"][0]["resultFormat"] == "problems"
    assert panel["targets"][0]["queryType"] == "5"
    assert panel["targets"][0]["datasource"] == panel["datasource"]
    assert panel["targets"][0]["group"]["filter"] == "Network Devices"

    count = load("nawari-net-overview")[5]
    assert count["targets"] == panel["targets"]
    assert count["transformations"][0]["options"]["reducers"] == ["count"]
    assert count["fieldConfig"]["defaults"]["noValue"] == "Unavailable"


def test_sbce_interface_rate_has_no_session_capacity_thresholds():
    panel = load("nawari-voice-intelligence")[8]
    assert panel["type"] == "stat"
    defaults = panel["fieldConfig"]["defaults"]
    assert defaults["unit"] == "bps"
    assert "max" not in defaults
    assert "thresholds" not in defaults


def test_release_keeps_original_dashboards_and_adds_two_sbce_details():
    files = list(ROOT.rglob("*.json"))
    dashboards = [json.loads(path.read_text()) for path in files]
    assert len(files) == len({dashboard["uid"] for dashboard in dashboards}) == 30
    assert len({path.parent for path in files}) == 7

    def panel_ids(container):
        for panel in container.get("panels", []):
            yield panel["id"]
            yield from panel_ids(panel)

    for dashboard in dashboards:
        ids = list(panel_ids(dashboard))
        assert len(ids) == len(set(ids)), dashboard["uid"]


def test_endpoint_gateway_graphs_match_the_zabbix_item_names_and_units():
    panels = load("nawari-endpoint-detail")
    for panel_id, item, unit in (
        (6, "Default Gateway Round-Trip Time", "ms"),
        (7, "Default Gateway Packet Loss", "percent"),
    ):
        panel = panels[panel_id]
        assert panel["targets"][0]["item"]["filter"] == item
        assert panel["fieldConfig"]["defaults"]["unit"] == unit


def test_sbce_operational_overview_keeps_device_health_and_measurements_separate():
    panels = load("nawari-sbce-health")
    for panel_id, host, item in (
        (12, "Hdq-AVSBC-10.2.156.131-SBC", "Appliance CPU utilization"),
        (13, "Hdq-AVSBC-10.2.156.131-SBC", "Appliance memory utilization"),
        (14, "SIPAVSBCE2-10.2.156.132-SBC", "Appliance CPU utilization"),
        (15, "SIPAVSBCE2-10.2.156.132-SBC", "Appliance memory utilization"),
    ):
        panel = panels[panel_id]
        target, = panel["targets"]
        assert target["host"]["filter"] == host
        assert target["item"]["filter"] == item
        assert panel["type"] == "gauge"
        assert panel["timeFrom"] == "5m"
        defaults = panel["fieldConfig"]["defaults"]
        assert (defaults["unit"], defaults["min"], defaults["max"]) == ("percent", 0, 100)
        assert defaults["noValue"] == "No recent sample"
        assert "thresholds" not in defaults

    timeline = panels[16]
    assert timeline["type"] == "state-timeline"
    assert timeline["fieldConfig"]["defaults"]["custom"]["spanNulls"] is False
    assert [t["item"]["filter"] for t in timeline["targets"]] == [
        "SBCE Appliance Reachability", "SBCE Appliance Reachability"
    ]
    assert {t["host"]["filter"] for t in timeline["targets"]} == {
        "Hdq-AVSBC-10.2.156.131-SBC", "SIPAVSBCE2-10.2.156.132-SBC",
    }
    assert panels[17]["type"] == "alexanderzobnin-zabbix-triggers-panel"
    assert panels[17]["options"]["showActions"] is False
    assert panels[17]["targets"][0]["queryType"] == "5"
    assert panels[17]["targets"][0]["options"]["useTimeRange"] is False
    assert panels[17]["targets"][0]["group"]["filter"] == "Voice / Session Border Controllers"
    assert all(panels[i]["type"] == "timeseries" for i in (6, 7, 9, 10))


def test_avaya_fleet_cpu_bars_share_a_percent_scale_and_keep_the_trend():
    panels = load("nawari-avaya-resources")
    bars = panels[13]
    assert bars["type"] == "bargauge"
    assert bars["timeFrom"] == "5m"
    assert bars["options"]["orientation"] == "horizontal"
    defaults = bars["fieldConfig"]["defaults"]
    assert (defaults["min"], defaults["max"], defaults["unit"]) == (0, 100, "percent")
    assert defaults["displayName"] == "${__field.labels.host}"
    assert bars["targets"][0]["item"] == panels[10]["targets"][0]["item"]
    assert panels[10]["type"] == "timeseries"


def test_sbce_observation_times_and_alarm_count_use_their_source_queries():
    panels = load("nawari-sbce-health")
    assert panels[18]["targets"] == panels[17]["targets"]
    assert panels[18]["transformations"][0]["options"]["reducers"] == ["count"]
    assert panels[18]["fieldConfig"]["defaults"]["noValue"] == "Unavailable"
    samples = panels[19]
    assert samples["type"] == "table"
    assert [transform["id"] for transform in samples["transformations"]][:3] == [
        "prepareTimeSeries", "sortBy", "limit",
    ]
    assert all(target["options"]["disableDataAlignment"] for target in samples["targets"])
    assert {"Appliance CPU utilization", "Appliance memory utilization", "System uptime"} <= {
        target["item"]["filter"] for target in samples["targets"]
    }
    assert panels[20]["targets"][0]["host"]["filter"] == "SIPAVSBCE2-10.2.156.132-SBC"

    assert samples["transformations"][2]["options"]["limitField"] == 1
    assert panels[21]["fieldConfig"]["defaults"]["unit"] == "suffix: errors/s"
    assert {target["queryType"] for target in panels[22]["targets"]} == {"2"}


def test_enterprise_resource_comparisons_keep_histories_and_account_for_memory_consistently():
    apps = load("nawari-avaya-apps")
    assert apps[7]["type"] == "timeseries"
    assert apps[7]["fieldConfig"]["defaults"]["unit"] == "percent"
    assert all(t["item"]["filter"].endswith(" Active Memory Utilization") for t in apps[7]["targets"])
    for model in (apps[11], apps[12], load("nawari-avaya-resources")[14]):
        assert model["type"] == "bargauge"
        assert model["timeFrom"] == "5m"
        defaults = model["fieldConfig"]["defaults"]
        assert (defaults["min"], defaults["max"], defaults["unit"]) == (0, 100, "percent")
        assert defaults["displayName"] == "${__field.labels.host}"


def test_current_network_and_endpoint_kpis_preserve_historical_units():
    for uid, pairs in (
        ("nawari-net-avail", ((6, 2, "percent"), (7, 3, "s"))),
        ("nawari-endpoint-detail", ((24, 6, "ms"), (25, 7, "percent"))),
    ):
        models = load(uid)
        for current, history, unit in pairs:
            assert models[current]["type"] == "stat"
            assert models[current]["timeFrom"] == "5m"
            assert models[current]["fieldConfig"]["defaults"]["unit"] == unit
            assert models[current]["fieldConfig"]["defaults"]["noValue"] == "No recent sample"
            assert models[history]["type"] == "timeseries"
            assert models[current]["targets"][0]["item"] == models[history]["targets"][0]["item"]


def test_enterprise_diagnostics_keep_metric_types_and_consistent_alarm_scope():
    interface = load("nawari-interface-health")
    assert interface[8]["type"] == "timeseries"
    assert interface[10]["type"] == "table"
    assert interface[11]["type"] == "barchart"
    assert interface[11]["fieldConfig"]["defaults"]["unit"] == "suffix: errors/s"
    assurance = load("nawari-voice-service-assurance")
    assert assurance[3]["type"] == "gauge"
    assert assurance[11]["type"] == "timeseries"
    assert assurance[19]["type"] == "histogram"
    assert assurance[19]["targets"][0]["item"] == assurance[11]["targets"][0]["item"]
    incidents = load("nawari-net-incident")
    assert incidents[5]["targets"] == incidents[2]["targets"]
    coverage = load("nawari-net-coverage")
    assert coverage[2]["type"] == "stat"
    assert "max" not in coverage[2]["fieldConfig"]["defaults"]
    assert coverage[4]["fieldConfig"]["defaults"]["noValue"] == "Not configured"

    syslog = load("nawari-sw-cisco-logs")
    assert syslog[5]["type"] == "logs"
    assert syslog[8]["type"] == "barchart"
    assert syslog[8]["options"]["xField"] == "Severity"
    assert 'cisco_severity=~".+"' in syslog[8]["targets"][0]["expr"]


def test_device_labels_show_inventory_name_and_full_management_ip():
    sbce = load("nawari-sbce-health")
    for panel_id, title in {
        11: "Hdq-AVSBC (10.2.156.131) · ICMP",
        4: "Hdq-AVSBC (10.2.156.131) · HTTPS",
        12: "Hdq-AVSBC (10.2.156.131) · CPU",
        13: "Hdq-AVSBC (10.2.156.131) · RAM",
        3: "SIPAVSBCE2 (10.2.156.132) · ICMP",
        20: "SIPAVSBCE2 (10.2.156.132) · HTTPS",
        14: "SIPAVSBCE2 (10.2.156.132) · CPU",
        15: "SIPAVSBCE2 (10.2.156.132) · RAM",
    }.items():
        assert sbce[panel_id]["title"] == title

    apps = load("nawari-avaya-apps")
    assert apps[2]["title"] == "Hdq-AVSMGR (10.2.156.21) · ICMP"
    assert apps[5]["title"] == "Hdq-AVBRZ (10.2.156.51) · ICMP"
    assert load("nawari-cm-ha-ops")[2]["fieldConfig"]["defaults"]["mappings"][0][
        "options"
    ]["3"]["text"] == "DR-AVCM1 (10.2.156.28)"


def test_avaya_comparison_and_observation_table_label_the_same_device():
    import re

    app = load("nawari-avaya-apps")
    aliases = [
        rule["properties"][0]["value"]
        for rule in app[11]["fieldConfig"]["overrides"]
        if rule["matcher"]["id"] == "byRegexp"
        and re.search(rule["matcher"]["options"][1:-2], "Hdq-AVSMGR", re.IGNORECASE)
    ]
    assert aliases == ["Hdq-AVSMGR (10.2.156.21)"]
    table_device = next(
        rule for rule in app[13]["fieldConfig"]["overrides"]
        if rule["matcher"] == {"id": "byName", "options": "Device"}
    )
    assert table_device["properties"][0]["value"][0]["options"]["Hdq-AVSMGR"] == {
        "text": "Hdq-AVSMGR (10.2.156.21)"
    }
    assert app[11]["targets"][0]["host"]["filter"] == "/Hdq-AVSMGR/"


def test_voice_assurance_keeps_synthetic_and_sbce_titles_separate():
    panels = load("nawari-voice-service-assurance")
    assert panels[14]["title"] == "SIPAVSBCE2 (10.2.156.132) · A1 traffic"
    assert panels[15]["title"] == "SIPAVSBCE2 (10.2.156.132) · CPU utilization"
    assert panels[16]["title"] == "Telemetry Provenance Mode"
    assert panels[17]["title"] == "Synthetic AVTEST Call Execution Stream & Forensic Evidence"
