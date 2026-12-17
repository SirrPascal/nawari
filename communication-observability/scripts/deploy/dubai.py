"""Dubai deployment adapter. Only existing host links and the managed folder are writable."""

from __future__ import annotations
import hashlib
import json
import ssl
import time
import math
from http.client import HTTPSConnection
from pathlib import Path
from typing import Any, Callable

CONFIG = Path("/etc/nawari-deploy")
FOLDER = "nawari-dubai-pabx"
ICMP = {"icmpping", "icmppingloss", "icmppingsec"}
TEMPLATES = {
    "GS-01": "4fac9ee535a9864fffc9a2ea7e57f7c3157aa2fe8c59dae48923c3bb8cfa16b7",
    "GS-02": "66b88fb2070ed868615744bc4b2fe0b58666202a2f680b708e635785e4f8b5b3",
}


def require(ok: object, msg: str) -> None:
    if not ok:
        raise ValueError(msg)


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def build(source: Path, site: dict) -> dict:
    payload = {unit: json.loads((source / (unit + ".json")).read_bytes()) for unit in TEMPLATES}
    for unit, expected in TEMPLATES.items():
        require(
            hashlib.sha256(canonical(payload[unit])).hexdigest() == expected,
            "unreviewed template changes",
        )
    data = (source / "GS-03.json").read_bytes()
    uid = site["datasource"]
    if data:
        data = data.replace(b'"example-zabbix"', canonical(uid)).replace(
            b'"example-loki"', canonical(site["loki"])
        )
        data = data.replace(b"EXAMPLE-PBX", site["device"].encode()).replace(
            b"hostids%5B0%5D=10001", b"hostids%5B0%5D=" + site["hostid"].encode()
        )
        dashboards = json.loads(data)
        require(
            [d["uid"] for d in dashboards]
            == [
                "nawari-dubai-" + suffix
                for suffix in (
                    "uc",
                    "events",
                    "logs",
                    "services",
                    "wp04",
                    "wp05",
                    "wp06",
                    "overview",
                    "collection",
                )
            ],
            "dashboard identity",
        )
        for board in dashboards:
            for panel in board["panels"]:
                for query in panel["targets"]:
                    if board["uid"] == "nawari-dubai-logs":
                        require(
                            query["datasource"] == {"type": "loki", "uid": site["loki"]}
                            and (
                                'device="'
                                + site["device"]
                                + '",site="dubai",vendor="grandstream",source="syslog"'
                            )
                            in query["expr"]
                            and (
                                panel["type"] != "logs"
                                or " | keep category, severity, operational_severity, parse_status | line_format "
                                in query["expr"]
                            ),
                            "Loki query scope",
                        )
                        continue
                    require(
                        query["datasource"]["uid"] == uid
                        and query["host"]["filter"] == "Dubai Grandstream PABX",
                        "query scope",
                    )
        payload["GS-03"] = dashboards
    require("GS-03" in payload, "empty dashboard release")
    return payload


