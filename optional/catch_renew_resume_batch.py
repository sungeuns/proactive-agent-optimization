"""Paired local ledger timings after a fresh quote, excluding transport and display."""

import json
import sys
import tempfile
import time
from pathlib import Path
from statistics import median

from tools import offerwatch_renew_resume_batch as batch

from . import catch_renew_resume as study
from .catch_renew_resume import check, digest, feed, plan, same

OUT = study.OUT.with_name("catch-renew-resume-batch.json")
ROOT = OUT.parents[2]
FILES = (
    "research/catch-renew-resume-batch-plan.ko.md",
    "tools/offerwatch_renew_resume_batch.py",
    "optional/catch_renew_resume.py",
)
PIN = "85251fe512c67c97bf2a3311745100b0fbfa70385f6ad87f6435b98d51f0b5d5"
SIZES = (1, 4, 16, 47)


def hashes():
    return {k: digest((ROOT / k).read_bytes()) for k in FILES} | {
        "runner": digest(Path(__file__).read_bytes().replace(PIN.encode(), b"BATCHPIN"))
    }


def setup(store):
    rep = store == "repeat"
    shop = study.load(store)
    cases = study.audit(shop, rep)["cases"]
    row = next(
        x
        for x in shop["trials"]
        if (x["join"], x["format"], x["method"]) == (1, "html", "continuous")
    )
    keys = cases["1-html-continuous"]["confirmed"]
    same(len(keys), 47, "sample")
    prev = None
    for i, item in enumerate(shop["bench"][:5], 1):
        board = item["board"]["result"]
        raw = feed.u.render(("demo", "04524", i, board["rows"]))
        prev = feed.publish(prev, raw, board["at"], item["page"]["base"] * 1000 + 30000)
        if i == 1:
            first = prev
    q = row["public"]["result"]
    packet = feed.publish(
        prev,
        feed.u.render(("demo", "04524", 6, q["rows"])),
        q["at"],
        row["sale"]["base"] * 1000 + 2000,
    )
    quote = feed.u.render(("demo", "04524", 6, row["quote"]["result"]["rows"]))
    data = {
        "packet": packet,
        "head": feed.marker(packet),
        "now": row["quote"]["end"] // study.MS,
    }
    return first, data, quote, keys


def enrolled(path, first, data):
    prefs = [
        {"sku": k, "cap": study.wave.unit(k) + 4000, "mode": "continuous"}
        for k in plan.SKUS
    ]
    t = feed.decode(first)["issued"]
    batch.device.apply(
        path,
        "join",
        packet=first,
        head=feed.marker(first),
        prefs=prefs,
        consent=True,
        now=t,
    )
    batch.device.apply(path, "revoke", sku="OW-G", now=t + 1)
    return batch.device.apply(path, "check", **data)["items"]


def cases():
    for i, store in enumerate(study.PINS):
        for n in SIZES:
            for j in range(10):
                yield i, store, n, j, ("one", "batch")[:: -1 if (i + j) % 2 else 1]


def measure():
    presets = {k: setup(k) for k in study.PINS}
    rows = []
    for _, store, n, j, order in cases():
        first, data, quote, keys = presets[store]
        selected = keys[:n] if j < 5 else keys[-n:]
        row = {"store": store, "count": n, "trial": j}
        for method in order:
            with tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / "db"
                start = enrolled(path, first, data)
                by = {r["sku"]: r for r in start}
                begin = time.perf_counter_ns()
                if method == "one":
                    received = [
                        batch.device.apply(path, "accept", **data, quote=quote, sku=k)[
                            "accepted"
                        ]
                        for k in selected
                    ]
                else:
                    received = batch.accept(
                        path, **data, quote=quote, requested=selected
                    )["accepted"]
                end = time.perf_counter_ns()
                same(received, [by[k] for k in selected], "receipt")
                pending = batch.device.apply(path, "check", **data)["items"]
                same(
                    pending, [r for r in start if r["sku"] not in selected], "remaining"
                )
                same(
                    batch.accept(path, **data, quote=quote, requested=selected),
                    {"accepted": []},
                    "repeat",
                )
                row[method] = [
                    end - begin,
                    len(received),
                    len(pending),
                    digest(feed.u.pack(received)),
                ]
        rows.append(row)
    return {"sources": hashes(), "rows": rows, "captures": study.PINS}


def audit(doc):
    same(doc["sources"], hashes(), "program")
    same(doc["captures"], study.PINS, "sources")
    evidence = json.loads(study.OUT.read_bytes())
    summary = {key: {n: [] for n in SIZES} for key in study.PINS}
    for row, (i, store, n, j, order) in zip(doc["rows"], cases(), strict=True):
        same(list(row), ["store", "count", "trial", *order], "order")
        same([row["store"], row["count"], row["trial"]], [store, n, j], "assignment")
        keys = evidence["runs"][i]["cases"]["1-html-continuous"]["confirmed"]
        selected = keys[:n] if j < 5 else keys[-n:]
        expected = [
            {
                "sku": k,
                "witness": 5 if k == "OW-F" else 2,
                "revision": 6,
                "total": study.wave.unit(k) + 4000,
            }
            for k in selected
        ]
        for mode in order:
            nanos, *facts = row[mode]
            check(type(nanos) is int and nanos > 0, "time")
            same(facts, [n, 47 - n, digest(feed.u.pack(expected))], "truth")
        summary[store][n].append([row["one"][0], row["batch"][0]])
    return summary


def read():
    raw = OUT.read_bytes()
    check(digest(raw) == PIN, "pinned measurement")
    return audit(json.loads(raw))


def main():
    if sys.argv[1:] == ["--capture"]:
        data = measure()
        audit(data)
        raw = json.dumps(data, separators=(",", ":")).encode()
        with OUT.open("xb") as file:
            file.write(raw)
        print(digest(raw))
        return
    for store, group in read().items():
        for n, times in group.items():
            a, b = map(median, zip(*times, strict=True))
            print(
                store,
                n,
                round(a / 1e6, 2),
                round(b / 1e6, 2),
                round(a / b, 2),
                round(min(x / y for x, y in times), 2),
            )


if __name__ == "__main__":
    main()
