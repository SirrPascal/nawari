"""Read the published Microsoft 365 Worldwide catalog without scheduling probes."""

import json
import re
from urllib.request import build_opener, Request
from uuid import UUID

from .microsoft_graph import NoRedirect

SOURCE = "https://endpoints.office.com"
VERSION = re.compile(r"[0-9]{10}")


def refresh(store, client_id, opener=None):
    client = str(UUID(client_id))
    opener = opener or build_opener(NoRedirect())

    def fetch(path):
        with opener.open(Request(f"{SOURCE}/{path}?ClientRequestId={client}"), timeout=8) as response:
            body = response.read(4 * 1024 * 1024 + 1)
            if len(body) > 4 * 1024 * 1024:
                raise ValueError("endpoint_catalog_too_large")
            return json.loads(body)

    with store.db.transaction() as session:
        previous = session.one("SELECT * FROM microsoft_endpoint_catalog WHERE cloud='worldwide'")
    version = fetch("version/worldwide")["latest"]
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise ValueError("invalid_endpoint_catalog_version")
    if previous and version <= previous["version"]:
        return {"version": previous["version"], "updated": False}
    endpoints = fetch("endpoints/worldwide")
    if not isinstance(endpoints, list) or not endpoints or any(
        not isinstance(item, dict) or type(item.get("id")) is not int for item in endpoints
    ):
        raise ValueError("invalid_endpoint_catalog")
    items = [{key: item.get(key) for key in
              ("id", "serviceArea", "serviceAreaDisplayName", "category", "required", "urls", "ips", "tcpPorts", "udpPorts")}
             for item in endpoints]
    changes = fetch("changes/worldwide/" + previous["version"]) if previous else []
    if not isinstance(changes, list):
        raise ValueError("invalid_endpoint_changes")
    document = {"source": SOURCE, "endpoints": items, "changes": changes}
    if fetch("version/worldwide")["latest"] != version:
        raise ValueError("endpoint_catalog_changed_during_refresh")
    with store.db.transaction() as session:
        updated = session.execute(
            "INSERT INTO microsoft_endpoint_catalog VALUES (?,?,?,?) ON CONFLICT (cloud) DO UPDATE SET "
            "version=excluded.version,observed_at=excluded.observed_at,document=excluded.document "
            "WHERE microsoft_endpoint_catalog.version<excluded.version",
            ("worldwide", version, store.clock(), json.dumps(document)),
        ).rowcount
    return {"version": version, "updated": bool(updated)}
