"""Offline artifact build for the workflow. Resolve live identifiers only on the server."""

import hashlib
from pathlib import Path
from scripts.deploy.dubai import build, canonical

if __name__ == "__main__":
    source = Path("provisioning/grandstream/polling")
    result = build(
        source,
        dict(
            device="EXAMPLE-PBX", hostid="10001", datasource="example-zabbix", loki="example-loki"
        ),
    )
    for name, value in result.items():
        print(name, hashlib.sha256(canonical(value)).hexdigest())
