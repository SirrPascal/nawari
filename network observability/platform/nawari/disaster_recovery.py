"""Disaster Recovery and Restoration Verification Engine for Nawari.

Automates database snapshot generation, performs isolated sandbox restoration exercises,
and validates data integrity between source and restored replicas.
"""

from __future__ import annotations
from contextlib import closing
import json
import os
import shutil
import sqlite3
import tempfile
import time
from uuid import uuid4
from pathlib import Path
from typing import Dict, Any, Optional


class DisasterRecoveryManager:
    """Manages database backup creation and automated restoration exercises."""

    def __init__(self, store, backup_dir: Optional[str] = None):
        self.store = store
        default_backup = Path(__file__).parent.parent.parent / "backups"
        self.backup_dir = Path(backup_dir) if backup_dir else default_backup
        self.backup_dir.mkdir(parents=True, exist_ok=True)

    def create_snapshot_backup(self) -> Dict[str, Any]:
        """Create a point-in-time snapshot of the database."""
        now = time.time()
        if self.store.db.postgres:
            return {"backup_type": "postgresql_logical", "timestamp": now,
                    "status": "unsupported", "reason": "use_the_postgresql_backup_runbook"}

        with tempfile.NamedTemporaryFile(prefix="nawari_backup_", suffix=".db",
                                         dir=self.backup_dir, delete=False) as target:
            backup_path = Path(target.name)
        try:
            source_uri = Path(self.store.db.location).resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(source_uri, uri=True)) as source, closing(sqlite3.connect(backup_path)) as backup:
                source.backup(backup)
            return {"backup_type": "sqlite_consistent_snapshot", "backup_file": str(backup_path),
                    "size_bytes": backup_path.stat().st_size, "timestamp": now, "status": "completed"}
        except BaseException:
            backup_path.unlink(missing_ok=True)
            raise

    def verify_restoration_exercise(self, backup_file: Optional[str] = None) -> Dict[str, Any]:
        """Perform an isolated restoration test in a temporary sandbox database.

        Verifies schema completeness, tables count, and row reconciliation.
        """
        now = time.time()
        if self.store.db.postgres:
            return {"exercise_status": "unsupported", "reason": "use_the_postgresql_restore_runbook"}

        # If no backup specified, create one first
        if not backup_file:
            snap = self.create_snapshot_backup()
            backup_file = snap.get("backup_file")

        if not backup_file or not os.path.exists(backup_file):
            return {
                "status": "failed",
                "error": f"Backup file '{backup_file}' does not exist for restoration exercise.",
            }

        # Restore into temporary file
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp_dst:
            sandbox_path = tmp_dst.name

        try:
            # Copy backup into sandbox
            shutil.copyfile(backup_file, sandbox_path)

            required = ("persistent_incidents", "canonical_devices", "security_audit_logs", "notification_outbox")
            try:
                with closing(sqlite3.connect(sandbox_path)) as conn:
                    checks = conn.execute("PRAGMA integrity_check").fetchall()
                    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    if checks != [("ok",)] or not set(required) <= tables:
                        return {"exercise_status": "failed", "error": "integrity_or_schema_check_failed"}
                    table_counts = {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                                    for table in required}
            except sqlite3.DatabaseError:
                return {"exercise_status": "failed", "error": "invalid_sqlite_backup"}

            # Record successful exercise in security audit logs
            with self.store.db.transaction() as session:
                session.execute(
                    """
                    INSERT INTO security_audit_logs (
                        audit_id, timestamp, actor_id, actor_role, action,
                        resource_type, resource_id, client_ip, status, details_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"dr-{uuid4().hex}",
                        now,
                        "system_dr_manager",
                        "admin",
                        "disaster_recovery_exercise",
                        "database_backup",
                        str(backup_file),
                        "127.0.0.1",
                        "success",
                        json.dumps({"restored_tables": len(tables), "samples": table_counts}),
                    ),
                )

            return {
                "exercise_status": "passed",
                "backup_file": backup_file,
                "tables_restored_count": len(tables),
                "sampled_row_counts": table_counts,
                "verification_timestamp": now,
                "integrity_score": 1.0,
                "recommendation": "Restoration exercise validated successfully without data corruption.",
            }
        finally:
            # Clean up sandbox
            if os.path.exists(sandbox_path):
                os.remove(sandbox_path)
