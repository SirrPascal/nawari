"""Bounded Grafana dashboard metadata retrieval for authenticated AI sessions.

Grafana 11.6 supports GET /api/dashboards/uid/:uid. This tool exposes only
approved metadata, never arbitrary datasource queries or dashboard JSON.
"""

from __future__ import annotations

import json
import os
import re
import stat
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

MAX_RESPONSE_BYTES = 1_048_576
MAX_PANELS = 100
UID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
TEAMS = frozenset({"network", "communications", "platform"})


@dataclass(frozen=True)
class Principal:
    """Authenticated identity supplied by the caller, never a model argument."""

    username: str
    teams: frozenset[str]


@dataclass(frozen=True)
class DashboardScope:
    """Dashboard and folder binding approved for named operational teams."""

    folder_uid: str
    teams: frozenset[str]


def _verified_base_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or ".." in parsed.path.split("/")
    ):
        raise ValueError("Grafana URL must be a trusted HTTPS endpoint")
    return value.rstrip("/")


def _grafana_get(url: str, token: str) -> Mapping[str, object]:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
        method="GET",
    )
    with urllib.request.build_opener(_NoRedirect()).open(
        request, timeout=5
    ) as response:
        payload = response.read(MAX_RESPONSE_BYTES + 1)
    if len(payload) > MAX_RESPONSE_BYTES:
        raise ValueError("Grafana response exceeds diagnostic limit")
    result = json.loads(payload)
    if not isinstance(result, dict):
        raise TypeError("Grafana response is not an object")
    return result


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never forward a bearer token to a redirected URL."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GrafanaDashboardReader:
    """Session-bound read-only Grafana lookup with per-call team authorization."""

    def __init__(
        self,
        *,
        api_base: str,
        browser_base: str,
        token_file: Path,
        principal: Principal,
        scopes: Mapping[str, DashboardScope],
        transport: Callable[[str, str], Mapping[str, object]] = _grafana_get,
        now: Callable[[], str] = lambda: datetime.now(UTC).isoformat(),
    ) -> None:
        self.api_base = _verified_base_url(api_base)
        self.browser_base = _verified_base_url(browser_base)
        self.token_file = token_file
        if (
            not principal.username
            or not principal.teams
            or not principal.teams <= TEAMS
        ):
            raise ValueError("authenticated principal with approved teams required")
        if not scopes:
            raise ValueError("at least one approved dashboard scope required")
        for uid, scope in scopes.items():
            if not UID_PATTERN.fullmatch(uid) or not UID_PATTERN.fullmatch(
                scope.folder_uid
            ):
                raise ValueError("invalid dashboard or folder UID")
            if not scope.teams or not scope.teams <= TEAMS:
                raise ValueError("invalid dashboard team scope")
        self.principal = principal
        self.scopes = dict(scopes)
        self.transport = transport
        self.now = now

    def _token(self) -> str:
        try:
            descriptor = os.open(
                self.token_file, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
            )
        except OSError as exc:
            raise PermissionError(
                "Grafana token file must be a regular private file"
            ) from exc
        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_mode & 0o077
                or metadata.st_uid not in {0, os.geteuid()}
                or metadata.st_size > 16_384
            ):
                raise PermissionError(
                    "Grafana token file must be private to the service account"
                )
            with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
                descriptor = -1
                token = handle.read(16_385).strip()
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        if not token or "\n" in token or "\r" in token:
            raise ValueError("Grafana token file is invalid")
        return token

    def get_dashboard(self, uid: str) -> dict[str, object]:
        """Return verified, bounded metadata from one approved dashboard UID."""
        if not UID_PATTERN.fullmatch(uid) or uid not in self.scopes:
            raise PermissionError("dashboard is outside the approved catalogue")
        scope = self.scopes[uid]
        if not self.principal.teams & scope.teams:
            raise PermissionError("dashboard is outside the authenticated team scope")
        data = self.transport(
            f"{self.api_base}/api/dashboards/uid/{uid}", self._token()
        )
        dashboard = data.get("dashboard")
        meta = data.get("meta")
        if not isinstance(dashboard, dict) or not isinstance(meta, dict):
            raise TypeError("Grafana dashboard response is incomplete")
        if dashboard.get("uid") != uid or meta.get("folderUid") != scope.folder_uid:
            raise PermissionError("Grafana dashboard UID or folder binding changed")
        panels = dashboard.get("panels")
        if not isinstance(panels, list) or len(panels) > MAX_PANELS:
            raise ValueError("Grafana panel list is missing or unbounded")
        panel_titles = [
            str(panel.get("title", ""))[:160]
            for panel in panels
            if isinstance(panel, dict)
        ]
        return {
            "source_system": "grafana",
            "uid": uid,
            "title": str(dashboard.get("title", ""))[:160],
            "folder_uid": scope.folder_uid,
            "panel_titles": panel_titles,
            "retrieved_at": self.now(),
            "dashboard_url": f"{self.browser_base}/d/{uid}",
            "content_trust": "untrusted_dashboard_metadata",
        }
