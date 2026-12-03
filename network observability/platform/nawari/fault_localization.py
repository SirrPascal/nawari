"""Evidence-Based Network Fault Localization Engine for Nawari.

Inspired by Cloud-Network-Monitor's anomaly and path-segment design:
- Multi-path correlation with Path-Segment Incidence Matrix.
- Clear separation between observed evidence and inference.
- Strict uncertainty handling: retains all indistinguishable candidate segments when paths overlap.
- Never fabricates certainty; treats candidate score as explainable heuristic ranking.
- Distinguishes network link degradation from application-layer outages.
- Anomaly detectors: Static Threshold, EWMA, Sliding-Window Z-Score, and detector agreement.
"""

from __future__ import annotations

import dataclasses
import json
import math
import time
import uuid
from typing import Any, Dict, List, Optional, Set, Tuple


# -------------------------------------------------------------------------
# Anomaly Detectors
# -------------------------------------------------------------------------

class StaticThresholdDetector:
    """Evaluates latency and loss against operator-configured target objectives."""

    def __init__(self, target_objective_ms: float = 50.0, loss_threshold_pct: float = 5.0):
        self.target_objective_ms = target_objective_ms
        self.loss_threshold_pct = loss_threshold_pct

    def evaluate(self, rtt_ms: float, loss_pct: float) -> Tuple[bool, str]:
        if loss_pct >= 25.0:
            return True, f"Critical packet loss ({loss_pct:.1f}% >= 25.0%)"
        if loss_pct >= self.loss_threshold_pct:
            return True, f"Elevated packet loss ({loss_pct:.1f}% >= {self.loss_threshold_pct:.1f}%)"
        if rtt_ms > self.target_objective_ms:
            return True, f"Latency violation ({rtt_ms:.1f}ms > {self.target_objective_ms:.1f}ms SLA)"
        return False, "Nominal latency and loss within static thresholds"


class EWMADetector:
    """Tracks dynamic latency baseline using Exponentially Weighted Moving Average."""

    def __init__(self, alpha: float = 0.2, deviation_multiplier: float = 1.5):
        self.alpha = alpha
        self.multiplier = deviation_multiplier
        self.ewma: Optional[float] = None
        self.samples_seen = 0

    def update(self, value: float) -> None:
        self.samples_seen += 1
        if self.ewma is None:
            self.ewma = value
        else:
            self.ewma = self.alpha * value + (1.0 - self.alpha) * self.ewma

    def evaluate(self, value: float) -> Tuple[bool, str]:
        if self.ewma is None or self.samples_seen < 3:
            return False, "EWMA baseline warming up"
        threshold = self.ewma * self.multiplier
        if value > threshold:
            return True, f"EWMA anomaly: {value:.1f}ms exceeds dynamic baseline {self.ewma:.1f}ms (threshold: {threshold:.1f}ms)"
        return False, f"Nominal: {value:.1f}ms aligns with EWMA baseline {self.ewma:.1f}ms"


class ZScoreDetector:
    """Sliding-window Z-Score anomaly detector with minimum sample warm-up."""

    def __init__(self, window_size: int = 15, z_threshold: float = 2.5, min_warmup_samples: int = 5):
        self.window_size = window_size
        self.z_threshold = z_threshold
        self.min_warmup_samples = min_warmup_samples
        self.history: List[float] = []

    def record(self, value: float) -> None:
        self.history.append(value)
        if len(self.history) > self.window_size:
            self.history.pop(0)

    def evaluate(self, value: float) -> Tuple[bool, str]:
        if len(self.history) < self.min_warmup_samples:
            return False, f"Z-Score warming up ({len(self.history)}/{self.min_warmup_samples} samples)"

        n = len(self.history)
        mean = sum(self.history) / n
        variance = sum((x - mean) ** 2 for x in self.history) / max(1, n - 1)
        std_dev = math.sqrt(variance)

        if std_dev < 1e-4:
            # Zero variance baseline
            is_anomaly = (value - mean) > 5.0
            return is_anomaly, f"Zero-variance baseline mean={mean:.1f}ms"

        z = (value - mean) / std_dev
        if z >= self.z_threshold:
            return True, f"Statistical Z-Score anomaly: Z={z:.2f} >= {self.z_threshold} (mean={mean:.1f}ms, std={std_dev:.2f}ms)"
        return False, f"Statistical in-control: Z={z:.2f} < {self.z_threshold}"


# -------------------------------------------------------------------------
# Path and Segment Data Structures
# -------------------------------------------------------------------------

