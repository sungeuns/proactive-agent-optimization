"""Replay controlled public guest quotes, locally, with no customer data."""

import json
import sys
from dataclasses import replace
from hashlib import sha256
from itertools import pairwise, product

if __package__:
    from .offerwatch_renew_relaycart import Merchant, Release, decide
else:
    from offerwatch_renew_relaycart import Merchant, Release, decide


def sample(shipping, fee):
    return {
        "unit": 95000,
        "shipping": shipping,
        "fee": fee,
        "total": 95000 + shipping + fee,
        "status": 201,
    }


def revision(bill):
    scope = ("lab", "OW-A", "KR", "63122", "KRW", "guest", 1)
    terms = [*scope, 95000, bill["shipping"], bill["fee"], 8192, 5000]
    marker = sha256("|".join(str(x) for x in terms).encode()).hexdigest()[:24]
    return Release(scope, 95000, 5000, marker)


def simulate(charges, late=False):
    source = Merchant()
    stages = []
    for i, pair in enumerate(charges):
        initial = sample(*pair)
        final = sample(4000, 1) if i == 3 and late else initial
        request = []
        checks = []

        def cart(checks=checks, initial=initial, final=final, request=request):
            result = final if checks else initial
            request.append(result["total"])
            return result

        def confirm(checks=checks, final=final):
            checks.append(1)
            return revision(final)

        active, total = source.bulletin(
            revision(initial), cart, confirm, lambda i=i: 1 + i * 650
        )
        decision = decide(active, total, 3000, 99000, allowed=True, seen=False)
        if total != final["total"] or active != revision(final):
            raise ValueError("stale public amount")
        stages.append(
            {
                "wave": i + 1,
                "carts": request,
                "rechecks": len(checks),
                "total": total,
                "decision": decision,
            }
        )
    return stages


def test():
    events = 0
    for seq in product([(4000, 0), (4000, 1), (4001, 0), (4001, 1)], repeat=4):
        for late in (True, False):
            rows = simulate(seq, late)
            count = (
                1
                + sum(a != b for a, b in pairwise(seq))
                + int(late and seq[-1] != (4000, 1))
            )
            if sum(len(r["carts"]) for r in rows) != count:
                raise ValueError("incorrect cart count")
            for r in rows:
                if (r["decision"] == "candidate") != (r["total"] == 99000):
                    raise ValueError("incorrect trigger")
            events += 1
    bill = sample(4000, 0)
    advised = revision(bill)
    denied = revision(sample(4000, 1))
    session = Merchant()
    for newer in (None, replace(advised, until=4999), replace(advised, unit=95001)):
        if (
            session.bulletin(
                advised, lambda: bill, lambda newer=newer: newer, lambda: 1
            )
            is not None
        ):
            raise ValueError("scope changed")
    dates = iter([denied, advised])
    if (
        session.bulletin(advised, lambda: bill, lambda: next(dates), lambda: 1)
        is not None
    ):
        raise ValueError("unstable release")
    print(events, "synthetic merchant timelines verified")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        test()
    else:
        print(json.dumps(simulate([(4000, 0)] * 4, True), indent=2))
