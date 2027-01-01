"""Verify the independent checkout effects of price, shipping and deadline."""

import json
from collections import Counter

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_overlap_shop as study
from . import lantern_latch_pulse_gap_window_overlap_shop_terms_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

lab = run.lab
PIN = "94435c4cde5e5be3b9df4e699829d81e06d4b65c122c46b156ae7ee79dbfeb67"


def read():
    raw = run.FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(raw == canonical(doc) and digest(raw) == PIN)
    return doc


def grade(doc):
    exact(doc["sources"], run.sources())
    exact(doc["before"], doc["after"])
    exact(doc["before"]["orders"], 0)
    counts = Counter()
    prior = 0
    for trial, (unit, fee, delta) in zip(
        doc["cases"], run.CASES + run.CASES[::-1], strict=True
    ):
        opening, closing = trial["opening"], trial["closing"]
        edit, t = study.audit.edit(opening["edit"], prior, lab.LOW, 12000)
        start = edit["at"] // 1000
        sale = edit["until"]
        before, t = study.base.carts(opening["carts"], edit, t, sale)
        applied, offer, end = closing["edit"]
        study.s.clock(t, applied, offer["at"], end, sale - 1)
        exact(
            offer,
            edit
            | {
                "at": offer["at"],
                "until": sale + delta,
                "items": {k: [unit, fee, True] for k in lab.SKUS},
            },
        )
        after, t = study.base.carts(closing["carts"], offer, end, sale)
        current = closing["carts"][lab.SKU][1]
        now = trial["now"]
        study.s.clock(t, now, min(sale - 3631, current["at"] + 1599))
        ticket = study.result(
            "review", total=before[lab.SKU], over_at=start - 1, observed=start
        )
        decision = lab.gate.check(
            ticket,
            current,
            sku=lab.SKU,
            cap=lab.CAP,
            observed=start,
            sale=sale,
            firm=now + 5000,
            now=now,
            consent=True,
        )
        matched = before == after
        exact(decision, "ready" if matched and not delta else "cart")
        exact(trial["status"], decision)
        counts[
            "price_and_time"
            if delta and not matched
            else "time"
            if delta
            else "price"
            if not matched
            else "offset"
            if unit != 95000
            else "same"
        ] += 1
        counts[decision] += 1
        prior = now
    return dict(counts)


if __name__ == "__main__":
    print(json.dumps(grade(read()), sort_keys=True))
