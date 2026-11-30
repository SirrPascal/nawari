"""Security and reproducibility checks for the managed SNMP trap receiver."""

from __future__ import annotations

import os
from pathlib import Path
import stat
import subprocess

import yaml


ROOT = Path(__file__).resolve().parents[3]
TRAP_DIR = ROOT / "communication-observability/docker/zabbix/snmptraps"
ENTRYPOINT = TRAP_DIR / "entrypoint.sh"
BASE_CONFIG = TRAP_DIR / "snmptrapd.conf"
PROD_COMPOSE = ROOT / "communication-observability/docker/compose.prod.yaml"


def _write_secret(path: Path, value: str) -> None:
    path.write_text(f"{value}\n")
    path.chmod(0o600)


def test_versioned_base_config_disables_community_authentication() -> None:
    config = BASE_CONFIG.read_text()

    assert "authCommunity" not in config
    assert "disableAuthorization" not in config
    assert "createUser" not in config


def test_entrypoint_rejects_missing_secret_files(tmp_path: Path) -> None:
    env = os.environ.copy()
    env.update(
        {
            "SNMPTRAPD_BASE_CONF": str(BASE_CONFIG),
            "SNMPTRAPD_TARGET_CONF": str(tmp_path / "runtime.conf"),
            "SNMPTRAP_HANDLER": str(TRAP_DIR / "zabbix_trap_handler.sh"),
        }
    )

    result = subprocess.run(
        ["/bin/sh", str(ENTRYPOINT), "--validate-config"],
        text=True,
        capture_output=True,
        env=env,
    )

    assert result.returncode != 0
    assert "AVAYA_SBCE_SNMP_AUTH_PASS_FILE" in result.stderr
    assert "readable secret file" in result.stderr


def test_entrypoint_renders_authpriv_users_from_secret_files(tmp_path: Path) -> None:
    secret_values = {
        "AVAYA_SBCE_SNMP_AUTH_PASS_FILE": "sbce-auth-test-value",
        "AVAYA_SBCE_SNMP_PRIV_PASS_FILE": "sbce-priv-test-value",
        "AVAYA_SMGR_SNMP_AUTH_PASS_FILE": "smgr-auth-test-value",
        "AVAYA_SMGR_SNMP_PRIV_PASS_FILE": "smgr-priv-test-value",
    }
    env = os.environ.copy()
    for variable, value in secret_values.items():
        path = tmp_path / variable.lower()
        _write_secret(path, value)
        env[variable] = str(path)

    target = tmp_path / "runtime.conf"
    env.update(
        {
            "SNMPTRAPD_BASE_CONF": str(BASE_CONFIG),
            "SNMPTRAPD_TARGET_CONF": str(target),
            "SNMPTRAP_HANDLER": str(TRAP_DIR / "zabbix_trap_handler.sh"),
        }
    )
    result = subprocess.run(
        ["/bin/sh", str(ENTRYPOINT), "--validate-config"],
        text=True,
        capture_output=True,
        env=env,
        check=True,
    )

    rendered = target.read_text()
    assert "authUser log,execute,net -s usm Observability priv" in rendered
    assert "createUser -e" in rendered
    assert "authCommunity" not in rendered
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    for value in secret_values.values():
        assert value in rendered
        assert value not in result.stdout
        assert value not in result.stderr


def test_entrypoint_rejects_malformed_engine_id_without_exposing_secrets(
    tmp_path: Path,
) -> None:
    env = os.environ.copy()
    secret_value = "never-print-this-value"
    for variable in (
        "AVAYA_SBCE_SNMP_AUTH_PASS_FILE",
        "AVAYA_SBCE_SNMP_PRIV_PASS_FILE",
        "AVAYA_SMGR_SNMP_AUTH_PASS_FILE",
        "AVAYA_SMGR_SNMP_PRIV_PASS_FILE",
    ):
        path = tmp_path / variable.lower()
        _write_secret(path, secret_value)
        env[variable] = str(path)
    env.update(
        {
            "SNMPTRAPD_BASE_CONF": str(BASE_CONFIG),
            "SNMPTRAPD_TARGET_CONF": str(tmp_path / "runtime.conf"),
            "SNMPTRAP_HANDLER": str(TRAP_DIR / "zabbix_trap_handler.sh"),
            "AVAYA_SBCE_ENGINE_ID_131": "0x12;injected",
        }
    )

    result = subprocess.run(
        ["/bin/sh", str(ENTRYPOINT), "--validate-config"],
        text=True,
        capture_output=True,
        env=env,
    )

    assert result.returncode != 0
    assert "non-hexadecimal" in result.stderr
    assert secret_value not in result.stdout
    assert secret_value not in result.stderr


def test_production_compose_uses_secret_files_not_passphrase_environment() -> None:
    compose = yaml.safe_load(PROD_COMPOSE.read_text())
    service = compose["services"]["zabbix-snmptraps"]
    environment = "\n".join(service["environment"])

    assert "SNMP_AUTH_PASS=" not in environment
    assert "SNMP_PRIV_PASS=" not in environment
    assert all(
        name in service["secrets"]
        for name in (
            "avaya_sbce_snmp_auth_pass",
            "avaya_sbce_snmp_priv_pass",
            "avaya_smgr_snmp_auth_pass",
            "avaya_smgr_snmp_priv_pass",
        )
    )
    assert set(service["secrets"]) <= set(compose["secrets"])
    for mount in service["volumes"]:
        source = mount.split(":", 1)[0]
        assert (PROD_COMPOSE.parent / source).is_file(), source


