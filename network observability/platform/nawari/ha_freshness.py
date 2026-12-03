"""Shared freshness rule for HA observations and Zabbix item metadata."""

from __future__ import annotations


def is_fresh_observation(
    observed_at: object,
    *,
    now: float,
    expected_interval_seconds: object = None,
    fallback_max_age_seconds: float = 120,
) -> bool:
    if expected_interval_seconds is not None and (
        not isinstance(expected_interval_seconds, (int, float))
        or not 0 < expected_interval_seconds <= 3600
    ):
        return False
    if not isinstance(observed_at, (int, float)):
        return False
    allowed_age = max(
        fallback_max_age_seconds,
        2.5 * expected_interval_seconds if expected_interval_seconds else 0,
    )
    return 0 <= now - observed_at <= allowed_age
