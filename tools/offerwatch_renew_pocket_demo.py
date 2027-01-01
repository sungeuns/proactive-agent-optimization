"""A fresh, self-contained private replay. The cart is synthetic."""

import tempfile
from pathlib import Path

from tools import offerwatch_renew_pocket as watch


def sheet(key, base, indices):
    entries = [
        (95000, 4000),
        (97000, 3001),
        (92000, 8000),
        (95000, 4000),
        (91000, 10001),
        (94000, 4000),
    ]
    return (
        watch.postage.HEADER
        + "\n"
        + "".join(
            ",".join(
                map(str, [*key, i, base + i * 1000, *entries[i - 1], 1, base + 45000])
            )
            + "\n"
            for i in indices
        )
    )


def run():
    key = ["shop-kr", "WX-101", "63122"]
    base = watch.now() - 7000
    with tempfile.TemporaryDirectory() as home:
        path = Path(home) / "private.db"

        def observe(indices):
            return watch.sync(path, sheet(key, base, indices))

        def queue(request, amount):
            return watch.confirm(
                path,
                {
                    "scope": key,
                    "revision": request["revision"],
                    "checked": watch.now(),
                    "ticket": request["ticket"],
                    "unit": amount,
                    "fee": 4000,
                    "available": True,
                    "until": base + 45000,
                },
            )

        started = watch.start(path, sheet(key, base, [1]), 100000, True)
        missing = observe([1, 3, 4])
        a = queue(observe([2, 4]), 95000)
        read = watch.inbox(path)
        first = watch.take(path)
        duplicate = observe([1, 2, 3, 4])
        second = queue(observe([4, 5, 6]), 94000)
        watch.revoke(path)
        after = watch.inbox(path)
        watch.need(
            a == read == first
            and duplicate["status"] == "skip"
            and after == watch.EMPTY
        )
        return {
            "mode": "local-demo",
            "start": started["status"],
            "missing": missing,
            "read_krw": read["total"],
            "taken_krw": first["total"],
            "repeat": duplicate["status"],
            "next_krw": second["total"],
            "after_revocation": after["status"],
        }
