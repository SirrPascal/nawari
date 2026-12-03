import json
import runpy
from pathlib import Path
from unittest.mock import MagicMock
from urllib.error import HTTPError, URLError

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/zabbix_graph_mail_sender.py"
sender = runpy.run_path(str(SCRIPT))


def response(status, body=None):
    mock = MagicMock()
    mock.__enter__.return_value = mock
    mock.status = status
    mock.read.return_value = json.dumps(body or {}).encode()
    return mock


def client(*responses, sleep=lambda _: None):
    opener = MagicMock()
    opener.open.side_effect = responses
    graph = sender["GraphMailer"](
        "dd74aad9-c569-463a-bc17-0ba25a8fa388",
        "a455aaa3-60f1-45e7-8aa9-3f07584250f4",
        "fixture-secret",
        "Zabbix.Alerts@kenya-airways.com",
        opener=opener,
        sleep=sleep,
    )
    return graph, opener


def test_graph_submission_honors_throttling_and_caches_token():
    token = response(200, {"access_token": "fixture-token", "expires_in": 3600})
    throttled = HTTPError("", 429, "", {"Retry-After": "2"}, None)
    waits = []
    graph, opener = client(token, throttled, response(202), response(202), sleep=waits.append)
    graph.authenticate()
    result = graph.submit("recipient@example.test", "Subject", "Body")
    graph.submit("recipient@example.test", "Update", "Body")
    assert result["outcome"] == "submission_accepted"
    assert waits == [2]
    token_req, first, retry, update = [call.args[0] for call in opener.open.call_args_list]
    assert token_req.full_url.startswith("https://login.microsoftonline.com/")
    assert b"https%3A%2F%2Fgraph.microsoft.com%2F.default" in token_req.data
    assert (
        first.full_url
        == "https://graph.microsoft.com/v1.0/users/Zabbix.Alerts%40kenya-airways.com/sendMail"
    )
    assert first.data == retry.data
    msg = json.loads(retry.data)["message"]
    assert msg["toRecipients"] == [{"emailAddress": {"address": "recipient@example.test"}}]
    assert msg["body"] == {"contentType": "Text", "content": "Body"}
    assert first.get_header("Client-request-id") == retry.get_header("Client-request-id")
    assert update.get_header("Client-request-id") != retry.get_header("Client-request-id")


@pytest.mark.parametrize(
    ("error", "outcome"),
    [
        (URLError(TimeoutError("fixture-secret")), "submission_unknown"),
        (HTTPError("", 503, "fixture-secret", {}, None), "submission_unknown"),
        (HTTPError("", 403, "fixture-secret", {}, None), "submission_rejected"),
        (
            HTTPError("", 429, "fixture-secret", {"Retry-After": "120"}, None),
            "submission_throttled",
        ),
    ],
)
def test_graph_submission_failure_is_redacted_and_does_not_repeat(error, outcome):
    graph, opener = client(
        response(200, {"access_token": "fixture-token", "expires_in": 3600}), error
    )
    with pytest.raises(sender["DeliveryError"]) as exc:
        graph.submit("recipient@example.test", "Subject", "Body")
    assert exc.value.outcome == outcome
    assert "fixture-secret" not in str(exc.value)
    assert opener.open.call_count == 2


