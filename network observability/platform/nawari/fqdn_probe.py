"""Pure target validation shared by source definitions. No active execution."""
import ipaddress
import re
from urllib.parse import urlsplit

HOST = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")

class DestinationDenied(ValueError):
    pass

def origin(target):
    if not isinstance(target, str) or len(target) > 2048 or any(c.isspace() for c in target) or "\\" in target:
        raise DestinationDenied("invalid_target")
    parsed = urlsplit(target)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None or parsed.fragment:
        raise DestinationDenied("invalid_target")
    hostname = parsed.hostname
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        if hostname != "localhost" and not HOST.fullmatch(hostname):
            raise DestinationDenied("invalid_fqdn") from None
    port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    if not 1 <= port <= 65535:
        raise DestinationDenied("invalid_port")
    return parsed.scheme, hostname, port
