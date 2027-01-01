"""Read-only lab helper. Project an authenticated, frozen regional archive onto
the exact intersection of two separately approved (shop, SKU, zone, ID) sets.
New rows never inherit prior observations. No durable state or device changes.
"""

from tools import offerwatch_renew_shelfstart_batch as panel


def emit(header, rows):
    return ("\n".join([header, *rows]) + "\n").encode("ascii")


def split(before, after, archive):
    keys = panel.approval(before)
    panel.approval(after)
    previous = before.decode("ascii").splitlines()[1:]
    proposed = after.decode("ascii").splitlines()[1:]
    keep = [i for i, row in enumerate(previous) if row in proposed]
    fresh = [row for row in proposed if row not in previous]
    stable = [previous[i] for i in keep]
    n = len(keys)
    lines = panel.lines(archive)
    panel.need(len(lines) % n == 0)
    # The existing combiner validates the entire old prefix too. Only the final
    # frame's age is checked here at its own acquisition time. It isn't live.
    final = lines[-n:]
    panel.need(
        panel.combine(
            keys,
            emit(panel.HEADER, lines[:-n]) if len(lines) > n else None,
            emit(panel.HEADER, final),
            max(int(row.split(",")[4]) for row in final),
        )
        == archive
    )
    return (
        emit(panel.APPROVAL, stable) if stable else None,
        emit(panel.APPROVAL, fresh) if fresh else None,
        emit(panel.HEADER, [line for i, line in enumerate(lines) if i % n in keep])
        if stable
        else None,
    )
