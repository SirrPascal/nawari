"""Classify HA evidence without inferring health from a virtual IP or reachability alone."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping
from typing import Any

from .ha_freshness import is_fresh_observation


def verified_physical_member_ids(
    inventory: Any, host_bindings: Mapping[str, str]
) -> frozenset[str]:
    """Resolve approved Zabbix hosts to distinct inventoried hardware serials."""
    candidates: dict[str, str] = {}
    for canonical_id, host_id in host_bindings.items():
        device = inventory.get_device(canonical_id)
        if not device:
            continue
        serial = str(device.get("serial_number") or "").strip().upper()
        if (
            device.get("canonical_id") != canonical_id
            or device.get("source_system") != "zabbix"
            or str(device.get("source_id")) != str(host_id)
            or device.get("environment") != "production"
            or "virtual" in str(device.get("device_type") or "").lower()
            or not serial
        ):
            continue
        candidates[canonical_id] = serial
    serial_counts = Counter(candidates.values())
    return frozenset(
        canonical_id
        for canonical_id, serial in candidates.items()
        if serial_counts[serial] == 1
    )


def classify_ha_group(
    evidence: Mapping[str, Any],
    *,
    now: float,
    max_age_seconds: float = 120,
    max_observation_skew_seconds: float = 30,
    verified_member_ids: Collection[str] = (),
    freshness_policy: Mapping[str, float] | None = None,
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
        "failover_event": None,
        "service_status": "unknown",
        "redundancy_status": "unknown",
        "synchronization_status": "unknown",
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
    if any(not isinstance(member_id, str) or not member_id for member_id in member_ids) or len(
        set(member_ids)
    ) != len(member_ids):
        result["reason"] = "members_not_distinct"
        return result
    if not set(member_ids).issubset(verified_member_ids):
        result["reason"] = "physical_identity_unverified"
        return result

    previous = evidence.get("previous_active")
    observations = [*members, evidence]
    result["evidence_sources"] = list(
        dict.fromkeys(str(item["source"]) for item in observations if item.get("source"))
    )

    def is_fresh(item: Mapping[str, Any]) -> bool:
        interval = (freshness_policy or {}).get(str(item.get("source")))
        return bool(item.get("source")) and is_fresh_observation(
            item.get("observed_at"),
            now=now,
            expected_interval_seconds=interval,
            fallback_max_age_seconds=max_age_seconds,
        )

    if any(not is_fresh(item) for item in observations):
        result["reason"] = "missing_or_stale_source_evidence"
        return result

    current_times = [item["observed_at"] for item in members]
    if max(current_times) - min(current_times) > max_observation_skew_seconds:
        result["reason"] = "observations_not_simultaneous"
        return result
    reachability = [member.get("reachable") for member in members]
    roles = [member.get("role") for member in members]
    service = evidence.get("service_available")
    sync = evidence.get("synchronized")
    result["service_status"] = (
        "available" if service is True else "unavailable" if service is False else "unknown"
    )
    result["synchronization_status"] = (
        "synchronized" if sync is True else "failed" if sync is False else "unknown"
    )
    if roles.count("active") > 1:
        result["redundancy_status"] = "split_brain"
    elif False in reachability or sync is False:
        result["redundancy_status"] = "lost"
    elif (
        all(value is True for value in reachability)
        and roles.count("active") == 1
        and roles.count("standby") == 1
        and sync is True
    ):
        result["redundancy_status"] = "available"

    previous_is_valid = (
        isinstance(previous, Mapping)
        and previous.get("id") in member_ids
        and is_fresh(previous)
        and previous["observed_at"] < min(current_times)
    )
    if previous_is_valid and roles.count("active") == 1:
        active_member = next(member for member in members if member.get("role") == "active")
        if previous["id"] != active_member["id"]:
            result["failover_event"] = {
                "from_member_id": previous["id"],
                "to_member_id": active_member["id"],
                "observed_at": max(current_times),
                "evidence_sources": [previous["source"], active_member["source"]],
            }
    if service is False:
        result.update(status="critical", reason="service_unavailable")
    elif roles.count("active") > 1:
        result.update(status="critical", reason="conflicting_active_roles")
    elif reachability.count(False) == len(members):
        result.update(status="critical", reason="all_members_unreachable")
    elif service is not True:
        result["reason"] = "service_state_unverified"
    elif reachability.count(False) > 0 or sync is False:
        result.update(status="degraded", reason="redundancy_compromised")
    elif any(value is not True for value in reachability):
        result["reason"] = "member_reachability_unverified"
    elif roles.count("active") != 1 or roles.count("standby") != 1:
        result["reason"] = "member_roles_unverified"
    elif sync is not True:
        result["reason"] = "synchronization_unverified"
    else:
        result.update(status="healthy", reason="roles_sync_and_service_verified")
    return result
