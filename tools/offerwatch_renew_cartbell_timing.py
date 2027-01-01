"""Select the local monotonic send time for a single verified offer change."""


def schedule(change, effect_us, transport_ms, margin_ms):
    """None means wait for an ordinary recheck. All times refer to the seller clock."""
    if change not in ("increase", "withdrawal", "decrease", "unrelated", "unknown"):
        raise ValueError("unsupported change")
    if not all(type(n) is int and n >= 0 for n in (effect_us, transport_ms, margin_ms)):
        raise ValueError("nonnegative integer clocks required")
    if change in ("increase", "withdrawal"):
        return max(0, effect_us - 1000 * (transport_ms + margin_ms))
    return None
