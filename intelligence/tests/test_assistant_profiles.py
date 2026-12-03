"""Public profile configuration used when building a supervised model pilot."""

import pytest

from intelligence.assistant import available_starters, render_system_prompt
from intelligence.broker import GRAFANA_DASHBOARD_OPERATION


def test_profiles_require_evidence_and_do_not_claim_authorization():
    for profile in ("default", "network", "communications", "platform"):
        prompt = render_system_prompt(profile)
        assert "source" in prompt.lower()
        assert "observation time" in prompt.lower()
        assert "unknown" in prompt.lower()
        assert "not an authorization boundary" in prompt.lower()
        assert "Current assessment" in prompt
        assert "Verified evidence" in prompt

    assert "routing" in render_system_prompt("network").lower()
    assert "avaya" in render_system_prompt("communications").lower()
    assert "postgresql" in render_system_prompt("platform").lower()


def test_starters_are_hidden_until_their_real_diagnostic_capability_is_enabled():
    assert available_starters("network", frozenset()) == ()
    assert available_starters("communications", frozenset()) == ()

    network = available_starters("network", frozenset({"zabbix.problem_get"}))
    assert "What critical network incidents are currently active?" in network
    assert all("SBCE" not in starter for starter in network)

    communications = available_starters(
        "communications", frozenset({"zabbix.problem_get", GRAFANA_DASHBOARD_OPERATION})
    )
    assert "What communications incidents are currently active?" in communications
    assert "Show the Communication Overview dashboard." in communications


def test_unknown_profile_cannot_silently_fall_back():
    with pytest.raises(ValueError):
        render_system_prompt("all-teams")
    with pytest.raises(ValueError):
        available_starters("all-teams", frozenset())
