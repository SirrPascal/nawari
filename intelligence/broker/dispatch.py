"""Bind model-selected read operations to a server-supplied session principal."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from intelligence.diagnostics.grafana import GrafanaDashboardReader, Principal
from intelligence.diagnostics.loki import LokiSolarWindsReader
from intelligence.knowledge import AuthorizedPrincipal, KnowledgeIndex

MAX_EVIDENCE_BYTES = 32_768
APPROVED_TEAMS = frozenset({"network", "communications", "platform"})
GRAFANA_DASHBOARD_OPERATION = "grafana.dashboard"
LOKI_SOLARWINDS_COUNT_OPERATION = "loki.solarwinds_count"


class EvidenceBroker:
    """Dispatch two allowlisted read operations for one authenticated user.

    The enclosing service must authenticate the session and construct `principal`.
    No HTTP client or model argument may supply its team membership.
    """

    def __init__(
        self,
        *,
        principal: AuthorizedPrincipal,
        knowledge: KnowledgeIndex,
        grafana: GrafanaDashboardReader,
        loki: LokiSolarWindsReader | None = None,
        now: Callable[[], str] = lambda: datetime.now(UTC).isoformat(),
    ) -> None:
        if (
            type(principal) is not AuthorizedPrincipal
            or not principal.principal_id
            or not isinstance(principal.teams, frozenset)
            or not principal.teams
            or not principal.teams <= APPROVED_TEAMS
        ):
            raise PermissionError("trusted authenticated principal required")
        self.principal = principal
        self.knowledge = knowledge
        self.grafana = grafana
        self.loki = loki
        self.now = now
        self._verify_grafana_identity()
        self._verify_loki_identity()

    def _verify_grafana_identity(self) -> None:
        expected = Principal(self.principal.principal_id, self.principal.teams)
        if self.grafana.principal != expected:
            raise PermissionError("Grafana reader identity differs from session")

    def _verify_loki_identity(self) -> None:
        if self.loki is not None and self.loki.principal != self.principal:
            raise PermissionError("Loki reader identity differs from session")

    def execute(
        self, operation: str, arguments: Mapping[str, object]
    ) -> dict[str, Any]:
        """Return bounded evidence, preserving untrusted-source labels."""
        if not isinstance(arguments, Mapping):
            raise TypeError("tool arguments must be an object")
        if operation == "knowledge.search":
            if set(arguments) != {"query"}:
                raise ValueError("knowledge search accepts only query")
            query = arguments["query"]
            if not isinstance(query, str):
                raise ValueError("knowledge query must be text")
            evidence = self.knowledge.search(query, self.principal, limit=5)
        elif operation == GRAFANA_DASHBOARD_OPERATION:
            if set(arguments) != {"uid"}:
                raise ValueError("Grafana lookup accepts only uid")
            uid = arguments["uid"]
            if not isinstance(uid, str):
                raise ValueError("Grafana UID must be text")
            self._verify_grafana_identity()
            evidence = self.grafana.get_dashboard(uid)
        elif operation == LOKI_SOLARWINDS_COUNT_OPERATION:
            if self.loki is None:
                raise PermissionError("Loki diagnostic is not enabled")
            if set(arguments) != {"end"} or not isinstance(arguments["end"], str):
                raise ValueError("Loki aggregate accepts only end time")
            try:
                end = datetime.fromisoformat(arguments["end"])
            except ValueError as exc:
                raise ValueError("Loki end time must be ISO 8601") from exc
            self._verify_loki_identity()
            evidence = self.loki.count_events(end=end)
        else:
            raise PermissionError("diagnostic operation is not approved")

        result: dict[str, Any] = {
            "operation": operation,
            "retrieved_at": self.now(),
            "evidence": evidence,
        }
        if (
            len(json.dumps(result, ensure_ascii=False).encode("utf-8"))
            > MAX_EVIDENCE_BYTES
        ):
            raise ValueError("diagnostic evidence exceeds response limit")
        return result
