"""Predefined shopping decisions, independent of actual cart replies and clocks."""

from tools import offerwatch_renew_firstplan as calendar

need = calendar.need
ZONES = ("UTC", "Asia/Seoul")
PRICES = [88000, 96500, 92000, 104000, 90000, 101000, 85000, 94000, 100000, 91500]
ALLOW = [3000, 500, 2500, 0, 3500, 0, 4000, 2000, 500, 2750]
BASE = (110000, 5000)
FREE = (99000, 5000)
FEE = (110000, 3000)
BOTH = (103000, 3500)
CASES = {
    "free": (FREE, FREE),
    "fee": (FEE, FEE),
    "both": (BOTH, BOTH),
    "cancel": (FREE, BASE),
    "redirect": (FREE, FEE),
    "surprise": (None, FREE),
}
PUBLIC = {
    "old": "html",
    "html": "html",
    "json": "json",
    "fill": "json",
    "origin": "json",
}
MODES = (*PUBLIC, "shelf", "highest", "closest", "probe")
SECONDS = 12


def document(start, edge, end, announcement):
    def row(at, pair):
        return {
            "from": at,
            "freeFrom": pair[0],
            "delivery": pair[1],
            "coupon": 0,
            "through": 0,
        }

    steps = [row(start, BASE)]
    if announcement is not None:
        steps.append(row(edge, announcement))
    return {"store": "trial", "asof": start, "until": end, "steps": steps}


def after(edge, end, observed):
    step = {
        "from": edge,
        "freeFrom": observed[0],
        "delivery": observed[1],
        "coupon": 0,
        "through": 0,
    }
    return {"store": "trial", "asof": edge, "until": end, "steps": [step]}


def watches(old):
    result = []
    for i in range(len(PRICES)):
        row = old[i][-1][-1]
        need(old[i][0] == i and not row[-1])
        result.append(
            {
                "price": row[0],
                "limit": row[0] + ALLOW[i],
                "prior": row[3],
                "coupon": False,
            }
        )
    return result


def rank(mode, offer, now, private, reverse, prior):
    """Use only the shopper's chosen rules, page and first observed cart."""
    indexes = list(range(len(private)))
    if reverse:
        indexes.reverse()
    if mode in PUBLIC:
        jobs = calendar.checks(
            offer, "trial", now, [private[j] for j in indexes], fallback=mode == "fill"
        )
        return [indexes[i] for i in jobs["check"]]
    if mode == "shelf":
        return indexes
    if mode == "closest":
        return sorted(indexes, key=lambda i: private[i]["prior"] - private[i]["limit"])
    highest = sorted(indexes, key=lambda i: -private[i]["price"])
    if mode == "highest":
        return highest
    need(mode == "probe")
    low = highest.pop()
    if not prior:
        return [low]
    need(prior[0][0] == low and not prior[0][-1][-1][-1])
    fee = prior[0][-1][-1][2]
    return [low] + sorted(
        highest, key=lambda j: private[j]["price"] + fee > private[j]["limit"]
    )


def eligible(cart, watch):
    price, discount, fee, total, errors = cart[-1][-1]
    return (
        not errors
        and not discount
        and cart[3] == [200]
        and watch["price"] == price
        and price + fee == total
        and watch["prior"] > watch["limit"] >= total
    )
