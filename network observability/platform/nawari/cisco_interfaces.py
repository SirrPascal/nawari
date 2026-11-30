"""Canonical Cisco interface names shared by discovery and log attribution."""

import re


_SHORT_PREFIXES = {
    "gi": "Gi", "gig": "Gi", "gigabitethernet": "Gi",
    "te": "Te", "tengig": "Te", "tengigabitethernet": "Te",
    "twe": "Twe", "twentyfivegige": "Twe",
    "fo": "Fo", "fortygigabitethernet": "Fo",
    "hu": "Hu", "hundredgige": "Hu",
    "fa": "Fa", "fastethernet": "Fa",
    "po": "Po", "portchannel": "Po",
    "vl": "Vl", "vlan": "Vl", "lo": "Lo", "loopback": "Lo",
    "eth": "Eth", "ethernet": "Eth", "mgmt": "Mgmt", "management": "Mgmt",
}

_LONG_PREFIXES = {
    "Gi": "GigabitEthernet", "Te": "TenGigabitEthernet",
    "Twe": "TwentyFiveGigE", "Fo": "FortyGigabitEthernet",
    "Hu": "HundredGigE", "Fa": "FastEthernet", "Po": "Port-channel",
    "Vl": "Vlan", "Lo": "Loopback", "Eth": "Ethernet", "Mgmt": "Management",
}


class CiscoInterfaceNormalizer:
    """Normalize Cisco interface names without loading discovery runtime dependencies."""

    @staticmethod
    def normalize(name: str) -> str:
        if not name:
            return ""
        clean = name.strip()
        match = re.match(r"^([a-zA-Z\-_]+)\s*(\d.*)$", clean)
        if not match:
            return clean
        raw_prefix = match.group(1).lower().replace("-", "")
        prefix = _SHORT_PREFIXES.get(raw_prefix, match.group(1).capitalize())
        return f"{prefix}{match.group(2).strip()}"

    @staticmethod
    def to_long_form(name: str) -> str:
        normalized = CiscoInterfaceNormalizer.normalize(name)
        match = re.match(r"^([a-zA-Z]+)(\d.*)$", normalized)
        if not match:
            return normalized
        return f"{_LONG_PREFIXES.get(match.group(1), match.group(1))}{match.group(2)}"
