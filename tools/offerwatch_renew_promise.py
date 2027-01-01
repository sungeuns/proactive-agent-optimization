"""Offline study of a trusted merchant's one-unit fixed delivered price interval."""

from tools import offerwatch_renew_pocket as watch

p = watch.p


def accepts(scope, row, offer, at, *, margin=1800):
    """Compare one exact active price. This does not identify or bind the merchant."""
    try:
        p.scope(scope)
        p.validate([row])
        rev, start, unit, fee, available, expires = row
        p.need(available and p.number(at, expires, start))
        p.need(p.number(margin, 30001, 1001))
        p.need(
            type(offer) is dict
            and set(offer) == {"scope", "revision", "unit", "fee", "issued", "through"}
        )
        p.scope(offer["scope"])
        p.need(offer["scope"] == scope)
        for key, n in zip(("revision", "unit", "fee"), (rev, unit, fee), strict=True):
            p.need(type(offer[key]) is int and offer[key] == n)
        p.need(p.number(offer["issued"], at + 1, start))
        p.need(p.number(offer["through"], expires + 1, at + margin))
        watch.fresh(row, at)
        return True
    except (TypeError, ValueError, KeyError):
        return False
