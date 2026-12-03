"""Register the development probe's documented, unauthenticated Microsoft checks."""

import json
import os

from . import synthetic_service
from .contracts import identifier
from .fqdn_probe import origin

IDENTITY = "https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration"
PUBLIC = {
    "outlook": ("https://outlook.office.com/", [301]),
    "exchange-online": ("https://outlook.office365.com/", [301]),
    "entra-id": (IDENTITY, [200]),
    "m365-portal": ("https://www.microsoft365.com/", [302]),
    "teams": ("https://teams.microsoft.com/", [302]),
    "excel-web": ("https://excel.cloud.microsoft/", [301]),
    "word-web": ("https://word.cloud.microsoft/", [301]),
    "powerpoint-web": ("https://powerpoint.cloud.microsoft/", [301]),
}
SCHEDULES = {"icmp": 300, "dns": 300, "tcp": 300, "tls": 900, "http": 300}
PROBE_SITE = "external-development"


def configure(store, tenant):
    identifier(tenant)
    origins = {origin(value) for value in os.getenv("NAWARI_SYNTHETIC_PUBLIC_ORIGINS", "").split()}
    if os.getenv("NAWARI_SYNTHETIC_ALLOW_PUBLIC") != "1" or not {origin(target) for target, _ in PUBLIC.values()} <= origins:
        raise ValueError("configure_exact_microsoft_origins_for_this_probe")
    probe = synthetic_service.local_identity()
    if not store.get_site(tenant, PROBE_SITE):
        store.create_site(tenant, PROBE_SITE, "External development probe", "", "", "", 0, 0, status="maintenance")
    synthetic_service.put_location(store, tenant, {"location_id": probe, "scope": "public", "environment": "lab",
                                                  "site": PROBE_SITE}, fixture=False)
    with store.db.transaction() as session:
        for group, entries in synthetic_service.PROPOSED.items():
            category = {"Microsoft 365": "saas", "Communications": "voice",
                        "Identity": "infrastructure", "Infrastructure Dependencies": "infrastructure"}.get(group, "internal")
            for service, name, _ in entries:
                target = PUBLIC.get(service, ("", []))[0]
                description = ("Unauthenticated public entry point." if target else
                               "Registered for monitoring. Requires an appropriate configured endpoint or telemetry source.")
                now = store.clock()
                session.execute(
                    "INSERT INTO services (tenant,service_id,name,category,tier,description,target_url,status,health_score,created_at,updated_at) "
                    "VALUES (?,?,?,?,?,?,?,'maintenance',0,?,?) ON CONFLICT (tenant,service_id) DO NOTHING",
                    (tenant, service, name, category, "tier_1", description, target, now, now),
                )
                definition = {"name": name, "category": group, "environment": "lab", "owner": "operations",
                              "criticality": "tier_1", "dependencies": ["entra-id"] if service in PUBLIC and service != "entra-id" else [],
                              "description": description}
                session.execute("INSERT INTO synthetic_service_profiles VALUES (?,?,?) ON CONFLICT (tenant,service_id) DO NOTHING",
                                (tenant, service, json.dumps(definition)))
    count = 0
    for service, (target, statuses) in PUBLIC.items():
        for kind, interval in SCHEDULES.items():
            test = f"svc-check-{service}-{kind}"
            with store.db.transaction() as session:
                exists = session.one("SELECT test_id FROM synthetic_assurance_checks WHERE tenant=? AND test_id=?", (tenant, test))
            if exists:
                continue
            synthetic_service.put_check(store, tenant, {"test_id": test, "service_id": service,
                "name": f"{service} {kind.upper()}", "location_id": probe, "kind": kind, "target": target,
                "enabled": True, "approved": True, "interval_seconds": interval, "timeout_seconds": 8,
                "expected_status": statuses, "alert_policy": "disabled" if kind == "icmp" else "shadow",
                "contains": '"issuer"' if service == "entra-id" and kind == "http" else ""}, fixture=False)
            count += 1
    return {"created_checks": count, "probe": probe, "site": PROBE_SITE}