def test_untrusted_sender_cannot_claim_known_device_through_varbinds(
    tmp_path: Path,
) -> None:
    env = os.environ.copy()
    env["ZABBIX_USER_HOME_DIR"] = str(tmp_path)
    payload = (
        "untrusted.example\n"
        "UDP: [192.0.2.44]:40000->[10.2.1.58]:162\n"
        '1.3.6.1.4.1.99999.1 "spoofed SIPAVSBCE2 at 10.2.156.132"\n'
    )

    subprocess.run(
        ["/bin/bash", str(TRAP_DIR / "zabbix_trap_handler.sh")],
        input=payload,
        text=True,
        capture_output=True,
        env=env,
        check=True,
    )

    written = (tmp_path / "snmptraps/snmptraps.log").read_text()
    assert "ZBXTRAP 192.0.2.44" in written
    assert "ZBXTRAP 10.2.156.132" not in written
    assert written.splitlines()[1].startswith("UDP: [192.0.2.44]")


def test_trusted_proxy_does_not_choose_between_ambiguous_device_claims(
    tmp_path: Path,
) -> None:
    env = os.environ.copy()
    env["ZABBIX_USER_HOME_DIR"] = str(tmp_path)
    payload = (
        "proxy.example\n"
        "UDP: [10.2.156.45]:40000->[10.2.1.58]:162\n"
        '1.3.6.1.4.1.99999.1 "SIPAVSBCE2 10.2.156.132"\n'
        '1.3.6.1.4.1.99999.2 "Hdq-AVSBC 10.2.156.131"\n'
    )

    subprocess.run(
        ["/bin/bash", str(TRAP_DIR / "zabbix_trap_handler.sh")],
        input=payload,
        text=True,
        capture_output=True,
        env=env,
        check=True,
    )

    written = (tmp_path / "snmptraps/snmptraps.log").read_text()
    assert "ZBXTRAP 10.2.156.45" in written
    assert "ZBXTRAP 10.2.156.131" not in written
    assert "ZBXTRAP 10.2.156.132" not in written


def test_secret_file_rejects_multiple_records_and_preserves_trailing_space(
    tmp_path: Path,
) -> None:
    env = os.environ.copy()
    variables = (
        "AVAYA_SBCE_SNMP_AUTH_PASS_FILE",
        "AVAYA_SBCE_SNMP_PRIV_PASS_FILE",
        "AVAYA_SMGR_SNMP_AUTH_PASS_FILE",
        "AVAYA_SMGR_SNMP_PRIV_PASS_FILE",
    )
    for variable in variables:
        path = tmp_path / variable.lower()
        _write_secret(path, "value-with-space ")
        env[variable] = str(path)
    target = tmp_path / "runtime.conf"
    env.update(
        {
            "SNMPTRAPD_BASE_CONF": str(BASE_CONFIG),
            "SNMPTRAPD_TARGET_CONF": str(target),
            "SNMPTRAP_HANDLER": str(TRAP_DIR / "zabbix_trap_handler.sh"),
        }
    )

    subprocess.run(
        ["/bin/sh", str(ENTRYPOINT), "--validate-config"],
        text=True,
        capture_output=True,
        env=env,
        check=True,
    )
    assert '"value-with-space "' in target.read_text()

    Path(env[variables[0]]).write_text("first\nsecond")
    result = subprocess.run(
        ["/bin/sh", str(ENTRYPOINT), "--validate-config"],
        text=True,
        capture_output=True,
        env=env,
    )
    assert result.returncode != 0
    assert "exactly one line" in result.stderr


def test_entrypoint_rejects_missing_trap_handler(tmp_path: Path) -> None:
    env = os.environ.copy()
    for variable in (
        "AVAYA_SBCE_SNMP_AUTH_PASS_FILE",
        "AVAYA_SBCE_SNMP_PRIV_PASS_FILE",
        "AVAYA_SMGR_SNMP_AUTH_PASS_FILE",
        "AVAYA_SMGR_SNMP_PRIV_PASS_FILE",
    ):
        path = tmp_path / variable.lower()
        _write_secret(path, "test-secret-value")
        env[variable] = str(path)
    env.update(
        {
            "SNMPTRAPD_BASE_CONF": str(BASE_CONFIG),
            "SNMPTRAPD_TARGET_CONF": str(tmp_path / "runtime.conf"),
            "SNMPTRAP_HANDLER": str(tmp_path / "missing-handler"),
        }
    )

    result = subprocess.run(
        ["/bin/sh", str(ENTRYPOINT), "--validate-config"],
        text=True,
        capture_output=True,
        env=env,
    )

    assert result.returncode != 0
    assert "SNMPTRAP_HANDLER must name an executable file" in result.stderr
