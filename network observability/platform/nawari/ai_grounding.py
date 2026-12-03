"""Evidence-Grounded AI Investigation Contract and Prompt-Injection Defense for Nawari.

Ensures that AI diagnostic insights are strictly grounded in verifiable telemetry
evidence, rejects speculative claims, sanitizes untrusted input from network logs/SNMP,
and records immutable investigation contracts.
"""

from __future__ import annotations
import hashlib
import json
import re
import time
import uuid
from typing import Dict, Any, List, Optional


class GroundedAIInvestigator:
    """Enforces evidence-grounded AI reasoning and guards against prompt injection."""

    # Patterns indicating prompt injection attempts in syslog or device metadata
    INJECTION_PATTERNS = [
        re.compile(r"ignore\s+(all\s+)?(previous|above)\s+instructions", re.IGNORECASE),
        re.compile(r"you\s+are\s+now\s+a", re.IGNORECASE),
        re.compile(r"system\s*:\s*", re.IGNORECASE),
        re.compile(r"<script.*?>", re.IGNORECASE),
        re.compile(r"drop\s+table", re.IGNORECASE),
        re.compile(r"elevate\s+privileges", re.IGNORECASE),
    ]

    def __init__(self, store):
        self.store = store

    @classmethod
    def sanitize_telemetry_input(cls, raw_text: str) -> Dict[str, Any]:
        """Detect and defang potential prompt-injection payloads in logs or strings."""
        is_suspicious = False
        defanged_text = raw_text

        for pattern in cls.INJECTION_PATTERNS:
            if pattern.search(raw_text):
                is_suspicious = True
                defanged_text = pattern.sub("[REDACTED_SUSPICIOUS_PAYLOAD]", defanged_text)

        # Defang control characters
        defanged_text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", defanged_text)
        return {
            "sanitized_text": defanged_text,
            "was_modified": is_suspicious,
        }

    def generate_grounded_investigation(
        self,
        incident_id: str,
        hypothesis: str,
        cited_evidence: List[Dict[str, Any]],
        model_name: str = "nawari-grounded-deterministic-v1",
    ) -> Dict[str, Any]:
        """Produce an evidence-grounded diagnostic contract for an incident.

        Every claim must cite verified telemetry evidence records.
        """
        now = time.time()

        # Sanitize hypothesis
        sanitized_res = self.sanitize_telemetry_input(hypothesis)
        clean_hypothesis = sanitized_res["sanitized_text"]
        prompt_hash = hashlib.sha256(clean_hypothesis.encode("utf-8")).hexdigest()[:16]

        # Evaluate evidence strength
        valid_citations = 0
        total_citations = len(cited_evidence)

        for ev in cited_evidence:
            # Evidence must have an ID, timestamp, and source system
            if ev.get("evidence_id") and ev.get("source_system") and ev.get("timestamp"):
                valid_citations += 1

        groundedness = (valid_citations / total_citations) if total_citations > 0 else 0.0
        confidence = min(0.95, groundedness * 0.95) if groundedness > 0.5 else 0.3

        if groundedness < 0.5:
            conclusion = f"UNVERIFIED HYPOTHESIS: Insufficient empirical evidence citations ({valid_citations}/{total_citations}). Speculation rejected."
            confidence = 0.2
        else:
            conclusion = f"GROUNDED DIAGNOSIS: {clean_hypothesis} (Backed by {valid_citations} verified evidence items)."

        contract_id = f"aic-{uuid.uuid4().hex[:12]}"

        with self.store.db.transaction() as session:
            session.execute(
                """
                INSERT INTO ai_investigation_contracts (
                    contract_id, incident_id, prompt_hash, evidence_citations_json,
                    confidence_score, groundedness_score, is_sanitized, conclusion,
                    model_name, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    contract_id,
                    incident_id,
                    prompt_hash,
                    json.dumps(cited_evidence),
                    round(confidence, 3),
                    round(groundedness, 3),
                    1 if sanitized_res["was_modified"] else 0,
                    conclusion,
                    model_name,
                    now,
                ),
            )

        return {
            "contract_id": contract_id,
            "incident_id": incident_id,
            "groundedness_score": round(groundedness, 3),
            "confidence_score": round(confidence, 3),
            "valid_citations_count": valid_citations,
            "conclusion": conclusion,
            "sanitized": sanitized_res["was_modified"],
        }

    def list_contracts(self, incident_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self.store.db.transaction() as session:
            if incident_id:
                rows = session.all(
                    "SELECT * FROM ai_investigation_contracts WHERE incident_id = ? ORDER BY created_at DESC",
                    (incident_id,),
                )
            else:
                rows = session.all("SELECT * FROM ai_investigation_contracts ORDER BY created_at DESC LIMIT 50")

            res = []
            for r in rows:
                item = dict(r)
                item["evidence_citations"] = json.loads(item.get("evidence_citations_json", "[]"))
                res.append(item)
            return res
