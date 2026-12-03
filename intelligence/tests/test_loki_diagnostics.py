"""Read-only aggregate Loki evidence from an approved production stream."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from intelligence.diagnostics.loki import LokiSolarWindsReader
from intelligence.knowledge import AuthorizedPrincipal

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def reader(tmp_path: Path, principal: AuthorizedPrincipal, transport):
    token_file = tmp_path / "loki-token"
    token_file.write_text("dummy-test-token\n")
    token_file.chmod(0o600)
    return LokiSolarWindsReader(
        api_base="https://loki.internal.example",
        token_file=token_file,
        principal=principal,
        transport=transport,
        now=lambda: NOW,
    )


def test_network_operator_gets_only_bounded_production_aggregate(tmp_path):
    calls = []

    def transport(url, token):
        calls.append((url, token))
        return {
            "status": "success",
            "data": {
                "resultType": "vector",
                "result": [{"metric": {}, "value": [1796299200, "23"]}],
            },
        }

    result = reader(
        tmp_path, AuthorizedPrincipal("isnoc", frozenset({"network"})), transport
    ).count_events(end=NOW)
    parsed = urlsplit(calls[0][0])
    params = parse_qs(parsed.query)
    assert parsed.path == "/loki/api/v1/query"
    assert params["query"] == [
        'sum(count_over_time({source="solarwinds",environment="production"}[15m]))'
    ]
    assert params["time"] == [str(int(NOW.timestamp() * 1_000_000_000))]
    assert calls[0][1] == "dummy-test-token"
    assert result["count"] == 23
    assert result["source_system"] == "loki"
    assert result["source_labels"] == {
        "source": "solarwinds",
        "environment": "production",
    }
    assert result["interpretation"] == "matching_logs_only"
    assert "line" not in result


def test_communications_scope_is_rejected_before_transport(tmp_path):
    def transport(url, token):
        pytest.fail("cross-team Loki request")

    tool = reader(
        tmp_path,
        AuthorizedPrincipal("iscomms", frozenset({"communications"})),
        transport,
    )
    with pytest.raises(PermissionError):
        tool.count_events(end=NOW)


def test_time_window_and_unexpected_loki_shape_fail_closed(tmp_path):
    tool = reader(
        tmp_path,
        AuthorizedPrincipal("isnoc", frozenset({"network"})),
        lambda url, token: {
            "status": "success",
            "data": {"resultType": "streams", "result": []},
        },
    )
    with pytest.raises(ValueError):
        tool.count_events(end=NOW - timedelta(days=2))
    with pytest.raises(ValueError):
        tool.count_events(end=NOW + timedelta(minutes=1))
    with pytest.raises(ValueError):
        tool.count_events(end=NOW)


def test_token_file_must_remain_private(tmp_path):
    tool = reader(
        tmp_path,
        AuthorizedPrincipal("isnoc", frozenset({"network"})),
        lambda url, token: pytest.fail("token rejected before HTTP"),
    )
    tool.token_file.chmod(0o644)
    with pytest.raises(PermissionError):
        tool.count_events(end=NOW)
    tool.token_file.chmod(0o600)
    link = tmp_path / "token-link"
    link.symlink_to(tool.token_file)
    tool.token_file = link
    with pytest.raises(PermissionError):
        tool.count_events(end=NOW)
