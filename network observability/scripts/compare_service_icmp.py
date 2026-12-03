"""Pure conversion helper for comparison of externally collected timings."""

def curl_phases(dns, connected, tls_ready, first_byte, total):
    """Convert cumulative curl seconds to durations; never execute a request."""
    return {"dns_ms": 1000 * dns, "tcp_ms": 1000 * (connected - dns),
            "tls_ms": 1000 * (tls_ready - connected), "https_ttfb_ms": 1000 * (first_byte - tls_ready),
            "https_total_ms": 1000 * total}

if __name__ == "__main__":
    raise SystemExit("Use Zabbix item history. Nawari no longer executes comparison probes.")
