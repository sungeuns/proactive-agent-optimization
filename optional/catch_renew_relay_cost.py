"""Count both directions at the seller socket with independent, revalidated and shared reads."""

import hashlib
import json
import sys
from unittest.mock import patch

from . import catch_renew_relay_review as review

lab = review.lab
wire, run, need, exact = lab.wire, lab.run, lab.need, lab.run.exact
OUTPUT = lab.OUTPUT.with_name("catch-renew-relay-cost.json")
METHODS = ("independent", "pooled", "revalidate", "shared")
SIZES = (1, 10, 100)


class Meter(wire.Handler):
    def do_GET(self):
        super().do_GET()
        with self.service.lock:
            self.service.count("events")
            self.service.lock.notify_all()

    def setup(self):
        super().setup()
        with self.service.lock:
            self.service.count("published")
            self.service.lock.notify_all()


def sources():
    return [
        run.live.trial.digest(p)
        for p in (lab.OUTPUT, lab.PLAN, __file__, wire.__file__, lab.digest.__file__)
    ]


def profiles(t, n):
    skus = run.SKUS
    result = []
    for i in range(n):
        width = (8, 1, 2, 4)[i % 4]
        since = t - (12000, 5500, 3000)[i % 3]
        cap = (100000, 94500, 94700, 94000, 95000)[i % 5]
        result.append({skus[(i + j) % 8]: [since, cap] for j in range(width)})
    return result


def steps(doc):
    items = [r for r in doc["relay"]["records"] if r[0] == "active"]
    for msg, item in zip(
        items, list(review.grade.read_views(doc).values())[3:], strict=True
    ):
        yield msg[-1].encode(), lab.current(item)


def choices(raw, sample, watch, t):
    return lab.digest.review(
        raw,
        store=lab.STORE,
        sample=sample,
        watches=watch,
        now=sample[1],
        until=t + 10000,
        consent=True,
        limit=4,
    )


def summary(outputs):
    return {
        "candidates": sum(len(row["check"]) for row in outputs),
        "outcomes": hashlib.sha256(lab.digest.encode(outputs)).hexdigest(),
    }


def live(ctx, doc, n, mode):
    watchers = profiles(doc["t"], n)
    count = n if mode == "independent" else 1
    with wire.origin(ctx) as site:
        readers = [site.connect() for _ in range(count)]
        service = site.service
        with service.lock:
            need(
                service.lock.wait_for(
                    lambda: service.metrics["published"] == count, timeout=3
                )
            )
            first = service.stats()["bytes"]
        parts = []
        outputs = []
        previous = first
        for raw, sample in steps(doc):
            site.update(raw)
            shared = None
            for i, watch in enumerate(watchers):
                if mode != "shared" or shared is None:
                    shared = readers[i % count].get(conditional=mode != "pooled")
                    need(shared == raw)
                outputs.append(choices(shared, sample, watch, doc["t"]))
            expected = (len(parts) + 1) * (1 if mode == "shared" else n)
            with service.lock:
                need(
                    service.lock.wait_for(
                        lambda limit=expected: service.metrics["events"] == limit,
                        timeout=3,
                    )
                )
                current = service.stats()["bytes"]
            parts.append(current - previous)
            previous = current
        stats = site.finish()
        need(stats["bytes"] >= previous)
    return {
        "case": doc["case"],
        "profiles": n,
        "mode": mode,
        "handshake": first,
        "close": stats["bytes"] - previous,
        "exchanges": parts,
        **stats,
        **summary(outputs),
    }


def measure(docs):
    rows = []
    with wire.tls() as ctx, patch.object(wire, "Handler", Meter):
        for doc in docs:
            for n in SIZES:
                for mode in METHODS:
                    row = live(ctx, doc, n, mode)
                    print(
                        row["case"], n, mode, row["bytes"], row["handshake"], flush=True
                    )
                    rows.append(row)
    return {"sources": sources(), "rows": rows}


def check(data, docs):
    exact(data["sources"], sources())
    rows = iter(data["rows"])
    for doc in docs:
        for n in SIZES:
            results = [
                choices(raw, sample, watch, doc["t"])
                for raw, sample in steps(doc)
                for watch in profiles(doc["t"], n)
            ]
            reference = summary(results)
            for mode in METHODS:
                r = next(rows, None)
                need(type(r) is dict)
                calls = 3 if mode == "shared" else 3 * n
                exact([r["case"], r["profiles"], r["mode"]], [doc["case"], n, mode])
                exact([r[k] for k in reference], list(reference.values()))
                exact(
                    [r["check"], r["connections"], r["revision"]],
                    [
                        calls,
                        n if mode == "independent" else 1,
                        3 * (n - 1) if mode == "revalidate" else 0,
                    ],
                )
                need(len(r["exchanges"]) == 3)
                need(
                    all(
                        type(v) is int and v > 0
                        for v in [
                            *r["exchanges"],
                            r["rx"],
                            r["tx"],
                            r["handshake"],
                            r["bytes"],
                        ]
                    )
                )
                exact(r["bytes"], r["rx"] + r["tx"])
                need(type(r["close"]) is int and r["close"] >= 0)
                exact(r["bytes"], r["handshake"] + sum(r["exchanges"]) + r["close"])
    need(next(rows, None) is None)
    return {
        size: {
            mode: [
                sum(
                    r["bytes"]
                    for r in data["rows"]
                    if r["profiles"] == size and r["mode"] == mode
                ),
                sum(
                    sum(r["exchanges"])
                    for r in data["rows"]
                    if r["profiles"] == size and r["mode"] == mode
                ),
            ]
            for mode in METHODS
        }
        for size in SIZES
    }


def main(args):
    if args == ["--probe"]:
        doc = json.loads((lab.FOLDER / "renew-relay-A.json").read_bytes())
        with wire.tls() as ctx, patch.object(wire, "Handler", Meter):
            for mode in METHODS:
                print(live(ctx, doc, 4, mode))
        return
    docs = json.loads(lab.OUTPUT.read_bytes())
    review.verify(docs)
    if args == ["--measure"]:
        need(not OUTPUT.exists())
        data = measure(docs)
        check(data, docs)
        with OUTPUT.open("xb") as f:
            f.write(run.w.encode(data).encode())
    else:
        need(not args)
    print(json.dumps(check(json.loads(OUTPUT.read_bytes()), docs)))


if __name__ == "__main__":
    main(sys.argv[1:])
