"""Offline comparison of a price window against one local display attempt."""

from tools.sale_times import require


def choose(now_ms, sale_end_ms, firm_until_ms, margin_ms=130, minimum_ms=420):
    """Return a requested timeout, never a statement that a screen was observed."""
    require(
        all(
            type(t) is int and 0 <= t <= 2**53 - 1
            for t in (now_ms, sale_end_ms, firm_until_ms, margin_ms, minimum_ms)
        )
        and minimum_ms in (1, 420, 3000)
    )
    remaining = min(sale_end_ms, firm_until_ms) - now_ms - margin_ms
    if remaining > 3500:
        return 3500
    if remaining > 570 and minimum_ms <= 420:
        return 570
    return 0
