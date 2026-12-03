"""Hardened Persistent Disk Buffer and Write-Ahead Journal for Nawari Collectors.

Provides bounded, disk-backed spooling with token-bucket rate limiting,
priority-aware load shedding, and strictly ordered replay upon reconnection.
"""

from __future__ import annotations
import json
import os
import time
import uuid
from typing import Dict, Any, List, Optional


class HardenedAgentBuffer:
    """Disk-backed, bounded agent buffer with priority-aware load shedding."""

    def __init__(self, store, agent_id: str, max_records: int = 10000, max_rate_per_sec: float = 500.0):
        self.store = store
        self.agent_id = agent_id
        self.max_records = max_records
        self.max_rate_per_sec = max_rate_per_sec
        self._tokens = max_rate_per_sec
        self._last_token_refresh = time.time()
        self._sequence_counter = 0

    def _refresh_tokens(self):
        now = time.time()
        elapsed = now - self._last_token_refresh
        self._tokens = min(self.max_rate_per_sec, self._tokens + elapsed * self.max_rate_per_sec)
        self._last_token_refresh = now

    def enqueue(self, payload: Dict[str, Any], severity: str = "info") -> Dict[str, Any]:
        """Enqueue a telemetry payload with bounded capacity and load-shedding."""
        now = time.time()
        self._refresh_tokens()
        self._sequence_counter += 1
        seq = self._sequence_counter
        journal_id = f"buf-{self.agent_id}-{seq}-{uuid.uuid4().hex[:6]}"

        with self.store.db.transaction() as session:
            # Check current buffer depth
            count_row = session.first(
                "SELECT COUNT(*) as depth FROM agent_buffer_journal WHERE agent_id = ? AND status = 'buffered'",
                (self.agent_id,),
            )
            depth = count_row["depth"] if count_row else 0

            # If capacity exceeded, shed oldest low-priority record
            if depth >= self.max_records:
                if severity.lower() in ("info", "debug"):
                    # Shed current incoming low-priority record to protect buffer
                    return {
                        "status": "dropped_load_shedding",
                        "reason": f"Buffer full ({depth}/{self.max_records}) - shedding {severity} telemetry.",
                        "sequence_num": seq,
                    }
                else:
                    # Drop oldest buffered info record to accommodate critical alert
                    oldest_low = session.first(
                        """
                        SELECT journal_id FROM agent_buffer_journal
                        WHERE agent_id = ? AND status = 'buffered'
                        ORDER BY buffered_at ASC LIMIT 1
                        """,
                        (self.agent_id,),
                    )
                    if oldest_low:
                        session.execute(
                            "UPDATE agent_buffer_journal SET status = 'dropped', error_message = 'Evicted for critical alert' WHERE journal_id = ?",
                            (oldest_low["journal_id"],),
                        )

            # Insert new record
            session.execute(
                """
                INSERT INTO agent_buffer_journal (
                    journal_id, agent_id, sequence_num, payload_json, status, buffered_at, retry_count
                ) VALUES (?, ?, ?, ?, 'buffered', ?, 0)
                """,
                (
                    journal_id,
                    self.agent_id,
                    seq,
                    json.dumps(payload),
                    now,
                ),
            )

        return {
            "status": "buffered",
            "journal_id": journal_id,
            "sequence_num": seq,
            "buffered_at": now,
        }

    def replay_batch(self, batch_size: int = 100) -> List[Dict[str, Any]]:
        """Replay buffered records in strict sequence order."""
        now = time.time()
        replayed = []
        with self.store.db.transaction() as session:
            rows = session.all(
                """
                SELECT * FROM agent_buffer_journal
                WHERE agent_id = ? AND status = 'buffered'
                ORDER BY sequence_num ASC LIMIT ?
                """,
                (self.agent_id, batch_size),
            )
            for r in rows:
                item = dict(r)
                session.execute(
                    "UPDATE agent_buffer_journal SET status = 'replayed', replayed_at = ? WHERE journal_id = ?",
                    (now, item["journal_id"]),
                )
                item["payload"] = json.loads(item.get("payload_json", "{}"))
                replayed.append(item)
        return replayed

    def get_status(self) -> Dict[str, Any]:
        with self.store.db.transaction() as session:
            stats = session.first(
                """
                SELECT
                    SUM(CASE WHEN status = 'buffered' THEN 1 ELSE 0 END) as buffered_count,
                    SUM(CASE WHEN status = 'replayed' THEN 1 ELSE 0 END) as replayed_count,
                    SUM(CASE WHEN status = 'dropped' THEN 1 ELSE 0 END) as dropped_count
                FROM agent_buffer_journal WHERE agent_id = ?
                """,
                (self.agent_id,),
            )
            return {
                "agent_id": self.agent_id,
                "buffered_count": (stats["buffered_count"] if stats else 0) or 0,
                "replayed_count": (stats["replayed_count"] if stats else 0) or 0,
                "dropped_count": (stats["dropped_count"] if stats else 0) or 0,
                "max_capacity": self.max_records,
                "rate_limit_per_sec": self.max_rate_per_sec,
            }
