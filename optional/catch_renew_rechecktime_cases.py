"""Fixed local clock schedule. No policy knows future manual actions."""

from itertools import product

from tools import offerwatch_renew_rechecktime as review

from . import catch_renew_clock_cases as prices

METHODS = ("second", "five", "last", "signal", "fine", "coarse", "both")
LANES = list(product(("html", "json"), METHODS))
SKUS = prices.SKUS
EVENTS = {
    48: ("OW-E", True),
    51: ("OW-E", False),
    54: ("OW-C", False),
    66: ("OW-B", False),
}
PROOF = {
    48: "OW-E",
    51: "OW-E",
    66: "OW-B",
    **{60 + 4 * i: k for i, k in enumerate(SKUS)},
}


def announce(sale, start):
    result = {}
    for name, step in (("fine", 1000), ("coarse", 5000)):
        result[name] = {
            k: review.hint(
                [(v["due"] - start, 1)], 1, 1, step, v["until"] - start, 1000, at=start
            )
            for k, v in sale["catalog"].items()
        }
    return result


def due(method, slot, begin, base, ends, board, changed, used):
    asks = []
    for k in SKUS:
        if k == "OW-G" or k in used:
            continue
        now = base + 1000 * slot
        if now + 1000 >= ends[k]:
            continue
        wake = False
        if method in ("both", "fine", "coarse"):
            info = board["coarse" if method == "coarse" else "fine"][k]
            wake = (
                review.accept_hint(
                    info, now=base + 1000 * begin, until=ends[k], cost=1000
                )
                == now
            )
        if (
            method == "second"
            or (method == "five" and (slot - begin) % 5 == 0)
            or (method == "last" and now == ends[k] - 2000)
            or wake
            or (method in ("signal", "both") and k == changed)
        ):
            asks.append(k)
    return asks
