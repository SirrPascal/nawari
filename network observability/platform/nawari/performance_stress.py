"""Performance and Stress-Testing Harness for Nawari Telemetry Pipeline.

Executes controlled, isolated synthetic bursts to measure ingestion throughput,
calculate P50/P95/P99 latency percentiles, and verify queue stability under enterprise load.
"""

from __future__ import annotations
import statistics
import time
from typing import Dict, Any, List


class PerformanceStressHarness:
    """Simulates high-velocity telemetry bursts against the ingestion pipeline."""

    def __init__(self, normalizer, buffer_manager):
        self.normalizer = normalizer
        self.buffer_manager = buffer_manager

    def run_burst_test(self, event_count: int = 1000, domain: str = "network") -> Dict[str, Any]:
        """Execute a controlled high-throughput synthetic burst and compute latency percentiles."""
        start_wall = time.time()
        latencies_ms: List[float] = []
        dropped_count = 0
        success_count = 0

        for i in range(event_count):
            t0 = time.perf_counter()
            res = self.normalizer.normalize_and_ingest(
                source_system="synthetic_stress_probe",
                source_id=f"probe-{i % 10}",
                entity_id=f"switch-core-{(i % 5) + 1}",
                domain=domain,
                severity="info" if i % 20 != 0 else "critical",
                event_type="interface_metric_sample",
                message=f"Interface GigabitEthernet1/0/{i % 48} OctetsIn={1000000 + i * 250}",
                attributes={"burst_index": i, "traffic_bps": 1000000 + i * 250},
            )
            t1 = time.perf_counter()
            latencies_ms.append((t1 - t0) * 1000.0)

            if res.get("status") == "ingested":
                success_count += 1
            else:
                dropped_count += 1

        total_wall_sec = time.time() - start_wall
        throughput_eps = round(event_count / total_wall_sec, 1) if total_wall_sec > 0 else event_count

        latencies_sorted = sorted(latencies_ms)
        p50 = latencies_sorted[int(len(latencies_sorted) * 0.50)]
        p95 = latencies_sorted[int(len(latencies_sorted) * 0.95)]
        p99 = latencies_sorted[int(len(latencies_sorted) * 0.99)]

        return {
            "total_events": event_count,
            "success_count": success_count,
            "dropped_count": dropped_count,
            "duration_seconds": round(total_wall_sec, 3),
            "throughput_events_per_sec": throughput_eps,
            "latency_p50_ms": round(p50, 3),
            "latency_p95_ms": round(p95, 3),
            "latency_p99_ms": round(p99, 3),
            "mean_latency_ms": round(statistics.mean(latencies_ms), 3),
            "max_latency_ms": round(max(latencies_ms), 3),
            "stability_status": "stable" if throughput_eps >= 100 else "degraded",
        }
