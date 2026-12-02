#!/usr/bin/python3
"""Submit one Zabbix media operation to Microsoft Graph, or check OAuth only."""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from uuid import UUID, uuid4
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

TENANT_ID = "dd74aad9-c569-463a-bc17-0ba25a8fa388"
CLIENT_ID = "a455aaa3-60f1-45e7-8aa9-3f07584250f4"
GRAPH = "https://graph.microsoft.com"
TOKEN_TIMEOUT = 5
SUBMISSION_TIMEOUT = 5
MAX_RETRY_DELAY = 5
JOURNAL = "/var/lib/zabbix/alert-journal/graph.jsonl"
MAILBOX = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


class DeliveryError(Exception):
    def __init__(self, outcome, *, status=None, correlation_id=None):
        super().__init__(outcome)
        self.outcome = outcome
        self.status = status
        self.correlation_id = correlation_id


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def retry_delay(headers):
    header = headers.get("Retry-After", "").strip()
    if not header:
        return 1
    if header.isascii() and header.isdecimal() and len(header) <= 6:
        return int(header)
    try:
        retry_at = parsedate_to_datetime(header)
        return max(0, (retry_at - datetime.now(UTC)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


class GraphMailer:
    def __init__(self, tenant_id, client_id, secret, sender_mailbox, *, opener=None,
                 sleep=time.sleep):
        self.tenant_id = str(UUID(tenant_id))
        self.client_id = str(UUID(client_id))
        if not MAILBOX.fullmatch(sender_mailbox):
            raise ValueError("Invalid sender mailbox")
        self.sender_mailbox = sender_mailbox
        self._secret = secret
        self._opener = opener if opener is not None else build_opener(NoRedirect())
        self._sleep = sleep
        self._token = ""
        self._refresh_at = 0.0

    def authenticate(self):
        """Cache a Graph token in process memory until shortly before expiry."""
        if self._token and time.monotonic() < self._refresh_at:
            return
        token_url = f"https://login.microsoftonline.com/{self.tenant_id}/oauth2/v2.0/token"
        body = urlencode(
            {
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self._secret,
                "scope": f"{GRAPH}/.default",
            }
        ).encode()
        request = Request(token_url, body, {"Content-Type": "application/x-www-form-urlencoded"})
        stamp = time.monotonic()
        try:
            with self._opener.open(request, timeout=TOKEN_TIMEOUT) as response:
                data = json.loads(response.read(65536))
                token = data["access_token"]
                lifetime = int(data["expires_in"])
                if not isinstance(token, str) or not token or lifetime <= 0:
                    raise ValueError
        except HTTPError as exc:
            exc.close()
            outcome = (
                "authentication_unavailable"
                if exc.code == 429 or exc.code >= 500
                else "authentication_rejected"
            )
            raise DeliveryError(outcome, status=exc.code) from None
        except (OSError, HTTPException, ValueError, KeyError, TypeError, OverflowError):
            raise DeliveryError("authentication_unavailable") from None

        self._token = token
        self._refresh_at = stamp + lifetime - min(60, lifetime / 2)

    def submit(self, recipient, subject, message, *, correlation_id=None):
        """Send one message. Repeat only after an explicit Graph throttle rejection."""
        if not MAILBOX.fullmatch(recipient) or not subject or not message:
            raise DeliveryError("invalid_message")
        correlation_id = correlation_id or str(uuid4())
        try:
            self.authenticate()
        except DeliveryError as exc:
            exc.correlation_id = correlation_id
            raise
        payload = {
            "message": {
                "subject": subject,
                "body": {"contentType": "Text", "content": message},
                "toRecipients": [{"emailAddress": {"address": recipient}}],
                "internetMessageHeaders": [
                    {"name": "X-Nawari-Correlation-ID", "value": correlation_id}
                ],
            },
            "saveToSentItems": True,
        }
        request = Request(
            f"{GRAPH}/v1.0/users/{quote(self.sender_mailbox, safe='')}/sendMail",
            json.dumps(payload).encode(),
            {
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
                "client-request-id": correlation_id,
                "return-client-request-id": "true",
            },
        )
        for attempt in range(2):
            try:
                with self._opener.open(request, timeout=SUBMISSION_TIMEOUT) as response:
                    if response.status == 202:
                        return {
                            "outcome": "submission_accepted",
                            "status": 202,
                            "correlation_id": correlation_id,
                        }
                    raise DeliveryError(
                        "submission_unknown", status=response.status, correlation_id=correlation_id
                    )
            except HTTPError as exc:
                code = exc.code
                delay = retry_delay(exc.headers) if code == 429 and attempt == 0 else None
                exc.close()
                if delay is not None and delay <= MAX_RETRY_DELAY:
                    self._sleep(delay)
                    continue
                if code == 429:
                    outcome = "submission_throttled"
                elif code >= 500 or code == 408:
                    outcome = "submission_unknown"
                else:
                    outcome = "submission_rejected"
                raise DeliveryError(outcome, status=code, correlation_id=correlation_id) from None
            except (OSError, HTTPException):
                raise DeliveryError("submission_unknown", correlation_id=correlation_id) from None


def load_secret():
    filename = os.environ.get(
        "NAWARI_M365_CLIENT_SECRET_FILE", "/run/secrets/nawari_m365_client_secret"
    )
    with open(
        filename, encoding="utf-8", opener=lambda path, flags: os.open(path, flags | os.O_NONBLOCK)
    ) as stream:
        mode = os.fstat(stream.fileno()).st_mode
        if not stat.S_ISREG(mode) or mode & 0o037:
            raise ValueError
        value = stream.read(4097).strip()
    if not value or len(value) > 4096:
        raise ValueError
    return value


def main(args=None):
    args = sys.argv[1:] if args is None else args
    auth_only = args == ["--check-auth"]
    if not auth_only and len(args) != 3:
        print(json.dumps({"outcome": "invalid_arguments"}), file=sys.stderr)
        return 1

    try:
        mailer = GraphMailer(
            os.environ.get("NAWARI_M365_TENANT_ID", TENANT_ID),
            os.environ.get("NAWARI_M365_CLIENT_ID", CLIENT_ID),
            load_secret(),
            os.environ["NAWARI_M365_SENDER_MAILBOX"],
        )
    except (KeyError, OSError, ValueError):
        print(json.dumps({"outcome": "configuration_invalid"}), file=sys.stderr)
        return 1

    if auth_only:
        try:
            mailer.authenticate()
        except DeliveryError as exc:
            print(json.dumps({"outcome": exc.outcome, "status": exc.status}), file=sys.stderr)
            return 1
        print(json.dumps({"outcome": "authentication_succeeded"}))
        return 0

    correlation_id = str(uuid4())
    try:
        append_journal({"outcome": "submission_started", "correlation_id": correlation_id})
    except OSError:
        print(
            json.dumps({"outcome": "journal_unavailable", "correlation_id": correlation_id}),
            file=sys.stderr,
        )
        return 1

    try:
        result = mailer.submit(*args, correlation_id=correlation_id)
        exit_code = 0
    except DeliveryError as exc:
        result = {"outcome": exc.outcome, "status": exc.status, "correlation_id": correlation_id}
        exit_code = 1
    try:
        append_journal(result)
    except OSError:
        print(
            json.dumps({"outcome": "journal_write_failed", "correlation_id": correlation_id}),
            file=sys.stderr,
        )
    print(json.dumps(result), file=sys.stderr if exit_code else sys.stdout)
    return exit_code


def append_journal(result):
    entry = {"recorded_at": datetime.now(UTC).isoformat(), **result}
    line = (json.dumps(entry, separators=(",", ":")) + "\n").encode()
    fd = os.open(JOURNAL, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    try:
        if os.write(fd, line) != len(line):
            raise OSError("Incomplete delivery journal write")
        os.fsync(fd)
    finally:
        os.close(fd)


if __name__ == "__main__":
    sys.exit(main())
