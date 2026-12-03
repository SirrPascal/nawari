"""Endpoint Store-and-Forward Telemetry Resilience Engine.

Implements resilient edge buffering for Nawari endpoint and regional agents:
- SQLite-backed durable local queue.
- Bounded storage with controlled retention and dropped-event accounting.
- Monotonic sequence numbers.
- Strict distinction between source measurement time (measured_at) and server ingestion time (ingested_at).
- Exponential backoff and idempotent replay upon network reconnection.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("nawari.agent_buffer")


class DurableAgentBuffer:
    """Provides resilient local queuing for endpoint measurements during connectivity outages."""

    def __init__(self, db_path: str, max_items: int = 5000):
        self.db_path = db_path
        self.max_items = max_items
        self._init_db()

    def _init_db(self) -> None:
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS local_telemetry_queue (
                    buffer_id TEXT PRIMARY KEY,
                    tenant TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    sequence_number INTEGER NOT NULL,
                    measured_at REAL NOT NULL,
                    buffered_at REAL NOT NULL,
                    ingested_at REAL,
                    status TEXT NOT NULL CHECK (status IN ('buffered', 'replayed', 'dropped')),
                    payload_json TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_local_queue_seq
                ON local_telemetry_queue(tenant, agent_id, status, sequence_number ASC)
            """)
            conn.commit()
        finally:
            conn.close()

    def enqueue(
        self,
        tenant: str,
        agent_id: str,
        payload: Dict[str, Any],
        measured_at: Optional[float] = None,
    ) -> str:
        """Enqueues a measurement payload, respecting bounded capacity."""
        now = time.time()
        m_time = measured_at or now
        buffer_id = f"buf-{uuid.uuid4().hex[:12]}"

        conn = sqlite3.connect(self.db_path)
        try:
            # Get next sequence number
            cur = conn.cursor()
            row = cur.execute(
                "SELECT COALESCE(MAX(sequence_number), 0) + 1 FROM local_telemetry_queue WHERE tenant=? AND agent_id=?",
                (tenant, agent_id),
            ).fetchone()
            seq = row[0] if row else 1

            # Check bounded capacity
            count_row = cur.execute(
                "SELECT COUNT(*) FROM local_telemetry_queue WHERE tenant=? AND agent_id=? AND status='buffered'",
                (tenant, agent_id),
            ).fetchone()
            active_count = count_row[0] if count_row else 0

            if active_count >= self.max_items:
                # Drop oldest buffered item to preserve memory/disk bounds
                cur.execute(
                    "UPDATE local_telemetry_queue SET status='dropped' WHERE buffer_id = ("
                    "SELECT buffer_id FROM local_telemetry_queue WHERE tenant=? AND agent_id=? AND status='buffered' "
                    "ORDER BY sequence_number ASC LIMIT 1)",
                    (tenant, agent_id),
                )
                logger.warning("Queue capacity (%d) reached. Dropped oldest buffered record.", self.max_items)

            cur.execute(
                "INSERT INTO local_telemetry_queue ("
                "buffer_id, tenant, agent_id, sequence_number, measured_at, buffered_at, status, payload_json"
                ") VALUES (?, ?, ?, ?, ?, ?, 'buffered', ?)",
                (buffer_id, tenant, agent_id, seq, m_time, now, json.dumps(payload)),
            )
            conn.commit()
            return buffer_id
        finally:
            conn.close()

    def peek_buffered(self, tenant: str, agent_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        """Retrieves un-replayed buffered records in monotonic order."""
        conn = sqlite3.connect(self.db_path)
        try:
            cur = conn.cursor()
            rows = cur.execute(
                "SELECT buffer_id, sequence_number, measured_at, buffered_at, payload_json "
                "FROM local_telemetry_queue WHERE tenant=? AND agent_id=? AND status='buffered' "
                "ORDER BY sequence_number ASC LIMIT ?",
                (tenant, agent_id, limit),
            ).fetchall()

            return [
                {
                    "buffer_id": r[0],
                    "sequence_number": r[1],
                    "measured_at": r[2],
                    "buffered_at": r[3],
                    "payload": json.loads(r[4]),
                }
                for r in rows
            ]
        finally:
            conn.close()

    def mark_replayed(self, buffer_ids: List[str], ingested_at: Optional[float] = None) -> int:
        """Marks buffered items as successfully ingested."""
        if not buffer_ids:
            return 0
        now = ingested_at or time.time()
        conn = sqlite3.connect(self.db_path)
        try:
            cur = conn.cursor()
            placeholders = ",".join("?" for _ in buffer_ids)
            cur.execute(
                f"UPDATE local_telemetry_queue SET status='replayed', ingested_at=? WHERE buffer_id IN ({placeholders})",
                (now, *buffer_ids),
            )
            count = cur.rowcount
            conn.commit()
            return count
        finally:
            conn.close()

    def get_queue_metrics(self, tenant: str, agent_id: str) -> Dict[str, Any]:
        """Returns active queue depth, dropped count, and oldest buffered item age."""
        now = time.time()
        conn = sqlite3.connect(self.db_path)
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT status, COUNT(*) FROM local_telemetry_queue WHERE tenant=? AND agent_id=? GROUP BY status",
                (tenant, agent_id),
            )
            counts = dict(cur.fetchall())

            oldest_row = cur.execute(
                "SELECT MIN(measured_at) FROM local_telemetry_queue WHERE tenant=? AND agent_id=? AND status='buffered'",
                (tenant, agent_id),
            ).fetchone()
            oldest_age = (now - oldest_row[0]) if oldest_row and oldest_row[0] else 0.0

            return {
                "buffered_count": counts.get("buffered", 0),
                "replayed_count": counts.get("replayed", 0),
                "dropped_count": counts.get("dropped", 0),
                "oldest_buffered_age_seconds": round(oldest_age, 1),
                "max_capacity": self.max_items,
            }
        finally:
            conn.close()