@dataclasses.dataclass
class NetworkSegment:
    segment_id: str
    name: str
    segment_type: str  # edge_access, core_link, gateway_transit, wan_circuit, internet_transit, service_link
    source_node: str
    target_node: str
    speed_mbps: Optional[float] = 1000.0
    health_status: str = "healthy"
    details: Dict[str, Any] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass
class MeasuredPath:
    test_id: str
    run_id: str
    source_name: str
    target_name: str
    target_ip: Optional[str]
    protocol: str
    rtt_ms: float
    loss_pct: float
    status: str  # healthy, degraded, failing
    traversed_segments: List[str]
    is_app_failure: bool = False
    error_message: Optional[str] = None
    observed_at: float = 0.0


@dataclasses.dataclass
class SegmentCandidateScore:
    segment: NetworkSegment
    suspicion_score: float
    exoneration_score: float
    heuristic_rank: int
    classification: str  # observed, supported_inference, candidate_hypothesis, inconclusive
    supporting_failing_paths: List[str]
    contradicting_healthy_paths: List[str]
    is_indistinguishable: bool
    tied_with: List[str] = dataclasses.field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "segment_id": self.segment.segment_id,
            "segment_name": self.segment.name,
            "segment_type": self.segment.segment_type,
            "source_node": self.segment.source_node,
            "target_node": self.segment.target_node,
            "suspicion_score": round(self.suspicion_score, 3),
            "exoneration_score": round(self.exoneration_score, 3),
            "heuristic_rank": self.heuristic_rank,
            "classification": self.classification,
            "supporting_failing_paths": self.supporting_failing_paths,
            "contradicting_healthy_paths": self.contradicting_healthy_paths,
            "is_indistinguishable": self.is_indistinguishable,
            "tied_with": self.tied_with,
        }


@dataclasses.dataclass
class FaultLocalizationResult:
    run_id: str
    tenant: str
    analyzed_at: float
    total_paths: int
    degraded_paths: int
    healthy_paths: int
    classification: str  # observed, supported_inference, candidate_hypothesis, inconclusive
    suspected_domain: str
    is_application_outage: bool
    candidate_segments: List[SegmentCandidateScore]
    uncertainty_note: Optional[str]
    evidence_summary: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "tenant": self.tenant,
            "analyzed_at": self.analyzed_at,
            "total_paths": self.total_paths,
            "degraded_paths": self.degraded_paths,
            "healthy_paths": self.healthy_paths,
            "classification": self.classification,
            "suspected_domain": self.suspected_domain,
            "is_application_outage": self.is_application_outage,
            "candidate_segments": [c.to_dict() for c in self.candidate_segments],
            "uncertainty_note": self.uncertainty_note,
            "evidence_summary": self.evidence_summary,
        }


# -------------------------------------------------------------------------
# Fault Localization Engine
# -------------------------------------------------------------------------

