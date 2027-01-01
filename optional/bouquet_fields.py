"""Use only each shipped reader's fields against disposable WooCommerce, without desktop scoring."""

from pathlib import Path
from tempfile import TemporaryDirectory
from time import time

from tools import bouquet as b
from tools.sale_times import require

from . import bouquet_live as lab


def trial(home, case, shop, private):
    _, change, read = shop
    home.mkdir()
    change([[i, None, None, None] for i in lab.KEYS])
    base = int(time())
    p = lab.grant(base * 1000, case)
    p.update(times=[base + 6], until=base + 180, lead=60)
    if case == "mixed":
        change([[10, base - 15, base + 160, 97500]])

    modes = [(m, k) for m in ("api", "tag") for k in (1, 2)]
    for mode, limit in modes:
        b.begin(home / (mode + str(limit)), p, mode, second=limit == 2)
    lab.wait((base + 3) * 1000)
    start = int(time())
    if case == "mixed":
        change([[11, start, start + 45, 97500], [12, start, start + 160, 97500]])
    else:
        change([[i, start, start + 160, 97500] for i in lab.KEYS], fee=case == "fee")
    lab.wait(p["times"][0] * 1000)

    for mode, limit in modes:
        name = mode + str(limit)
        suffix = "extensions" if mode == "api" else "price_html"
        query = "include=10,11,12&per_page=3&_fields=id,sku,on_sale,prices," + suffix

        def public_read(query=query, suffix=suffix):
            rows = read(query)
            expected = {"id", "sku", "on_sale", "prices", suffix}
            require(len(rows) == 3 and all(set(row) == expected for row in rows))
            return rows

        with lab.collection(home / (name + "-tls"), public_read, query) as public:

            def connect(origin, public=public):
                return b.Lab(origin, public + private)

            result = b.tick(home / name, connect)
            again = b.tick(home / name, connect)
            require(
                again["state"] == "done"
                and not again["traffic"]
                and not again["alerts"]
            )

        if case == "fee":
            expected = [] if limit == 1 else [("LEAD-B", 100000)]
            attempts = [(10, "above"), (11, "checked")][:limit]
        else:
            expected = [("LEAD-C", 100000)]
            attempts = [(12, "checked")]
        require([(a["sku"], a["total"]) for a in result["alerts"]] == expected)
        require([(a["item"], a["state"]) for a in result["attempts"]] == attempts)
        require(result["spent"] == len(attempts) and result["next"] is None)
        require(
            len(result["traffic"])
            == 1 + sum(3 if s == "above" else 4 for _, s in attempts)
        )
        print(case, name, attempts, "public bytes", result["traffic"][0][3], flush=True)


if __name__ == "__main__":
    with (
        TemporaryDirectory(dir="/tmp") as tmp,
        lab.fixture.store() as shop,
        lab.fixture.guard.server(Path(tmp), shop[0]) as private,
    ):
        for case in ("mixed", "fee", "reverse"):
            trial(Path(tmp) / case, case, shop, private)
