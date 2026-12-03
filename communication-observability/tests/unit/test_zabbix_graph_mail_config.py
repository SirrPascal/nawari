"""Graph transport stays an opt-in Zabbix 8 media type."""

from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[2]


def test_graph_media_is_disabled_and_uses_dedicated_script():
    config = yaml.safe_load(
        (
            ROOT / "provisioning/zabbix/media_types/media_type_observability_graph_email.yaml"
        ).read_text()
    )
    export = config["zabbix_export"]
    (media,) = export["media_types"]
    assert export["version"] == "8.0"
    assert media["name"] == "Observability Graph Email"
    assert media["type"] == "SCRIPT"
    assert media["status"] == "DISABLED"
    assert media["script_name"] == "zabbix_graph_mail_sender.py"
    assert [parameter["value"] for parameter in media["parameters"]] == [
        "{ALERT.SENDTO}",
        "{ALERT.SUBJECT}",
        "{ALERT.MESSAGE}",
    ]
    assert media["attempts"] == "1"
    assert {template["operation_mode"] for template in media["message_templates"]} == {
        "PROBLEM",
        "RECOVERY",
        "UPDATE",
    }
    assert (ROOT / "scripts/zabbix_m365_oauth_sender.py").is_file()
