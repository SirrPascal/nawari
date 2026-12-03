"""Classify HA evidence without inferring health from a virtual IP or reachability alone."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def classify_ha_group(
    evidence: Mapping[str, Any],
    *,
    now: float,
    max_age_seconds: float = 120,
    max_observation_skew_seconds: float = 30,
) -> dict[str, Any]:
    """Return a conservative HA status from source-identified observations.

    This pure function does not collect telemetry. Callers must supply observed
    member roles, reachability, synchronization, and service state. A virtual IP
    is a service endpoint, never an extra physical member.
    """
    members = evidence.get("members")
    result: dict[str, Any] = {
        "group_id": evidence.get("group_id"),
        "status": "unknown",
        "reason": "insufficient_evidence",
        "evidence_sources": [],
    }
    if members is None or members == []:
        result.update(status="uninstrumented", reason="no_member_evidence")
        return result

    if (
        not isinstance(members, list)
        or len(members) != 2
        or not all(isinstance(member, Mapping) for member in members)
    ):
        result["reason"] = "invalid_member_evidence"
        return result

    member_ids = [member.get("id") for member in members]
    if any(
        not isinstance(member_id, str) or not member_id for member_id in member_ids
    ) or len(set(member_ids)) != len(member_ids):
        result["reason"] = "members_not_distinct"
        return result

    previous = evidence.get("previous_active")
    if previous is not None and (
        not isinstance(previous, Mapping) or previous.get("id") not in member_ids
    ):
        result["reason"] = "invalid_previous_active"
        return result

    observations = [*members, evidence, *([previous] if previous is not None else [])]
    result["evidence_sources"] = list(
        dict.fromkeys(
            str(item["source"]) for item in observations if item.get("source")
        )
    )
    if any(
        not item.get("source")
        or not isinstance(item.get("observed_at"), (int, float))
        or not 0 <= now - item["observed_at"] <= max_age_seconds
        for item in observations
    ):
        result["reason"] = "missing_or_stale_source_evidence"
        return result

    current_times = [item["observed_at"] for item in [*members, evidence]]
    if max(current_times) - min(current_times) > max_observation_skew_seconds:
        result["reason"] = "observations_not_simultaneous"
        return result
    if previous is not None and previous["observed_at"] >= min(current_times):
        result["reason"] = "previous_role_not_prior"
        return result

    reachability = [member.get("reachable") for member in members]
    roles = [member.get("role") for member in members]
    if evidence.get("service_available") is False or roles.count("active") > 1:
        result.update(status="critical", reason="service_failed_or_split_brain")
    elif reachability.count(False) == len(members):
        result.update(status="critical", reason="all_members_unreachable")
    elif evidence.get("service_available") is not True:
        result["reason"] = "service_state_unverified"
    elif reachability.count(False) > 0 or evidence.get("synchronized") is False:
        result.update(status="degraded", reason="redundancy_compromised")
    elif any(value is not True for value in reachability):
        result["reason"] = "member_reachability_unverified"
    elif roles.count("active") != 1 or roles.count("standby") != 1:
        result["reason"] = "member_roles_unverified"
    elif evidence.get("synchronized") is not True:
        result["reason"] = "synchronization_unverified"
    else:
        active_id = next(
            member["id"] for member in members if member["role"] == "active"
        )
        if previous is not None and previous["id"] != active_id:
            result.update(status="failover", reason="active_member_changed")
        else:
            result.update(status="healthy", reason="roles_sync_and_service_verified")
    return result
