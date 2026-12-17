"""tests/unit/test_multisite_packaging.py
=======================================
Unit tests for Deployment Profiles and Packaging Engine (Workstream 13G).
"""

import pytest
from services.multisite.packaging import (
    DeploymentProfileManager,
    ProductionGatingViolation,
    SystemdUnitGenerator,
)


@pytest.fixture
def profile_mgr():
    return DeploymentProfileManager()


def test_profile_loading_and_attributes(profile_mgr):
    # 1. Simulation profile
    sim = profile_mgr.load_profile("simulation")
    assert sim["profile_name"] == "simulation"
    assert sim["live_mutation_allowed"] is False

    # 2. Staging profile
    stg = profile_mgr.load_profile("staging")
    assert stg["profile_name"] == "staging"
    assert stg["host_resource_budget"]["max_container_memory_mb"] <= 2252

    # 3. Production profiles
    prod_single = profile_mgr.load_profile("single-site-production")
    assert prod_single["live_mutation_allowed"] is True

    prod_multi = profile_mgr.load_profile("multi-site-production")
    assert prod_multi["live_mutation_allowed"] is True

    # 4. Unknown profile
    with pytest.raises(FileNotFoundError):
        profile_mgr.load_profile("nonexistent-profile")


def test_profiles_are_configuration_only(profile_mgr, tmp_path):
    for name in ("simulation", "staging", "single-site-production", "multi-site-production"):
        assert profile_mgr.validate_deployment_eligibility(name)["status"] == "VALID_CONFIGURATION"
    (tmp_path / "staging.yaml").write_text("profile_name: other")
    with pytest.raises(ProductionGatingViolation):
        DeploymentProfileManager(str(tmp_path)).assert_deployment_allowed("staging")


def test_systemd_unit_file_generation():
    # 1. Hub config unit
    hub_cfg = SystemdUnitGenerator.get_standard_hub_config()
    hub_unit = SystemdUnitGenerator.generate_unit(hub_cfg)
    assert "Description=Nawari Central Hub" in hub_unit
    assert "MemoryMax=768M" in hub_unit
    assert "CPUQuota=80%" in hub_unit
    assert "ProtectSystem=strict" in hub_unit
    assert "NoNewPrivileges=true" in hub_unit
    assert "Restart=always" in hub_unit
    assert "WatchdogSec=30s" in hub_unit

    # 2. Regional proxy unit
    proxy_cfg = SystemdUnitGenerator.get_standard_proxy_config()
    proxy_unit = SystemdUnitGenerator.generate_unit(proxy_cfg)
    assert "MemoryMax=256M" in proxy_unit
    assert "CPUQuota=40%" in proxy_unit

    # 3. Edge collector unit
    edge_cfg = SystemdUnitGenerator.get_standard_edge_config()
    edge_unit = SystemdUnitGenerator.generate_unit(edge_cfg)
    assert "MemoryMax=128M" in edge_unit
    assert "CPUQuota=25%" in edge_unit
