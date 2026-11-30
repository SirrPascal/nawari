"""Interpret persisted synthetic results using their measurement provenance."""


def result_fields(raw):
    protocol = str(raw.get("protocol", "")).upper()
    if raw.get("measurement_type") == "icmp_echo":
        return {"rtt_ms": raw.get("icmp_rtt_ms"), "packet_loss_pct": raw.get("icmp_loss_pct"),
                "latency_ms": raw.get("icmp_rtt_ms"), "latency_label": "ICMP echo RTT"}
    if raw.get("kind") == "udp":
        return {"rtt_ms": raw.get("udp_rtt_ms"),
                "packet_loss_pct": raw.get("packet_loss_pct") if "udp_samples" in raw else None,
                "latency_ms": raw.get("udp_rtt_ms"), "latency_label": "UDP echo RTT"}
    if raw.get("destination_reached") is True and raw.get("resolved_target_ip"):
        return {"rtt_ms": raw.get("rtt_ms"), "packet_loss_pct": None,
                "latency_ms": raw.get("rtt_ms"), "latency_label": "Traceroute destination RTT"}
    # Older TCP runs used RTT names even though each sample timed connect().
    if protocol == "TCP" and raw.get("avg_rtt_ms") is not None and raw.get("tcp_connect_ms") is None:
        return {"rtt_ms": None, "packet_loss_pct": None, "latency_ms": raw["avg_rtt_ms"], "latency_label": "TCP connect time"}
    web_label = "HTTP response time" if raw.get("http_scheme") == "http" else "HTTPS response time"
    phases = {
        "http": (("http_total_ms", web_label), ("total_ms", "HTTP response time")),
        "browser": (("functional_duration_ms", "Browser journey"), ("page_load_ms", "Browser navigation")),
        "voice": (("post_dial_delay_ms", "SIP post-dial delay"),),
        "dns": (("dns_lookup_ms", "DNS resolution time"),),
        "tcp": (("tcp_connect_ms", "TCP connect time"),),
        "tls": (("tls_handshake_ms", "TLS handshake time"),),
    }
    phase_metrics = phases.get(raw.get("kind"))
    if phase_metrics is None:
        phase_metrics = tuple(phase for choices in phases.values() for phase in choices)
    if raw.get("http_status") == 0 and "total_ms" in raw:
        return {"rtt_ms": None, "packet_loss_pct": None, "latency_ms": None, "latency_label": "HTTP response time"}
    value, label = next(((raw[key], label) for key, label in phase_metrics if raw.get(key) is not None),
                        (None, phase_metrics[0][1] if raw.get("kind") in phases else "Duration"))
    return {"rtt_ms": None, "packet_loss_pct": None, "latency_ms": value, "latency_label": label}
