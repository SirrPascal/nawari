"""Immutable Security Audit Logger for Nawari.

Records all authentication events, administrative actions, policy edits,
outbox dispatches, and emergency override operations.
"""

from __future__ import annotations
import json
import time
import uuid
from typing import Dict, Any, List, Optional


class SecurityAuditLogger:
    """Records audit logs in an immutable, append-only database table."""

    def __init__(self, store):
        self.store = store

    def log_event(
        self,
        actor_id: str,
        actor_role: str,
        action: str,
        resource_type: str,
        status: str,
        resource_id: Optional[str] = None,
        client_ip: str = "127.0.0.1",
        details: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Append an immutable audit entry."""
        audit_id = f"aud-{uuid.uuid4().hex[:12]}"
        now = time.time()
        det_json = json.dumps(details or {})

        valid_statuses = {"success", "denied", "failed"}
        stat = status.lower() if status.lower() in valid_statuses else "failed"

        with self.store.db.transaction() as session:
            session.execute(
                """
                INSERT INTO security_audit_logs (
                    audit_id, timestamp, actor_id, actor_role, action,
                    resource_type, resource_id, client_ip, status, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    now,
                    actor_id,
                    actor_role,
                    action,
                    resource_type,
                    resource_id,
                    client_ip,
                    stat,
                    det_json,
                ),
            )
        return audit_id

    def list_logs(self, limit: int = 100, actor_id: Optional[str] = None, action: Optional[str] = None) -> List[Dict[str, Any]]:
        with self.store.db.transaction() as session:
            query = "SELECT * FROM security_audit_logs WHERE 1=1"
            params = []
            if actor_id:
                query += " AND actor_id = ?"
                params.append(actor_id)
            if action:
                query += " AND action = ?"
                params.append(action)
            query += " ORDER BY timestamp DESC LIMIT ?"
            params.append(limit)

            rows = session.all(query, tuple(params))
            res = []
            for r in rows:
                item = dict(r)
                item["details"] = json.loads(item.get("details_json", "{}"))
                res.append(item)
            return res
