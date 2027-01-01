"""Exact enumeration for the small public summary, plus long adversarial pairs."""

import json
from collections import Counter
from itertools import product

from tools import offerwatch_renew_firstwindow_signal as signal

from . import catch_renew_firstwindow as full

OUT = full.OUT.with_name("catch-renew-firstwindow-bounds.json")
need = full.need


def measure(paths, k, limit):
    c = Counter(
        cases=0,
        true=0,
        recent=0,
        extraTwo=0,
        ends=0,
        uncertain=0,
        falseWide=0,
        adaptive=0,
    )
    ambiguous = {}
    for path in paths:
        doc = {
            "sku": "INBOX-0",
            "currency": "KRW",
            "rows": [[i, i, v, 0, 1000] for i, v in enumerate(path, 1)],
        }
        hint = signal.publish(doc, k)
        expected = path[-1] <= limit < max(path[1:-1])
        label = signal.route(doc["rows"][1], hint, limit)
        exact = signal.app.summarize(doc, 2)
        hit = signal.app.eligible(doc["rows"][1], exact, limit)
        need(hit == expected)

        def proves(pairs, path=path):
            return path[-1] <= limit and (
                path[1] > limit or any(i > 2 and v > limit for i, v in pairs)
            )

        recent = proves(hint["recent"])
        two = proves(signal.publish(doc, k + 2)["recent"])
        ends = proves(hint["ends"] + hint["recent"])
        need((not two or expected) and ends == (label == "cart"))
        recovered = ends or (label == "uncertain" and hit)
        need(recovered == expected)
        c.update(
            cases=1,
            true=int(expected),
            recent=int(recent),
            extraTwo=int(two),
            ends=int(ends),
            uncertain=int(label == "uncertain"),
            falseWide=int(label == "uncertain" and not expected),
            adaptive=int(recovered),
        )
        if label == "uncertain":
            key = (path[1], json.dumps(hint))
            ambiguous.setdefault(key, set()).add(expected)
    c["identicalPublicAndPriorWithBothAnswers"] = sum(
        len(x) == 2 for x in ambiguous.values()
    )
    return c


def report():
    small = measure(product(range(1, 6), repeat=6), 1, 3)
    long = measure(
        (
            (before, 100000, hidden, *range(99999, 99999 - n, -1), 95000)
            for before, hidden, n in product(
                (100000, 105000), (100000, 100001), range(1, 41)
            )
        ),
        16,
        100000,
    )
    need(
        small["identicalPublicAndPriorWithBothAnswers"] > 0
        and long["identicalPublicAndPriorWithBothAnswers"] > 0
    )
    return {"small": small, "long": long}


def check():
    data = report()
    need(data == json.loads(OUT.read_bytes()))
    return data


if __name__ == "__main__":
    print(json.dumps(check()))
