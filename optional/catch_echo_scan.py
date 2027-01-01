"""New sales hidden by a cached product list. Protected synthetic store, HTTP on loopback."""

import base64
import itertools
import json
import select
import sys
import zlib
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools import offerwatch_catch_echo_scan as scan

from . import catch_echo_shop as server

shop, lab, w, echo, need, exact = (
    server.shop,
    server.lab,
    server.w,
    server.echo,
    server.need,
    server.exact,
)
ROOT, SKUS, STORE = server.ROOT, shop.SKUS, server.STORE
PLAN = ROOT / "research/catch-echo-scan-plan.ko.md"
FILE = ROOT / "results/measured/catch-echo-scan.json"
PHP = Path(__file__).with_suffix(".php")
CASES = (
    (100, 100),
    (99, 100),
    (90, 100),
    (10, 100),
    (1, 100),
    (0, 100),
    (100, 10),
    (100, 0),
)
CONFIG = server.config
WORKER = server.worker


def worker():
    raw = shop.replace(WORKER(), b"'echo','tune'", b"'size','echo','tune'")
    return shop.replace(
        raw,
        b"$data = ow_echo_run($op);",
        b"require $lab.'/scan.php'; $data = ow_scan_run($op);",
    )


def overriding(front, back):
    raw = CONFIG(front, back)
    key = "add_header X-Cache"
    need(raw.count(key) == 1)
    return raw.replace(
        key,
        'proxy_hide_header Cache-Control;\n            add_header Cache-Control "private, no-store" always;\n            '
        + key,
    )


def sources():
    return {
        "base": server.sources(),
        "files": [
            shop.batch.prev.trial.digest(f)
            for f in (PLAN, __file__, PHP, scan.__file__)
        ],
        "worker": lab.digest(worker()),
        "modified": lab.digest(overriding(1, 2).encode()),
    }


class Store(server.Store):
    def __init__(self, site, stack):
        lab.shop.woo._check(site)
        with (site.root / "scan.php").open("xb") as out:
            out.write(PHP.read_bytes())
        super().__init__(site, stack)

    def change(self, count):
        (self.lab / "scan-size.json").write_text(w.encode([count, self.base]))

        def wait(r, wr, errors, timeout):
            return select.select(r, wr, errors, max(timeout, 60))

        with patch.object(lab.shop, "select", SimpleNamespace(select=wait)):
            return self._call("size")


@contextmanager
def edge(site, binary, rewrite):
    with (
        patch.object(server, "config", overriding if rewrite else CONFIG),
        server.proxy(site, binary) as p,
    ):
        yield p


def read(site, p, channel, retry=None):
    return echo.read(
        store=STORE,
        approved=site.approved,
        consent=lambda: True,
        fetch=p.route(channel),
        recover=p.route(retry) if retry else None,
        until_ms=lab.now() + 1000,
    )


def options(names, previous, limit):
    return {
        "store": STORE,
        "origin_current": True,
        "consent": True,
        "kr_single": True,
        "watches": list(names),
        "previous": previous,
        "cap": 100000,
        "limit": limit,
    }


def active(items):
    return sorted(s for s, i in items.items() if i["status"] == "timed")


def old_names(ids, log):
    return active(echo.fare.snapshot(ids, log[0]["raw"].encode()))


def collect(p, site):
    need(read(site, p, "regular", "regular") is None and len(p.log) == 3)
    recovered = read(site, p, "regular", "origin")
    need(recovered and recovered.attempts == 2)
    current = lab.now()
    rows = [
        scan.rebuild(
            recovered,
            now_ms=current,
            **options(SKUS, old_names(site.approved, p.log), limit),
        )
        for limit in (1, 10, 100)
    ]
    direct = read(site, p, "direct")
    need(direct and direct.attempts == 1 and len(p.log) == 6)
    return {"log": p.log, "now": current, "queue": rows}


def take(binary):
    doc = {"sources": sources(), "cases": []}
    with patch.object(server, "worker", worker), server.store(Store) as site:
        seed = doc["seed"] = shop.big.Store.seed_products(site)
        site.base = seed["base"]
        site.allow(seed["ids"])
        site.tune(96000)
        with edge(site, binary, False) as p:
            for _ in range(2):
                need(read(site, p, "regular") is not None)
            doc["cold"] = p.log
        for i, (left, right) in enumerate(CASES):
            case = {"before": site.change(left)}
            with edge(site, binary, False) as plain, edge(site, binary, True) as forced:
                for p in (plain, forced):
                    p.get("prime", site.relative, {}, lab.now() + 1000)
                case["after"] = site.change(right)
                for name, p in (("regular", plain), ("rewrite", forced))[
                    :: 1 if i % 2 else -1
                ]:
                    case[name] = collect(p, site)
                case["bills"] = list(site.jobs.map(site.cart, SKUS))
            print(
                left,
                right,
                case["after"]["end"] - case["after"]["at"],
                len(case["rewrite"]["queue"][-1]["added"]),
                flush=True,
            )
            doc["cases"].append(case)
    doc.update(before=site.before, after=site.after, versions=site.versions)
    return doc


def check_snapshot(seed, record, count):
    items = echo.fare.snapshot(seed["ids"], record["raw"].encode())
    exact(sorted(items), SKUS)
    need(
        seed["base"] * 1000
        <= record["start"]
        <= record["end"]
        < (seed["base"] + 900) * 1000
    )
    for i, s in enumerate(SKUS):
        target = {"sku": s, "unit": 120000, "status": "no_discount", "fee": None}
        if i < count:
            target.update(
                unit=95000 - 100 * i,
                status="timed",
                fee=4000,
                start_ms=(seed["base"] - 600 - i) * 1000,
                end_ms=(seed["base"] + 900 + i) * 1000,
            )
        exact(items[s], target)


