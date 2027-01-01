"""Experimental single-reader validator. Never cache a reply, time or authority."""

from tools import offerwatch_catch_source as seller

wake, need = seller.wake, seller.need
follow = wake.ring.follow


class Checkpoint:
    """Remember one fully checked immutable prefix and its closing price table in RAM."""

    def __init__(self):
        self._last = None

    def __call__(self, raw, series):
        wake.name(series, wake.SERIES)
        need(
            type(raw) is bytes
            and 0 < len(raw) <= seller.MAX_FILE
            and raw.endswith(b"\n")
        )
        data = raw
        last = self._last
        if last is not None:
            prior, card, prices = last
            if series == card["series"] and raw.startswith(prior):
                if len(raw) == len(prior):
                    return card.copy()
                # The same transition rules apply after one synthetic baseline.
                # It never leaves this function or contributes to reported bytes.
                baseline = seller.pages.publish(series, [[card["end"], prices]])
                data = baseline + b"\n" + raw[len(prior) :]

        count = raw.count(b"\n")
        need(1 <= count <= follow.MAX_LINES)
        start = data.rfind(b"\n", 0, -1) + 1
        need(0 < len(data) - start - 1 <= wake.source.LIMIT)
        final = wake.decode(data[start:-1])
        need(type(final) is list and len(final) == 5)
        end = final[3]
        wake.positive(end)
        closing = {}
        for _, _, edits in follow.journal(data, series, end):
            wake.ring.apply(closing, edits)
        meta = {
            "series": series,
            "end": end,
            "lines": count,
            "bytes": len(raw),
            "sha256": seller.stamp(raw),
        }
        self._last = raw, meta, closing
        return meta.copy()
