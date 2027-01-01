"""Check generated pages before treating a synthetic reach count as reproducible."""

import gzip
import json
from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_firstgrid_latest as latest

ROOT = Path(__file__).resolve().parents[1]
need = latest.need
OUT = ROOT / "results/catch-renew-firstgrid-latest.json"
AT = 1893456000
SIZES = (1, 24, 25, 100, 101, 253, 300, 301, 400)
OLD = {"run": "grid", "end": 1200}


def synthetic(n, repeated=False):
    def product(i, price=118000):
        return {
            "id": i,
            "sku": f"OW-{i:04}",
            "name": f"여행 가방 {i % 57}호",
            "price": price,
            "stock": True,
            "start": AT,
            "stop": AT + 3600,
        }

    rows = [product(i) for i in range(1, 1201)]
    rows.extend(product(i, 105000 + i) for i in range(1, n + 1))
    if repeated:
        rows.extend(product(1, 106000 + i) for i in range(100))
    return {"run": OLD["run"], "asof": AT + 60, "floor": 0, "public": rows}


def trial(n, width, mode, repeated=False):
    doc = synthetic(n, repeated)
    data = latest.publish(doc, width, mode)
    result = []
    for budget in range(1, 5):
        sizes = []

        def get(name, log=sizes):
            raw = data[name].encode()
            log.append([len(raw), len(gzip.compress(raw, compresslevel=9, mtime=0))])
            return raw.decode()

        d = latest.collect(get, OLD, AT + 62, budget, mode)
        order = list(range(n, 0, -1))
        if repeated:
            order = [1] + order[:-1]
        need([r["id"] for r in d["rows"]] == order[: budget * width])
        need(
            all(
                r["price"]
                == (106099 if repeated and r["id"] == 1 else 105000 + r["id"])
                for r in d["rows"]
            )
        )
        covered = n <= budget * width
        need((d["action"] == "covered") == covered)
        need(
            d["checkpoint"]
            == ({"run": "grid", "end": len(doc["public"])} if covered else None)
        )
        need(len(sizes) == d["reads"] == min(budget, (n + width - 1) // width))
        result.append(
            {
                "hits": len(d["rows"]),
                "requests": len(sizes),
                "raw": sum(x[0] for x in sizes),
                "gzip": sum(x[1] for x in sizes),
                "covered": covered,
            }
        )
    return result


def build():
    paths = [
        Path(latest.__file__),
        Path(latest.reader.__file__),
        Path(latest.sell.__file__),
        ROOT / "research/catch-renew-firstgrid-latest-plan.ko.md",
    ]
    cases = {}
    for w in (24, 100):
        for n in SIZES:
            cases[f"{w}-{n}"] = {k: trial(n, w, k) for k in ("plain", "linked")}
    cases["100-253-repeat"] = {k: trial(253, 100, k, True) for k in ("plain", "linked")}
    return {
        "files": {
            str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in paths
        },
        "cases": cases,
    }


def check():
    actual = build()
    need(actual == json.loads(OUT.read_bytes()))
    return actual


if __name__ == "__main__":
    print(json.dumps(check()["cases"]["100-253"]))
