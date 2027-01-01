"""Keep a local reminder inside its offer window, with time for dismissal."""


def duration(until_ms, now_ms):
    if not (type(until_ms) is type(now_ms) is int and min(until_ms, now_ms) >= 0):
        raise ValueError("Expected nonnegative integer milliseconds")
    available = min(3680, until_ms - now_ms - 320)
    return available if available >= 1100 else None
