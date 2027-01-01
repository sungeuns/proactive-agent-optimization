"""A public, withdrawal-only price map. No timer extensions and no new notifications."""

from bisect import bisect_right

if __package__:
    from . import lantern_flash as f
else:
    import lantern_flash as f


def should_close(board, active, code, amount):
    """Caller supplies a trusted, ordered local change for this displayed shop."""
    try:
        f.fields(active, f.HEAD)
        f.fields(board, f.HEAD + " totals")
        f.need(
            f.identity(board) == f.identity(active)
            and board["seq"] == active["seq"] + 1
        )
        f.positive(amount)
        n = f.number(code)
        rows = board["totals"]
        f.need(type(rows) is list and 0 < len(rows) <= 1537)
        begin = 0
        starts = []
        for row in rows:
            f.need(type(row) is list and len(row) == 3)
            lo, hi, price = row
            f.need(f.number(lo) == begin <= f.number(hi))
            f.positive(price)
            starts.append(begin)
            begin = int(hi) + 1
        f.need(begin == 100000)
        return rows[bisect_right(starts, n) - 1][2] != amount
    except (ValueError, KeyError, TypeError, OverflowError):
        return True