def test_authentication_only_uses_no_mail_endpoint_and_missing_secret_fails(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("NAWARI_M365_CLIENT_SECRET_FILE", str(tmp_path / "missing"))
    monkeypatch.setenv("NAWARI_M365_TENANT_ID", "dd74aad9-c569-463a-bc17-0ba25a8fa388")
    monkeypatch.setenv("NAWARI_M365_CLIENT_ID", "a455aaa3-60f1-45e7-8aa9-3f07584250f4")
    monkeypatch.setenv("NAWARI_M365_SENDER_MAILBOX", "Zabbix.Alerts@kenya-airways.com")
    assert sender["main"](["--check-auth"]) == 1
    assert json.loads(capsys.readouterr().err)["outcome"] == "configuration_invalid"

    secret = tmp_path / "secret"
    secret.write_text("fixture-secret\n")
    secret.chmod(0o600)
    monkeypatch.setenv("NAWARI_M365_CLIENT_SECRET_FILE", str(secret))
    graph, opener = client(response(200, {"access_token": "fixture-token", "expires_in": 3600}))
    monkeypatch.setitem(sender["main"].__globals__, "GraphMailer", lambda *args: graph)
    assert sender["main"](["--check-auth"]) == 0
    assert json.loads(capsys.readouterr().out)["outcome"] == "authentication_succeeded"
    assert opener.open.call_count == 1


def test_rejected_or_expired_client_secret_never_attempts_delivery():
    auth = HTTPError("", 400, "fixture-secret", {}, None)
    graph, opener = client(auth)
    with pytest.raises(sender["DeliveryError"]) as exc:
        graph.submit("recipient@example.test", "Subject", "Body")
    assert exc.value.outcome == "authentication_rejected"
    assert exc.value.status == 400
    assert "fixture-secret" not in str(exc.value)
    assert opener.open.call_count == 1


def test_sender_mailbox_is_explicit_and_rejects_group_list(monkeypatch, tmp_path, capsys):
    with pytest.raises(ValueError, match="Invalid sender mailbox"):
        sender["GraphMailer"](
            "dd74aad9-c569-463a-bc17-0ba25a8fa388",
            "a455aaa3-60f1-45e7-8aa9-3f07584250f4",
            "fixture-secret",
            "one@example.test,two@example.test",
        )
    secret = tmp_path / "secret"
    secret.write_text("fixture-secret\n")
    secret.chmod(0o600)
    monkeypatch.setenv("NAWARI_M365_CLIENT_SECRET_FILE", str(secret))
    monkeypatch.delenv("NAWARI_M365_SENDER_MAILBOX", raising=False)
    assert sender["main"](["--check-auth"]) == 1
    assert json.loads(capsys.readouterr().err)["outcome"] == "configuration_invalid"


def test_in_process_token_refreshes_before_expiry(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(sender["time"], "monotonic", lambda: now[0])
    graph, opener = client(
        response(200, {"access_token": "first", "expires_in": 20}),
        response(202),
        response(200, {"access_token": "second", "expires_in": 20}),
        response(202),
    )
    graph.submit("recipient@example.test", "Problem", "Body")
    now[0] += 11
    graph.submit("recipient@example.test", "Recovery", "Body")
    assert [opener.open.call_args_list[i].args[0].get_header("Authorization") for i in (1, 3)] == [
        "Bearer first",
        "Bearer second",
    ]


def test_graph_does_not_accept_redirect_or_group_recipient():
    graph, opener = client(
        response(200, {"access_token": "fixture-token", "expires_in": 3600}),
        HTTPError("", 307, "", {"Location": "https://other.example.test"}, None),
    )
    with pytest.raises(sender["DeliveryError"], match="invalid_message"):
        graph.submit("one@example.test,two@example.test", "Subject", "Body")
    assert opener.open.call_count == 0
    with pytest.raises(sender["DeliveryError"], match="submission_rejected"):
        graph.submit("one@example.test", "Subject", "Body")
    assert opener.open.call_count == 2


def test_delivery_outcome_is_recorded_independently_of_graph_and_cli_output(
    tmp_path, monkeypatch, capsys
):
    secret = tmp_path / "secret"
    secret.write_text("fixture-secret\n")
    secret.chmod(0o600)
    monkeypatch.setenv("NAWARI_M365_CLIENT_SECRET_FILE", str(secret))
    monkeypatch.setenv("NAWARI_M365_SENDER_MAILBOX", "Zabbix.Alerts@kenya-airways.com")
    journal = tmp_path / "journal.jsonl"
    monkeypatch.setitem(sender["main"].__globals__, "JOURNAL", str(journal))
    graph, opener = client(
        response(200, {"access_token": "fixture-token", "expires_in": 3600}), response(202)
    )
    monkeypatch.setitem(sender["main"].__globals__, "GraphMailer", lambda *args: graph)
    assert sender["main"](["recipient@example.test", "Subject", "Body"]) == 0
    entries = [json.loads(line) for line in journal.read_text().splitlines()]
    assert [entry["outcome"] for entry in entries] == ["submission_started", "submission_accepted"]
    assert len({entry["correlation_id"] for entry in entries}) == 1
    assert opener.open.call_count == 2
    assert "recipient" not in journal.read_text()
    assert "fixture" not in capsys.readouterr().out
