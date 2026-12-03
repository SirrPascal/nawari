"""Bounded aggregate diagnostics for the qualified SolarWinds Loki stream."""

from __future__ import annotations

import json
import math
import os
import stat
import urllib.request
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from intelligence.knowledge import AuthorizedPrincipal

QUERY = 'sum(count_over_time({source="solarwinds",environment="production"}[15m]))'
MAX_RESPONSE_BYTES = 16_384
MAX_LOOKBACK = timedelta(hours=24)
ALLOWED_TEAMS = frozenset({"network", "platform"})


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _read_json(url: str, token: str) -> Mapping[str, object]:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
        method="GET",
    )
    with urllib.request.build_opener(_NoRedirect()).open(
        request, timeout=5
    ) as response:
        raw = response.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("Loki aggregate response exceeds limit")
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise TypeError("Loki aggregate response must be an object")
    return parsed


class LokiSolarWindsReader:
    """Return only a fixed 15-minute production log count, never log lines."""

    def __init__(
        self,
        *,
        api_base: str,
        token_file: Path,
        principal: AuthorizedPrincipal,
        transport: Callable[[str, str], Mapping[str, object]] = _read_json,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        url = urlsplit(api_base)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
            or url.path not in {"", "/"}
            or url.query
            or url.fragment
        ):
            raise ValueError("Loki API must be a trusted HTTPS origin")
        if (
            type(principal) is not AuthorizedPrincipal
            or not principal.principal_id
            or not principal.teams
            or not principal.teams
            <= frozenset({"network", "communications", "platform"})
        ):
            raise PermissionError("authenticated team principal required")
        self.api_base = api_base.rstrip("/")
        self.token_file = token_file
        self.principal = principal
        self.transport = transport
        self.now = now

    def _token(self) -> str:
        try:
            descriptor = os.open(
                self.token_file, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
            )
        except OSError as exc:
            raise PermissionError("Loki token must be a private regular file") from exc
        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_mode & 0o077
                or metadata.st_uid not in {0, os.geteuid()}
                or metadata.st_size > 16_384
            ):
                raise PermissionError("Loki token must be a private regular file")
            with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
                descriptor = -1
                token = handle.read(16_385).strip()
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        if not token or "\n" in token or "\r" in token:
            raise ValueError("Loki token file is invalid")
        return token

    def count_events(self, *, end: datetime) -> dict[str, object]:
        if not self.principal.teams & ALLOWED_TEAMS:
            raise PermissionError("SolarWinds aggregate is outside team scope")
        current = self.now()
        if (
            not isinstance(end, datetime)
            or end.tzinfo is None
            or current.tzinfo is None
            or not current - MAX_LOOKBACK <= end <= current
        ):
            raise ValueError("Loki aggregate time must be within the last 24 hours")
        query = urlencode(
            {"query": QUERY, "time": int(end.timestamp() * 1_000_000_000)}
        )
        response = self.transport(
            f"{self.api_base}/loki/api/v1/query?{query}", self._token()
        )
        data = response.get("data")
        if response.get("status") != "success" or not isinstance(data, dict):
            raise ValueError("Loki aggregate query did not succeed")
        results = data.get("result")
        if (
            data.get("resultType") != "vector"
            or not isinstance(results, list)
            or len(results) > 1
        ):
            raise ValueError("Loki aggregate response is not a single vector")
        count = 0
        sample_at = None
        if results:
            row = results[0]
            if not isinstance(row, dict) or row.get("metric") != {}:
                raise ValueError("Loki aggregate response has unexpected labels")
            value = row.get("value")
            if (
                not isinstance(value, list)
                or len(value) != 2
                or not isinstance(value[1], str)
                or not value[1].isdecimal()
            ):
                raise ValueError("Loki aggregate response has invalid count")
            sample_time = float(value[0])
            if (
                not math.isfinite(sample_time)
                or abs(sample_time - end.timestamp()) > 60
            ):
                raise ValueError("Loki aggregate response time is inconsistent")
            count = int(value[1])
            sample_at = datetime.fromtimestamp(sample_time, UTC).isoformat()
        return {
            "source_system": "loki",
            "source_labels": {"source": "solarwinds", "environment": "production"},
            "window_seconds": 900,
            "query_end": end.astimezone(UTC).isoformat(),
            "sample_at": sample_at,
            "count": count,
            "unit": "log_entries",
            "interpretation": "matching_logs_only",
            "retrieved_at": current.astimezone(UTC).isoformat(),
        }
