from pathlib import Path

import pytest
import yaml

from intelligence.mcp.verify import ALLOWED_TOOLS, check_group_scope, check_tools

COMPOSE = Path(__file__).resolve().parents[1] / "deploy/compose.mcp.yaml"


def test_official_mcp_candidate_is_tls_and_read_only_by_policy():
    service = yaml.safe_load(COMPOSE.read_text())["services"]["zabbix-mcp-server"]
    env = service["environment"]
    assert service["profiles"] == ["mcp-candidate"]
    assert service["image"].startswith("zabbix/zabbix-mcp-server@sha256:")
    assert service["platform"] == "linux/amd64"
    assert "ports" not in service
    assert env["ZBX_TLSACCEPT"] == "cert"
    assert env["ZBX_IGNOREURLCERTERRORS"] == "false"
    assert env["ZBX_ALLOWTOOL_REGEXP_0"] == (
        "^(" + "|".join(name.removesuffix("_get") for name in ALLOWED_TOOLS) + ")_get$$"
    )
    assert env["ZBX_DENYTOOL_REGEXP_1"] == ".*"
    assert env["ZBX_ALLOWEDIP"].startswith("${NAWARI_MCP_ALLOWED_IP:?")
    assert "ZABBIX_API_TOKEN" not in env


def test_tool_list_rejects_added_write_or_sensitive_tool():
    check_tools([{"name": name} for name in ALLOWED_TOOLS])
    for extra in ("problem_acknowledge", "history_get", "macro_get"):
        with pytest.raises(ValueError):
            check_tools([{"name": name} for name in ALLOWED_TOOLS] + [{"name": extra}])


def test_team_scope_rejects_foreign_group_and_empty_scope():
    check_group_scope(
        {"results": [{"groupid": "10"}], "count": 1, "truncated": False}, {"10"}
    )
    for returned, allowed in (
        (
            {
                "results": [{"groupid": "10"}, {"groupid": "11"}],
                "count": 2,
                "truncated": False,
            },
            {"10"},
        ),
        ({"results": [], "count": 0, "truncated": False}, {"10"}),
        ({"results": [{"groupid": "10"}], "count": 1, "truncated": True}, {"10"}),
        ({"results": [{"groupid": "10"}], "count": 2, "truncated": False}, {"10"}),
    ):
        with pytest.raises(ValueError):
            check_group_scope(returned, allowed)
