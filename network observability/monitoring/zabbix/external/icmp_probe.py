"""Run OS ICMP echo against an already validated numeric destination."""

import ipaddress
import os
import re
import shutil
import signal
import subprocess
import sys
import socket

COUNTS = re.compile(r"(\d+) packets transmitted,\s*(\d+) (?:packets )?received")
REPLY = re.compile(r"icmp_seq[= ](\d+).*?time([=<])([0-9.]+)\s*ms")


def parse_echo(output, destination):
    result = {"measurement_type": "icmp_echo", "resolved_ip": str(destination)}
    counts = COUNTS.search(output)
    if not counts:
        return {**result, "success": False, "status": "error", "error": "icmp_unavailable"}
    sent, received = map(int, counts.groups())
    if not sent or received > sent:
        return {**result, "success": False, "status": "error", "error": "invalid_icmp_counts"}
    # Duplicate replies do not count as another sample. A '<' time is censored.
    replies = {}
    for seq, comparator, value in REPLY.findall(output):
        if comparator == "=":
            replies.setdefault(seq, float(value))
    samples = list(replies.values())
    return {**result, "success": received > 0,
            "status": "degraded" if 0 < received < sent else "healthy" if received else "failing",
            "icmp_packets_sent": sent, "icmp_packets_received": received,
            "icmp_loss_pct": (sent - received) * 100 / sent,
            "icmp_samples_ms": samples,
            "icmp_rtt_ms": sum(samples) / received if received and len(samples) == received else None,
            "error": None if received else "icmp_no_reply"}


def echo(destination, timeout, count=4):
    address = ipaddress.ip_address(destination)
    source = None
    try:
        with socket.socket(socket.AF_INET6 if address.version == 6 else socket.AF_INET, socket.SOCK_DGRAM) as route:
            route.connect((str(address), 33434))
            source = route.getsockname()[0]
    except OSError:
        pass
    deadline = max(1, int(timeout))
    count = max(1, min(int(count), 10, deadline))
    if sys.platform == "darwin":
        command = ["/sbin/ping", "-n", "-c", str(count), "-W", "600", "-t", str(deadline)]
        if address.version == 6:
            # BSD ping6 uses -t and -W for node-information queries, not time limits.
            command = ["/sbin/ping6", "-n", "-c", str(count), "-i", "0.3"]
    else:
        command = [shutil.which("ping") or "ping", "-6" if address.version == 6 else "-4",
                   "-n", "-c", str(count), "-W", "1", "-w", str(deadline)]
    if source:
        command.extend(["-S" if sys.platform == "darwin" else "-I", source])
    try:
        with subprocess.Popen([*command, str(address)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                              env={**os.environ, "LC_ALL": "C"}) as process:
            try:
                output, _ = process.communicate(timeout=max(.1, timeout - .2))
            except subprocess.TimeoutExpired:
                process.send_signal(signal.SIGINT)
                try:
                    output, _ = process.communicate(timeout=.15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    output, _ = process.communicate()
    except OSError:
        output = ""
    return {**parse_echo(output, address), "source_ip": source}
