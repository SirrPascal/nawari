"""Durable, allowlisted Grafana alert-instance state for Zabbix trapper items.

Each approved Grafana rule/fingerprint maps to one pre-provisioned trapper item and
trigger. Notification actions remain Zabbix-owned. This module does not create
hosts, items, triggers, routes, or notification media from webhook labels.
"""

from dataclasses import dataclass
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
import fcntl
from hashlib import sha256
import json
import os
import sqlite3
import stat
import time


@dataclass(frozen=True)
class Route:
    environment: str
    rule_uid: str
    fingerprint: str
    owner: str
    itemid: str
    triggerid: str


def _timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("Invalid alert timestamp")
    try:
        parsed = datetime.fromisoformat(value)
    except (ValueError, OverflowError) as exc:
        raise ValueError("Invalid alert timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError("Alert timestamp must include timezone")
    return parsed.astimezone(UTC).isoformat()


class IncidentSync:
    def __init__(self, database, environment, routes):
        self.database = Path(database)
        self.environment = environment
        self.routes = {}
        itemids = set()
        for route in routes:
            if route.environment != environment:
                raise ValueError("Route environment mismatch")
            for identifier in (route.itemid, route.triggerid):
                if (
                    not isinstance(identifier, str)
                    or len(identifier) > 20
                    or not identifier.isascii()
                    or not identifier.isdecimal()
                    or identifier == "0"
                    or str(int(identifier)) != identifier
                    or int(identifier) > 18446744073709551615
                ):
                    raise ValueError("Zabbix IDs must be canonical positive integers")
            key = (route.rule_uid, route.fingerprint)
            if key in self.routes or route.itemid in itemids:
                raise ValueError("Duplicate Grafana route or Zabbix item")
            self.routes[key] = route
            itemids.add(route.itemid)
        if not self.routes:
            raise ValueError("No approved Grafana routes")
        self.database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            fd = os.open(self.database, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            mode = self.database.lstat().st_mode
            if not stat.S_ISREG(mode) or mode & 0o077:
                raise ValueError("Unsafe incident state file") from None
        else:
            os.close(fd)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS metadata (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    environment TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS route_registry (
                    rule_uid TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    itemid TEXT NOT NULL UNIQUE,
                    triggerid TEXT NOT NULL UNIQUE,
                    PRIMARY KEY (rule_uid, fingerprint)
                );
                CREATE TABLE IF NOT EXISTS streams (
                    rule_uid TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    active INTEGER NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    occurrence INTEGER NOT NULL,
                    PRIMARY KEY (rule_uid, fingerprint)
                );
                CREATE TABLE IF NOT EXISTS pending_firings (
                    rule_uid TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    PRIMARY KEY (rule_uid, fingerprint, started_at)
                );
                CREATE TABLE IF NOT EXISTS resolved_tombstones (
                    rule_uid TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT NOT NULL,
                    PRIMARY KEY (rule_uid, fingerprint, started_at)
                );
                CREATE TABLE IF NOT EXISTS outbox (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rule_uid TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    itemid TEXT NOT NULL,
                    triggerid TEXT NOT NULL,
                    occurrence INTEGER NOT NULL,
                    value INTEGER NOT NULL,
                    source_at TEXT NOT NULL,
                    applied_clock INTEGER NOT NULL,
                    submitted_at TEXT
                );
                CREATE TABLE IF NOT EXISTS rejected_webhook_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    payload_sha256 TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    received_at TEXT NOT NULL
                );
            """)
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT environment FROM metadata WHERE singleton=1").fetchone()
            if existing and existing[0] != environment:
                raise ValueError("Incident state environment mismatch")
            if not existing:
                db.execute("INSERT INTO metadata VALUES(1,?)", (environment,))
            for route in self.routes.values():
                key = (route.rule_uid, route.fingerprint)
                existing = db.execute(
                    """
                    SELECT owner,itemid,triggerid FROM route_registry
                    WHERE rule_uid=? AND fingerprint=?
                """,
                    key,
                ).fetchone()
                declared = (route.owner, route.itemid, route.triggerid)
                if existing and existing != declared:
                    raise ValueError("Approved Zabbix route mapping changed")
                if not existing:
                    occupied = db.execute(
                        """
                        SELECT rule_uid,fingerprint FROM route_registry
                        WHERE itemid=? OR triggerid=?
                    """,
                        (route.itemid, route.triggerid),
                    ).fetchone()
                    if occupied:
                        raise ValueError("Zabbix item already assigned to a route")
                    db.execute(
                        """
                        INSERT INTO route_registry VALUES(?,?,?,?,?)
                    """,
                        (*key, *declared),
                    )
            registered = {
                tuple(row) for row in db.execute("SELECT rule_uid,fingerprint FROM route_registry")
            }
            if registered != set(self.routes):
                raise ValueError("Route retirement requires an explicit migration")

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.database, timeout=10)
        try:
            for attempt in range(100):
                try:
                    db.execute("PRAGMA journal_mode=WAL")
                    break
                except sqlite3.OperationalError as exc:
                    if "locked" not in str(exc).lower() or attempt == 99:
                        raise
                    time.sleep(0.1)
            db.execute("PRAGMA synchronous=FULL")
            with db:
                yield db
        finally:
            db.close()

    def _validated_alert(self, alert):
        if not isinstance(alert, dict) or not isinstance(alert.get("labels"), dict):
            raise ValueError("Invalid Grafana alert")
        labels = alert["labels"]
        fingerprint = alert.get("fingerprint")
        rule_uid = labels.get("nawari_rule_uid")
        if (
            not isinstance(rule_uid, str)
            or not rule_uid
            or len(rule_uid) > 128
            or not isinstance(fingerprint, str)
            or not fingerprint
            or len(fingerprint) > 128
        ):
            raise ValueError("Invalid Grafana rule or fingerprint")
        key = (rule_uid, fingerprint)
        route = self.routes.get(key)
        if route is None:
            raise ValueError("Grafana alert stream is not approved")
        if labels.get("nawari_owner") != route.owner:
            raise ValueError("Grafana alert owner mismatch")
        status = alert.get("status")
        if status not in ("firing", "resolved"):
            raise ValueError("Invalid Grafana alert status")
        start = _timestamp(alert.get("startsAt"))
        end = _timestamp(alert.get("endsAt")) if status == "resolved" else None
        if end is not None and end < start:
            raise ValueError("Recovery predates firing")
        return route, status, start, end

    def ingest(self, payload):
        """Persist each per-alert transition; grouped status is intentionally ignored."""
        if not isinstance(payload, dict) or not isinstance(payload.get("alerts"), list):
            raise ValueError("Invalid Grafana webhook")
        transitions = []
        rejected = []
        for alert in payload["alerts"]:
            try:
                transitions.append(self._validated_alert(alert))
            except ValueError as exc:
                digest = sha256(json.dumps(alert, sort_keys=True, default=str).encode()).hexdigest()
                rejected.append((digest, str(exc)))
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for digest, reason in rejected:
                db.execute(
                    """
                    INSERT INTO rejected_webhook_events
                    (payload_sha256,reason,received_at) VALUES(?,?,?)
                """,
                    (digest, reason, datetime.now(UTC).isoformat()),
                )
            for route, status, start, end in transitions:
                key = (route.rule_uid, route.fingerprint)
                row = db.execute(
                    """
                    SELECT active, started_at, occurrence FROM streams
                    WHERE rule_uid=? AND fingerprint=?
                """,
                    key,
                ).fetchone()
                if status == "firing":
                    if db.execute(
                        """
                        SELECT 1 FROM resolved_tombstones
                        WHERE rule_uid=? AND fingerprint=? AND started_at=?
                    """,
                        (*key, start),
                    ).fetchone():
                        continue
                    if row and start <= row[1]:
                        continue
                    if row and row[0]:
                        db.execute(
                            """
                            INSERT OR IGNORE INTO pending_firings VALUES(?,?,?)
                        """,
                            (*key, start),
                        )
                        continue
                    occurrence = row[2] + 1 if row else 1
                    db.execute(
                        """
                        INSERT INTO streams(rule_uid, fingerprint, active, started_at,
                                            ended_at, occurrence)
                        VALUES(?,?,1,?,NULL,?)
                        ON CONFLICT(rule_uid,fingerprint) DO UPDATE SET
                            active=1, started_at=excluded.started_at,
                            ended_at=NULL, occurrence=excluded.occurrence
                    """,
                        (*key, start, occurrence),
                    )
                    self._enqueue(db, route, occurrence, 1, start)
                else:
                    db.execute(
                        """
                        INSERT OR IGNORE INTO resolved_tombstones
                        VALUES(?,?,?,?)
                    """,
                        (*key, start, end),
                    )
                    if row and row[0] and start == row[1]:
                        self._enqueue(db, route, row[2], 0, end)
                        pending_row = db.execute(
                            """
                            SELECT started_at FROM pending_firings p
                            WHERE p.rule_uid=? AND p.fingerprint=?
                              AND NOT EXISTS (
                                SELECT 1 FROM resolved_tombstones t
                                WHERE t.rule_uid=p.rule_uid
                                  AND t.fingerprint=p.fingerprint
                                  AND t.started_at=p.started_at
                              ) ORDER BY started_at LIMIT 1
                        """,
                            key,
                        ).fetchone()
                        if pending_row:
                            pending = pending_row[0]
                            db.execute(
                                """
                                DELETE FROM pending_firings
                                WHERE rule_uid=? AND fingerprint=? AND started_at=?
                            """,
                                (*key, pending),
                            )
                            occurrence = row[2] + 1
                            db.execute(
                                """
                                UPDATE streams SET active=1, started_at=?, ended_at=NULL,
                                                   occurrence=?
                                WHERE rule_uid=? AND fingerprint=?
                            """,
                                (pending, occurrence, *key),
                            )
                            self._enqueue(db, route, occurrence, 1, pending)
                        else:
                            db.execute(
                                """
                                UPDATE streams SET active=0, ended_at=?
                                WHERE rule_uid=? AND fingerprint=?
                            """,
                                (end, *key),
                            )
                    elif row and row[0] and start > row[1]:
                        db.execute(
                            """
                            DELETE FROM pending_firings
                            WHERE rule_uid=? AND fingerprint=? AND started_at=?
                        """,
                            (*key, start),
                        )
                    elif not row or (not row[0] and start > row[1]):
                        occurrence = row[2] + 1 if row else 1
                        db.execute(
                            """
                            INSERT INTO streams(rule_uid,fingerprint,active,started_at,
                                                ended_at,occurrence)
                            VALUES(?,?,0,?,?,?)
                            ON CONFLICT(rule_uid,fingerprint) DO UPDATE SET
                                active=0, started_at=excluded.started_at,
                                ended_at=excluded.ended_at,
                                occurrence=excluded.occurrence
                        """,
                            (*key, start, end, occurrence),
                        )
        if not transitions and rejected:
            raise ValueError(rejected[0][1])
        return {"accepted": len(transitions), "rejected": len(rejected)}

    @staticmethod
    def _enqueue(db, route, occurrence, value, source_at):
        previous = db.execute(
            """
            SELECT MAX(applied_clock) FROM outbox WHERE itemid=?
        """,
            (route.itemid,),
        ).fetchone()[0]
        applied_clock = max(int(datetime.now(UTC).timestamp()), previous or 0)
        db.execute(
            """
            INSERT INTO outbox(rule_uid,fingerprint,itemid,triggerid,
                               occurrence,value,source_at,applied_clock)
            VALUES(?,?,?,?,?,?,?,?)
        """,
            (
                route.rule_uid,
                route.fingerprint,
                route.itemid,
                route.triggerid,
                occurrence,
                value,
                source_at,
                applied_clock,
            ),
        )

    def drain(self, push, limit=100):
        """Submit in per-stream order, while letting healthy streams proceed."""
        lock_path = str(self.database) + ".drain.lock"
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        lock_mode = os.fstat(fd).st_mode
        if not stat.S_ISREG(lock_mode) or lock_mode & 0o077:
            os.close(fd)
            raise ValueError("Unsafe incident drain lock")
        submitted = 0
        failed_streams = set()
        first_error = None
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            while submitted < limit:
                with self._connect() as db:
                    eligible = db.execute("""
                        SELECT o.id,o.rule_uid,o.fingerprint,o.itemid,o.value,o.applied_clock
                        FROM outbox o
                        WHERE o.submitted_at IS NULL AND NOT EXISTS (
                            SELECT 1 FROM outbox prior
                            WHERE prior.rule_uid=o.rule_uid
                              AND prior.fingerprint=o.fingerprint
                              AND prior.id<o.id AND prior.submitted_at IS NULL
                        ) ORDER BY o.id
                    """).fetchall()
                row = next(
                    (
                        candidate
                        for candidate in eligible
                        if (candidate[1], candidate[2]) not in failed_streams
                    ),
                    None,
                )
                if row is None:
                    break
                try:
                    push(row[3], row[4], row[5], row[0])
                except Exception as exc:
                    failed_streams.add((row[1], row[2]))
                    first_error = first_error or exc
                    continue
                with self._connect() as db:
                    db.execute(
                        "UPDATE outbox SET submitted_at=? WHERE id=?",
                        (datetime.now(UTC).isoformat(), row[0]),
                    )
                submitted += 1
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        if first_error is not None:
            raise first_error
        return submitted


class ZabbixHistoryPusher:
    def __init__(self, api):
        self.api = api

    def __call__(self, itemid, value, applied_clock, transition_id):
        result = self.api.call(
            "history.push",
            [
                {
                    "itemid": itemid,
                    "value": value,
                    "clock": applied_clock,
                    "ns": transition_id % 1_000_000_000,
                }
            ],
        )
        records = result.get("data", [])
        if (
            result.get("response") != "success"
            or len(records) != 1
            or records[0].get("itemid") != itemid
            or records[0].get("error")
        ):
            raise RuntimeError("Zabbix history push was not accepted")
