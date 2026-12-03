#!/usr/bin/env python3
"""Publish only approved, TLS-verified CM VIP certificate ownership evidence.

The certificate match is supplementary service-endpoint evidence. It does not
measure appliance role, duplication, standby readiness, DR, or failover time.
The default invocation never sends values; publishing requires --publish and
an approved server-side configuration file.
"""

import argparse
import hashlib
import json
import os
import re
import socket
import ssl
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path


class UnqualifiedOwnership(ValueError):
    """The observed endpoint cannot support a unique ownership claim."""


def probe_certificate(endpoint, ca_file):
    """Return a verified leaf fingerprint with CA and hostname validation on."""
    context = ssl.create_default_context(cafile=ca_file)
    with (
        socket.create_connection((endpoint["address"], 443), timeout=5) as connection,
        context.wrap_socket(connection, server_hostname=endpoint["server_name"]) as tls,
    ):
        return hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest()


def assess_ownership(config, probe=probe_certificate):
    """Return only qualified VIP owner items or raise without sending anything."""
    if (
        config.get("identity_verified") is not True
        or config.get("ownership_method_approved") is not True
    ):
        raise UnqualifiedOwnership(
            "inventory binding or ownership method is not approved"
        )
    nodes = config.get("nodes", [])
    if len(nodes) != 2 or not config.get("ca_file") or not config.get("vip"):
        raise UnqualifiedOwnership(
            "two bound nodes, a VIP, and a trusted CA are required"
        )
    expected = [node.get("sha256", "").lower() for node in nodes]
    if any(re.fullmatch(r"[0-9a-f]{64}", value) is None for value in expected):
        raise UnqualifiedOwnership("both physical certificate pins are required")
    if len(set(expected)) != 2:
        raise UnqualifiedOwnership("physical endpoints share a certificate")
    if any(
        re.fullmatch(r"[A-Za-z0-9_.-]+", node.get("name", "")) is None for node in nodes
    ):
        raise UnqualifiedOwnership("invalid physical node name")

    observed = [probe(node, config["ca_file"]).lower() for node in nodes]
    if observed != expected:
        raise UnqualifiedOwnership(
            "physical endpoint certificate differs from approved binding"
        )
    vip_fingerprint = probe(config["vip"], config["ca_file"]).lower()
    matches = [
        index
        for index, fingerprint in enumerate(observed)
        if fingerprint == vip_fingerprint
    ]
    if len(matches) != 1:
        raise UnqualifiedOwnership(
            "VIP certificate does not identify one bound endpoint"
        )
    index = matches[0]
    return {"avaya.cm.vip.active_cm": nodes[index]["name"]}


def publish(config, values):
    host = config.get("zabbix_host", "")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", host):
        raise UnqualifiedOwnership("invalid Zabbix host binding")
    if set(values) != {"avaya.cm.vip.active_cm"} or not re.fullmatch(
        r"[A-Za-z0-9_.-]+", values["avaya.cm.vip.active_cm"]
    ):
        raise UnqualifiedOwnership("only one validated owner item may be published")
    payload = "".join(f"{host} {key} {value}\n" for key, value in values.items())
    result = subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            "nawari-zabbix-server",
            "zabbix_sender",
            "-z",
            "127.0.0.1",
            "-i",
            "-",
        ],
        input=payload,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )
    if (
        result.returncode
        or re.search(r"processed: 1; failed: 0; total: 1", result.stdout) is None
    ):
        raise RuntimeError("Zabbix sender did not confirm acceptance")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=os.environ.get("NAWARI_CM_HA_CONFIG_FILE"))
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args(argv)
    if not args.config:
        print("CM VIP collection unavailable: approved config missing", file=sys.stderr)
        return 2
    try:
        config = json.loads(Path(args.config).read_text())
        values = assess_ownership(config)
        if args.publish:
            publish(config, values)
        print(
            json.dumps(
                {
                    "observed_at": datetime.now(UTC).isoformat(),
                    "qualified": True,
                    "published": args.publish,
                    "owner": values["avaya.cm.vip.active_cm"],
                }
            )
        )
        return 0
    except (
        UnqualifiedOwnership,
        OSError,
        ssl.SSLError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
        subprocess.TimeoutExpired,
    ) as exc:
        print(
            f"CM VIP collection unavailable: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
