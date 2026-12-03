"""Source time parsing for alert correlation."""

import datetime
import math


def source_time(payload):
    for field in ("event_time", "observed_at", "clock"):
        value = payload.get(field)
        if value is None or value == "":
            continue
        try:
            if isinstance(value, bool):
                return None, "invalid"
            try:
                timestamp = float(value)
            except ValueError:
                parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    return None, "invalid"
                timestamp = parsed.timestamp()
            if math.isfinite(timestamp) and 0 < timestamp < 253402300800:
                return timestamp, "source_reported"
        except (TypeError, ValueError, OverflowError, OSError):
            pass
        return None, "invalid"
    return None, "missing"