def wire(record, ids, tokens):
    token = record["headers"][echo.HEADER]
    exact(record["headers"], echo.headers(token))
    need(token not in tokens)
    tokens.add(token)
    reply = echo.Response(
        STORE,
        echo.path(ids),
        record["status"],
        record["cache"],
        record["age"],
        record["raw"].encode(),
    )
    need(reply.status == 200 and reply.age is None)
    return echo.acceptable(reply), echo.correlated(ids, reply.body, token)


def verify_network(row, seed, before, after, rewritten, tokens):
    left, right = before["count"], after["count"]
    ids = seed["ids"]
    log = row["log"]
    exact([r["state"] for r in log], ["MISS", "HIT", "HIT", "HIT", "BYPASS", "DIRECT"])
    exact(
        [r["route"] for r in log],
        ["prime", "regular", "regular", "regular", "origin", "direct"],
    )
    exact([len(r["origin"]) for r in log], [1, 0, 0, 0, 1, 1])
    need(
        before["end"]
        <= log[0]["start"]
        <= log[0]["end"]
        <= after["at"]
        <= after["end"]
        <= log[1]["start"]
    )
    need(all(a["end"] <= b["start"] for a, b in itertools.pairwise(log)))
    need(log[-2]["end"] <= row["now"] <= log[-1]["start"])
    for i, r in enumerate(log):
        check_snapshot(seed, r, left if i < 4 else right)
        if i == 0:
            exact(r["headers"], {})
        else:
            exact(wire(r, ids, tokens), (rewritten or i >= 4, i >= 4))
        if i < 4:
            exact(r["raw"], log[0]["raw"])
    previous = old_names(ids, log)
    real = log[-2]
    readout = echo.Read(
        STORE,
        tuple(sorted(ids.items())),
        real["start"],
        real["end"],
        2,
        real["raw"].encode(),
    )
    for limit, q in zip((1, 10, 100), row["queue"], strict=True):
        exact(
            q,
            scan.rebuild(readout, now_ms=row["now"], **options(SKUS, previous, limit)),
        )
        exact(sorted(q["check"] + q["deferred"]), SKUS[:right])
        exact(len(q["check"]), min(right, limit))
        exact(sorted(q["added"]), SKUS[left:right])
        exact(q["removed"], SKUS[right:left])
    return {
        "recovery_ms": real["end"] - log[3]["start"],
        "direct_ms": log[5]["end"] - log[5]["start"],
        "stale_bytes": len(log[3]["raw"].encode()),
        "current_bytes": len(real["raw"].encode()),
    }


def verify(doc):
    exact(doc["sources"], sources())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0)
    seed = doc["seed"]
    ids = seed["ids"]
    tokens = set()
    exact([r["state"] for r in doc["cold"]], ["MISS", "MISS"])
    for r in doc["cold"]:
        exact(wire(r, ids, tokens), (True, True))
        check_snapshot(seed, r, 100)
    end = doc["cold"][-1]["end"]
    size = 100
    report = []
    for (left, right), obj in zip(CASES, doc["cases"], strict=True):
        for state, new in ((obj["before"], left), (obj["after"], right)):
            exact(state["count"], new)
            need(end <= state["at"] <= state["end"])
            exact(state["changed"], SKUS[min(size, new) : max(size, new)])
            size = new
            end = state["end"]
        network = {
            key: verify_network(
                obj[key], seed, obj["before"], obj["after"], key == "rewrite", tokens
            )
            for key in ("regular", "rewrite")
        }
        exact(obj["regular"]["queue"], obj["rewrite"]["queue"])
        start = max(obj[k]["log"][-1]["end"] for k in network)
        for i, (name, bill) in enumerate(zip(SKUS, obj["bills"], strict=True)):
            if i < right:
                shop.receipt(
                    bill,
                    name,
                    95000 - 100 * i,
                    96000,
                    start,
                    (seed["base"] + 900) * 1000,
                )
            else:
                a, b = bill["start"], bill["end"]
                need(start <= a <= b < (seed["base"] + 900) * 1000)
                exact(
                    bill,
                    {
                        "sku": name,
                        "qty": 1,
                        "unit": 120000,
                        "regular": 120000,
                        "stored": 120000,
                        "on_sale": False,
                        "fee": 0,
                        "total": 120000,
                        "start": a,
                        "end": b,
                    },
                )
        end = max(b["end"] for b in obj["bills"])
        actual = {
            b["sku"] for b in obj["bills"] if b["on_sale"] and b["total"] <= 100000
        }
        previous = set(old_names(ids, obj["regular"]["log"]))
        queues = obj["regular"]["queue"]
        counts = [len(set(q["check"]) & actual) for q in queues]
        found = [len((set(q["check"]) & actual) - previous) for q in queues]
        report.append(
            {
                "old": left,
                "current": right,
                "retained": len(actual & previous),
                "obsolete": len(previous - actual),
                "candidates": counts,
                "new": found,
                "network": network,
            }
        )
    return report


def main(args):
    if args:
        need(len(args) == 2 and args[0] == "--measure" and not FILE.exists())
        data = take(args[1])
        saved = {
            "report": verify(data),
            "data": base64.b64encode(
                zlib.compress(w.encode(data).encode(), 9)
            ).decode(),
        }
        with FILE.open("xb") as f:
            f.write((w.encode(saved) + "\n").encode())
    saved = json.loads(FILE.read_bytes())
    exact(
        saved["report"],
        verify(
            json.loads(zlib.decompress(base64.b64decode(saved["data"], validate=True)))
        ),
    )
    print(w.encode(saved["report"]))


if __name__ == "__main__":
    main(sys.argv[1:])