class DubaiTarget:
    def __init__(self, site: dict, services: Callable[[], dict]):
        self.services = services
        self.site = site
        self.checkpoint: Callable[[dict[str, Any]], None] = lambda record: None

        self.versions: dict[str, int] = {}
        self.created_ids: dict[str, int] = {}

        self.link_attempt: dict[str, str] = {}
        self.prior_links: dict[str, set[str]] = {}
        self.import_attempt: set[str] = set()

    def request(
        self, service: str, method: str, path: str, body: Any = None, missing: bool = False
    ) -> Any:
        context = ssl.create_default_context(cafile=str(CONFIG / "ca.pem"))
        conn = HTTPSConnection(
            self.site["server_ip"], self.site["port"], context=context, timeout=10
        )
        headers = {"Content-Type": "application/json"}
        if service != "zabbix" or body["method"] != "apiinfo.version":
            headers["Authorization"] = (
                "Bearer " + (CONFIG / (service + ".token")).read_text().strip()
            )
        try:
            conn.request(
                method,
                "/" + service + "/" + path,
                None if body is None else canonical(body),
                headers,
            )
            response = conn.getresponse()
            if missing and response.status == 404:
                return None
            require(response.status == 200, f"{service} HTTP {response.status}")
            return json.loads(response.read())
        finally:
            conn.close()

    def rpc(self, method: str, **params: Any) -> Any:
        result = self.request(
            "zabbix",
            "POST",
            "api_jsonrpc.php",
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        )
        require("result" in result and "error" not in result, "Zabbix rejected " + method)
        return result["result"]

    def host(self) -> set[str]:
        (host,) = self.rpc(
            "host.get",
            hostids=[self.site["hostid"]],
            output=["host", "name", "status"],
            selectParentTemplates=["templateid", "host"],
            selectInterfaces=["interfaceid", "ip", "main", "type", "port", "useip", "details"],
            selectMacros=["macro"],
        )
        require(
            (host["host"], host["name"], host["status"])
            == (self.site["device"], "Dubai Grandstream PABX", "0"),
            "host identity",
        )
        require(
            any(
                (i["interfaceid"], i["ip"], i["type"], i["port"], i["main"], i["useip"])
                == (self.site["interfaceid"], self.site["ip"], "2", "161", "1", "1")
                and str(i["details"]["version"]) == "3"
                and str(i["details"]["securitylevel"]) == "2"
                and str(i["details"]["authprotocol"]) == "1"
                and str(i["details"]["privprotocol"]) == "1"
                for i in host["interfaces"]
            ),
            "primary interface",
        )
        require(
            all(
                t["host"]
                in {"Nawari Grandstream UCM6300 by SNMP", "Nawari Grandstream UCM6300 ICMP"}
                for t in host["parentTemplates"]
            ),
            "unexpected parent",
        )
        require(
            not any(m["macro"].startswith("{$IF.SPEED") for m in host["macros"]),
            "capacity override",
        )
        return {t["templateid"] for t in host["parentTemplates"]}

    def rows(self, unit: str, kind: str) -> list[dict[str, Any]]:
        rows = self.rpc(
            kind + ".get",
            hostids=[self.site["hostid"]],
            output=["itemid", "key_", "status", "templateid"],
            **({"selectDiscoveryRule": ["itemid"]} if kind == "item" else {}),
        )
        return [
            r
            for r in rows
            if (
                r["key_"] in ICMP
                if unit == "GS-01"
                else r["key_"].startswith("grandstream.")
                or r["key_"] == "zabbix[host,snmp,available]"
            )
        ]

    def preflight(self, unit: str, data: bytes) -> None:
        if unit == "GS-03":
            group = "Unified Communications/ Grandstream"
            rows = self.rpc(
                "hostgroup.get",
                hostids=[self.site["hostid"]],
                filter={"name": [group]},
                output=["name"],
            )
            require(len(rows) == 1 and rows[0]["name"] == group, "dashboard host group")
            self.dashboard_preflight(json.loads(data))
            return
        require(
            unit in {"GS-01", "GS-02"} and self.rpc("apiinfo.version") == "8.0.0", "version/scope"
        )
        before = self.host()
        self.prior_links[unit] = before.copy()
        (t,) = json.loads(data)["zabbix_export"]["templates"]
        require(
            not self.rows(unit, "item") and not self.rows(unit, "discoveryrule"),
            "existing measurements",
        )
        for field in ("uuid", "host"):
            require(
                not self.rpc(
                    "template.get",
                    filter={field: [t.get(field, t["template"])]},
                    output=["templateid"],
                ),
                "template conflict",
            )

    def install_template(self, unit: str, data: bytes, check: Callable[[], Any]) -> None:
        self.preflight(unit, data)
        before = self.prior_links[unit]
        (t,) = json.loads(data)["zabbix_export"]["templates"]
        check()
        self.import_attempt.add(unit)
        require(
            self.rpc(
                "configuration.import",
                format="json",
                source=data.decode(),
                rules={
                    k: {"createMissing": True} for k in ("templates", "items", "discoveryRules")
                },
            )
            is True,
            "import",
        )
        (row,) = self.rpc(
            "template.get", filter={"uuid": [t["uuid"]]}, output=["host", "templateid"]
        )
        tid = row["templateid"]
        self.checkpoint({"templateid": tid, "prior_links": sorted(before), "linked": False})
        require(
            row["host"] == t["template"] and self.host() == before and tid not in before,
            "parent drift",
        )
        for kind, field in (("item", "items"), ("discoveryrule", "discovery_rules")):
            got = self.rpc(kind + ".get", templateids=[tid], output=["key_"])
            require(
                {r["key_"] for r in got} == {r["key"] for r in t.get(field, [])}, "template drift"
            )
        require(
            not self.rpc("trigger.get", templateids=[tid], output=["triggerid"]),
            "unexpected triggers",
        )
        check()
        self.link_attempt[unit] = tid
        self.rpc(
            "host.massadd", hosts=[{"hostid": self.site["hostid"]}], templates=[{"templateid": tid}]
        )
        require(self.host() == before | {tid}, "link verification")
        self.checkpoint({"templateid": tid, "prior_links": sorted(before), "linked": True})
        for kind, field in (("item", "items"), ("discoveryrule", "discovery_rules")):
            require(
                {r["key"] for r in t.get(field, [])}
                <= {r["key_"] for r in self.rows(unit, kind) if r["status"] == "0"},
                "missing inherited items",
            )

    def dashboard(self, uid: str) -> Any:
        return self.request("grafana", "GET", "api/dashboards/uid/" + uid, missing=True)

    def folder_owner(self, folder: dict) -> None:
        require(
            folder["uid"] == FOLDER
            and folder["title"] == "Dubai PABX"
            and folder["parentUid"] == "nawari-folder-voice-comms",
            "folder owner",
        )

    def dashboard_preflight(self, boards: list[dict[str, Any]]) -> bool:
        folder = self.request("grafana", "GET", "api/folders/" + FOLDER, missing=True)
        if folder is None:
            parent = self.request("grafana", "GET", "api/folders/nawari-folder-voice-comms")
            require(
                parent["title"] == "Voice & Communications" and not parent.get("parentUid"),
                "parent mismatch",
            )
        else:
            self.folder_owner(folder)
        ds = self.request("grafana", "GET", "api/datasources/uid/" + self.site["datasource"])
        require(ds["type"] == "alexanderzobnin-zabbix-datasource", "datasource")
        loki = self.request("grafana", "GET", "api/datasources/uid/" + self.site["loki"])
        require(loki["type"] == "loki", "Loki datasource")

        return folder is None

    def owned(self, uid: str, expected: dict[str, Any]) -> None:
        row = self.dashboard(uid)
        require(
            row["meta"]["folderUid"] == FOLDER and not row["meta"]["provisioned"],
            "dashboard owner drift",
        )
        board = row["dashboard"]
        require(
            board["id"] == self.created_ids[uid]
            and board["version"] == self.versions[uid]
            and all(board.get(k) == v for k, v in expected.items() if k not in {"version", "id"}),
            "dashboard drift",
        )

    def rollback(self, unit: str, data: bytes) -> None:
        if unit not in self.import_attempt:
            return
        require(
            unit in self.link_attempt and self.link_attempt[unit] in self.host(),
            "inspect unlinked import",
        )
        # Scoped containment, never unlink-and-clear or remove history.
        (template,) = json.loads(data)["zabbix_export"]["templates"]
        require(unit in self.prior_links, "missing rollback baseline")
        before = self.prior_links[unit] | {self.link_attempt[unit]}
        require(self.host() == before, "rollback ownership drift")
        owned: dict[str, set[str]] = {}
        rule_ids: set[str] = set()
        for kind, field in (("discoveryrule", "discovery_rules"), ("item", "items")):
            sources = self.rpc(
                kind + ".get", templateids=[self.link_attempt[unit]], output=["itemid", "key_"]
            )
            parents = {r["key_"]: r["itemid"] for r in sources}
            require(set(parents) == {r["key"] for r in template.get(field, [])}, "template changed")
            rows = self.rows(unit, kind)
            for row in rows:
                discovery = row.get("discoveryRule")
                inherited = row["key_"] in parents and row["templateid"] == parents[row["key_"]]
                require(
                    inherited
                    or (
                        kind == "item"
                        and isinstance(discovery, dict)
                        and discovery["itemid"] in rule_ids
                    ),
                    "unowned measurement",
                )
                if kind == "discoveryrule":
                    rule_ids.add(row["itemid"])
            require(set(parents) <= {r["key_"] for r in rows}, "missing rollback items")
            owned[kind] = {r["itemid"] for r in rows}
            for row in rows:
                if row["status"] == "0":
                    self.rpc(kind + ".update", itemid=row["itemid"], status=1)
            require(
                all(r["status"] == "1" for r in self.rows(unit, kind)), "active after containment"
            )

        # Unlink only. Clearing templates would also delete items and their history.
        tid = self.link_attempt[unit]
        require(self.host() == before and tid in before, "rollback ownership drift")
        self.rpc("host.massremove", hostids=[self.site["hostid"]], templateids=[tid])
        require(self.host() == self.prior_links[unit], "unexpected links after rollback")
        for kind, ids in owned.items():
            remaining = self.rows(unit, kind)
            require(
                {r["itemid"] for r in remaining} == ids
                and all(r["status"] == "1" for r in remaining),
                "rollback inventory changed",
            )

    def history(self, unit: str, start: int) -> None:
        require(self.link_attempt[unit] in self.host(), "link lost")
        keys = (
            ICMP
            if unit == "GS-01"
            else {
                "grandstream.agent.uptime",
                "grandstream.if.oper[eth0]",
                "grandstream.if.oper[eth1]",
                "grandstream.cpu.util",
            }
        )
        rows = self.rpc(
            "item.get",
            hostids=[self.site["hostid"]],
            filter={"key_": sorted(keys)},
            output=["key_", "itemid", "value_type", "state", "status"],
        )
        require({r["key_"] for r in rows} == keys, "missing metrics")
        for row in rows:
            require(row["state"] == row["status"] == "0", "unsupported item")
            samples = self.rpc(
                "history.get",
                itemids=[row["itemid"]],
                history=int(row["value_type"]),
                time_from=start,
                sortfield="clock",
                sortorder="DESC",
                limit=2,
                output="extend",
            )
            for sample in samples:
                v = float(sample["value"])
                key = row["key_"]
                require(math.isfinite(v) and v >= 0, "invalid telemetry")
                if key == "icmpping":
                    require(v == 1, "device unreachable")
                if key == "icmppingloss":
                    require(v < 100, "complete loss")
                if key == "grandstream.cpu.util":
                    require(v <= 100, "cpu range")
                if key.startswith("grandstream.if.oper"):
                    require(1 <= v <= 7, "interface state")
            require(
                len(samples) == 2
                and int(samples[1]["clock"]) >= start
                and 0 <= time.time() - int(samples[0]["clock"]) < 300
                and 0 < int(samples[0]["clock"]) - int(samples[1]["clock"]) <= 300,
                "insufficient fresh history",
            )

    def write(self, expected: dict, before: dict | None) -> dict:
        uid = expected["uid"]
        row = self.dashboard(uid)
        require(
            (row is None and before is None)
            or (
                before is not None
                and row
                and row["dashboard"] == before
                and row["meta"]["folderUid"] == FOLDER
                and not row["meta"]["provisioned"]
            ),
            "dashboard ownership drift",
        )
        body: dict[str, Any] = dict(
            expected,
            id=before["id"] if before else None,
            version=before["version"] if before else 0,
        )
        result = self.request(
            "grafana",
            "POST",
            "api/dashboards/db",
            {"dashboard": body, "folderUid": FOLDER, "overwrite": False},
        )
        require(
            result["status"] == "success"
            and result["uid"] == uid
            and result["version"] == body["version"] + 1
            and (not before or result["id"] == before["id"]),
            "write mismatch",
        )
        self.created_ids[uid] = result["id"]
        self.versions[uid] = result["version"]
        return result

    def query_probe(self, board: dict) -> None:
        query = board["panels"][0]["targets"][0]
        require(
            query["item"]["filter"] == "ICMP reachability"
            and query["datasource"]["uid"] == self.site["datasource"],
            "unexpected probe",
        )
        now = int(time.time() * 1000)
        response = self.request(
            "grafana",
            "POST",
            "api/ds/query",
            {
                "from": str(now - 600000),
                "to": str(now),
                "queries": [dict(query, intervalMs=60000, maxDataPoints=600)],
            },
        )
        result = response.get("results", {}).get(query["refId"], {})
        require(
            not result.get("error") and len(result.get("frames", [])) == 1, "Grafana query failed"
        )
        values = result["frames"][0]["data"]["values"]
        require(
            len(values) == 2 and len(values[0]) == len(values[1]) and len(values[0]) > 0,
            "invalid series",
        )
        when, value = values[0][-1], values[1][-1]
        require(
            isinstance(when, (int, float)) and 0 <= now - when < 300000 and value == 1,
            "stale or unavailable ICMP series",
        )

    def health(self) -> None:
        require(self.services().get("services") == "healthy", "service health")
        require(
            self.request("grafana", "GET", "api/health")["database"] == "ok", "Grafana database"
        )
        require(self.rpc("apiinfo.version") == "8.0.0", "Zabbix version")
        self.preflight("GS-03", canonical([]))
        require(not self.dashboard_preflight([]), "missing dedicated Dubai folder")

    def backup(self) -> dict:
        self.health()
        return {
            "links": sorted(self.host()),
            "boards": {uid: self.dashboard(uid)["dashboard"] for uid in self.created_ids},
        }

    def check_links(self, unit: str, artifact: dict, tid: str) -> None:
        (template,) = artifact["zabbix_export"]["templates"]
        (remote,) = self.rpc("template.get", templateids=[tid], output=["uuid", "host"])
        require(
            remote["uuid"] == template["uuid"] and remote["host"] == template["template"],
            "template identity",
        )
        require(
            not self.rpc("trigger.get", templateids=[tid], output=["triggerid"]),
            "unexpected template triggers",
        )
        for kind, key in [("item", "items"), ("discoveryrule", "discovery_rules")]:
            items = self.rows(unit, kind)
            require(
                {i["key"] for i in template.get(key, [])}
                <= {i["key_"] for i in items if i["status"] == "0"},
                "disabled or missing measurements",
            )

    def load_ownership(self, owned: dict) -> None:
        self.link_attempt = dict(owned["links"])
        self.created_ids = {uid: meta["id"] for uid, meta in owned["boards"].items()}

    def verify(self, artifact: dict, owned: dict) -> None:
        self.load_ownership(owned)
        self.query_probe(artifact["GS-03"][0])
        self.health()
        require(self.host() == set(self.link_attempt.values()), "unexpected links")
        for unit in TEMPLATES:
            self.check_links(unit, artifact[unit], self.link_attempt[unit])
            self.history(unit, int(time.time()) - 600)
        for board in artifact["GS-03"]:
            uid = board["uid"]
            self.versions[uid] = owned["boards"][uid]["version"]
            self.owned(uid, board)
        require(
            self.rpc("trigger.get", hostids=[self.site["hostid"]], output=["triggerid"]) == [],
            "unexpected host triggers",
        )

    def wait_for_history(self, unit: str, start: int) -> None:
        deadline = time.monotonic() + 900
        while True:
            try:
                self.history(unit, start)
                return
            except ValueError as err:
                if (
                    str(err)
                    not in ("insufficient fresh history", "missing metrics", "unsupported item")
                    or time.monotonic() >= deadline
                ):
                    raise
            time.sleep(15)

    def apply(self, artifact: dict, checkpoint: Callable[[dict], None], prior: dict) -> dict:
        boards = artifact["GS-03"]
        require(set(prior["links"]) == set(self.link_attempt.values()), "unexpected host links")
        for d in boards:
            uid = d["uid"]
            existing = self.dashboard(uid)
            require(
                (not existing and uid not in self.created_ids)
                or (
                    existing
                    and uid in self.created_ids
                    and existing["dashboard"] == prior["boards"].get(uid)
                    and existing["dashboard"]["version"] == self.versions[uid]
                    and existing["dashboard"]["id"] == self.created_ids[uid]
                    and not existing["meta"]["provisioned"]
                    and existing["meta"]["folderUid"] == FOLDER
                ),
                "unexpected dashboard",
            )
        owned: dict[str, Any] = {
            "boards": {},
            "links": dict(self.link_attempt),
            "writes": [],
            "templates": {},
        }
        for unit in TEMPLATES:
            if unit not in self.link_attempt:
                self.preflight(unit, canonical(artifact[unit]))
        for unit in TEMPLATES:
            if unit not in self.link_attempt:

                def stage(record: dict) -> None:
                    owned["templates"][unit] = dict(record, source=artifact[unit])
                    checkpoint(owned)

                self.checkpoint = stage
                start = int(time.time()) + 1
                self.install_template(unit, canonical(artifact[unit]), lambda: None)
                owned["links"][unit] = self.link_attempt[unit]
                checkpoint(owned)
                self.wait_for_history(unit, start)
            self.check_links(unit, artifact[unit], self.link_attempt[unit])
            self.history(unit, int(time.time()) - 600)
        self.query_probe(boards[0])
        for d in boards:
            uid = d["uid"]
            old = prior["boards"].get(uid)
            if old and all(old.get(k) == v for k, v in d.items() if k not in ("id", "version")):
                result = old
            else:
                owned["inflight"] = uid
                checkpoint(owned)
                result = self.write(d, old)
                owned.pop("inflight")
                owned["writes"].append(uid)
            owned["boards"][uid] = dict(id=result["id"], version=result["version"])
            checkpoint(owned)
        return owned

    def restore(self, before: dict, owned: dict) -> dict:
        versions = {}
        failed = []
        for uid in reversed(owned.get("writes", [])):
            try:
                current = self.dashboard(uid)
                board = current["dashboard"]
                meta = owned["boards"][uid]
                require(
                    current["meta"]["folderUid"] == FOLDER
                    and not current["meta"]["provisioned"]
                    and board["id"] == meta["id"]
                    and board["version"] == meta["version"],
                    "concurrent change",
                )
                old = before["boards"].get(uid)
                if old:
                    self.write(old, board)
                    self.owned(uid, old)
                    versions[uid] = self.versions[uid]
                else:
                    self.request("grafana", "DELETE", "api/dashboards/uid/" + uid)
                    require(self.dashboard(uid) is None, "dashboard removal")
            except Exception:
                failed.append(uid)
        if owned.get("inflight"):
            uid = owned["inflight"]
            current = self.dashboard(uid)
            if (current and current["dashboard"]) != before["boards"].get(uid):
                failed.append(uid)
        for unit in reversed(TEMPLATES):
            rec = owned.get("templates", {}).get(unit)
            if not rec:
                continue
            try:
                if rec["templateid"] in self.host():
                    self.import_attempt.add(unit)
                    self.link_attempt[unit] = rec["templateid"]
                    self.prior_links[unit] = set(rec["prior_links"])
                    self.rollback(unit, canonical(rec["source"]))
            except Exception:
                failed.append(unit)
        require(
            not failed and sorted(self.host()) == before["links"], "reconcile interrupted writes"
        )
        self.health()
        return versions