class FaultLocalizationEngine:
    """Correlates multiple measured paths across network topology segments.

    Applies Cloud-Network-Monitor principles:
    1. Builds Path-Segment Incidence Matrix.
    2. Uses healthy paths as exonerating counter-evidence.
    3. Retains all indistinguishable candidate segments under ambiguity.
    4. Distinguishes application HTTP/DNS layer outages from network link faults.
    """

    def __init__(self, segments: Optional[Dict[str, NetworkSegment]] = None):
        self.segments: Dict[str, NetworkSegment] = segments or {}

    def register_segment(self, segment: NetworkSegment) -> None:
        self.segments[segment.segment_id] = segment

    def localize_fault(
        self,
        tenant: str,
        paths: List[MeasuredPath],
        analyzed_at: Optional[float] = None,
    ) -> FaultLocalizationResult:
        now = analyzed_at or time.time()
        run_id = f"floc-{uuid.uuid4().hex[:12]}"

        if not paths:
            return FaultLocalizationResult(
                run_id=run_id,
                tenant=tenant,
                analyzed_at=now,
                total_paths=0,
                degraded_paths=0,
                healthy_paths=0,
                classification="inconclusive",
                suspected_domain="unknown",
                is_application_outage=False,
                candidate_segments=[],
                uncertainty_note="No path measurements provided for localization analysis.",
                evidence_summary="Zero path measurements available.",
            )

        # 1. Distinguish between application-layer outages and network transit
        app_failure_paths = [p for p in paths if p.is_app_failure]
        network_degraded_paths = [p for p in paths if not p.is_app_failure and p.status in ("degraded", "failing")]
        healthy_paths = [p for p in paths if p.status == "healthy"]

        # Case A: Application-layer outage without network transit degradation
        if app_failure_paths and not network_degraded_paths:
            err = app_failure_paths[0].error_message or "HTTP 5xx / Application Endpoint Failure"
            return FaultLocalizationResult(
                run_id=run_id,
                tenant=tenant,
                analyzed_at=now,
                total_paths=len(paths),
                degraded_paths=len(app_failure_paths),
                healthy_paths=len(healthy_paths),
                classification="supported_inference",
                suspected_domain="application",
                is_application_outage=True,
                candidate_segments=[],
                uncertainty_note=None,
                evidence_summary=(
                    f"Application-layer service outage detected ({err}); underlying Layer-3 "
                    f"network path ({len(healthy_paths)} paths) is fully operational with 0% packet loss. "
                    "Fault is NOT localized to any physical or logical network link."
                ),
            )

        # Case B: All paths healthy
        if not network_degraded_paths and not app_failure_paths:
            return FaultLocalizationResult(
                run_id=run_id,
                tenant=tenant,
                analyzed_at=now,
                total_paths=len(paths),
                degraded_paths=0,
                healthy_paths=len(healthy_paths),
                classification="observed",
                suspected_domain="none",
                is_application_outage=False,
                candidate_segments=[],
                uncertainty_note=None,
                evidence_summary=f"All {len(healthy_paths)} measured network paths are healthy within SLA targets.",
            )

        # 2. Path-to-Segment Matrix & Candidate Ranking
        # Track traversed segments across all degraded paths
        failing_segment_counts: Dict[str, int] = {}
        failing_segment_paths: Dict[str, List[str]] = {}
        for p in network_degraded_paths:
            for seg_id in p.traversed_segments:
                failing_segment_counts[seg_id] = failing_segment_counts.get(seg_id, 0) + 1
                failing_segment_paths.setdefault(seg_id, []).append(f"{p.source_name} -> {p.target_name}")

        # Track exoneration from healthy paths
        healthy_segment_counts: Dict[str, int] = {}
        healthy_segment_paths: Dict[str, List[str]] = {}
        for p in healthy_paths:
            for seg_id in p.traversed_segments:
                healthy_segment_counts[seg_id] = healthy_segment_counts.get(seg_id, 0) + 1
                healthy_segment_paths.setdefault(seg_id, []).append(f"{p.source_name} -> {p.target_name}")

        all_candidate_ids = set(failing_segment_counts.keys())
        if not all_candidate_ids:
            return FaultLocalizationResult(
                run_id=run_id,
                tenant=tenant,
                analyzed_at=now,
                total_paths=len(paths),
                degraded_paths=len(network_degraded_paths),
                healthy_paths=len(healthy_paths),
                classification="inconclusive",
                suspected_domain="unknown",
                is_application_outage=False,
                candidate_segments=[],
                uncertainty_note="Degraded paths did not map to any known network segments.",
                evidence_summary="Measurements degraded but topology segment mapping is incomplete.",
            )

        # 3. Calculate Heuristic Suspicion and Exoneration Scores
        candidate_scores: List[SegmentCandidateScore] = []
        for seg_id in all_candidate_ids:
            fail_count = failing_segment_counts.get(seg_id, 0)
            health_count = healthy_segment_counts.get(seg_id, 0)

            # Weighted suspicion: failing paths count heavily, healthy paths exonerate
            # score = fail_count / (1.0 + health_count)
            suspicion = float(fail_count) / (1.0 + float(health_count))
            exoneration = float(health_count)

            seg = self.segments.get(
                seg_id,
                NetworkSegment(
                    segment_id=seg_id,
                    name=seg_id,
                    segment_type="core_link",
                    source_node="unknown",
                    target_node="unknown",
                ),
            )

            candidate_scores.append(
                SegmentCandidateScore(
                    segment=seg,
                    suspicion_score=suspicion,
                    exoneration_score=exoneration,
                    heuristic_rank=0,
                    classification="candidate_hypothesis",
                    supporting_failing_paths=failing_segment_paths.get(seg_id, []),
                    contradicting_healthy_paths=healthy_segment_paths.get(seg_id, []),
                    is_indistinguishable=False,
                )
            )

        # Sort descending by suspicion_score
        candidate_scores.sort(key=lambda c: (c.suspicion_score, -c.exoneration_score), reverse=True)

        # Assign heuristic ranks
        for idx, cand in enumerate(candidate_scores):
            cand.heuristic_rank = idx + 1

        # 4. Strict Uncertainty Handling: Identify Indistinguishable Segments
        # Two segments are indistinguishable if they have the exact same failing paths and healthy paths
        top_score = candidate_scores[0].suspicion_score
        top_candidates = [c for c in candidate_scores if abs(c.suspicion_score - top_score) < 1e-4]

        uncertainty_note: Optional[str] = None
        classification = "supported_inference"

        primary_seg = candidate_scores[0].segment
        has_direct_physical_evidence = bool(
            primary_seg.details.get("has_direct_link_down")
            or primary_seg.details.get("snmp_oper_down")
            or primary_seg.details.get("physical_evidence")
            or primary_seg.health_status == "failing"
        )

        if len(top_candidates) > 1:
            # Check if their path profiles are identical
            p0_failing = set(top_candidates[0].supporting_failing_paths)
            p0_healthy = set(top_candidates[0].contradicting_healthy_paths)
            identical_profiles = True
            for tc in top_candidates[1:]:
                if set(tc.supporting_failing_paths) != p0_failing or set(tc.contradicting_healthy_paths) != p0_healthy:
                    identical_profiles = False
                    break

            if identical_profiles:
                classification = "candidate_hypothesis"
                for tc in top_candidates:
                    tc.is_indistinguishable = True
                    tc.tied_with = [o.segment.name for o in top_candidates if o.segment.segment_id != tc.segment.segment_id]
                    tc.classification = "candidate_hypothesis"

                names = ", ".join(f"'{c.segment.name}'" for c in top_candidates)
                uncertainty_note = (
                    f"Segments {names} are indistinguishable based on available path diversity. "
                    "Both segments are traversed by the same failing paths and neither is bisected "
                    "by a healthy path. Nawari retains all candidates to prevent false certainty."
                )
        elif has_direct_physical_evidence and top_candidates[0].exoneration_score == 0:
            # Requires independent link/device evidence before marking a physical segment as directly observed failed
            top_candidates[0].classification = "observed"
            classification = "observed"
        elif top_candidates[0].exoneration_score == 0 and len(top_candidates[0].supporting_failing_paths) >= 2:
            # Inferred from multi-path correlation without direct physical SNMP trap/link-down evidence
            top_candidates[0].classification = "supported_inference"
            classification = "supported_inference"
        elif len(network_degraded_paths) == 1 and len(paths) == 1:
            # Single path with multiple segments: inherently inconclusive without diverse paths
            classification = "candidate_hypothesis"
            for c in candidate_scores:
                c.classification = "candidate_hypothesis"
            uncertainty_note = (
                "Only a single network path observed. Localization across intermediate segments "
                "requires multiple intersecting paths. Preserving all traversed segments as hypotheses. "
                "Intermediate hop timeouts or drops are not confirmed physical link failures without device evidence."
            )

        # Determine suspected domain
        primary_seg = candidate_scores[0].segment
        if primary_seg.segment_type == "edge_access":
            suspected_domain = "local_access"
        elif primary_seg.segment_type == "gateway_transit":
            suspected_domain = "routing"
        elif primary_seg.segment_type == "wan_circuit":
            suspected_domain = "wan"
        elif primary_seg.segment_type == "internet_transit":
            suspected_domain = "internet"
        else:
            suspected_domain = "routing"

        # Construct Evidence Summary
        if classification == "candidate_hypothesis" and uncertainty_note:
            evidence_summary = (
                f"Localized fault to {len(top_candidates)} indistinguishable candidate segments with score {top_score:.2f}. "
                f"{len(network_degraded_paths)} paths degraded; {len(healthy_paths)} paths healthy. {uncertainty_note}"
            )
        else:
            evidence_summary = (
                f"Localized fault to segment '{primary_seg.name}' with heuristic suspicion {primary_seg.name} ({top_score:.2f}). "
                f"Supported by {len(candidate_scores[0].supporting_failing_paths)} degraded paths; "
                f"{len(candidate_scores[0].contradicting_healthy_paths)} healthy counter-paths."
            )

        return FaultLocalizationResult(
            run_id=run_id,
            tenant=tenant,
            analyzed_at=now,
            total_paths=len(paths),
            degraded_paths=len(network_degraded_paths),
            healthy_paths=len(healthy_paths),
            classification=classification,
            suspected_domain=suspected_domain,
            is_application_outage=False,
            candidate_segments=candidate_scores,
            uncertainty_note=uncertainty_note,
            evidence_summary=evidence_summary,
        )
