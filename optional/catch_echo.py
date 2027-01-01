"""Fresh request times on a stale price list, actual HTTP caching, Woo and isolated screens."""

import base64
import json
import sys
import zlib
from contextlib import contextmanager
from unittest.mock import patch

from . import catch_echo_shop as server
from . import catch_fare as trial

shop, lab, w, need, exact, prev, screen = (
    trial.shop,
    trial.lab,
    trial.w,
    trial.need,
    trial.exact,
    trial.prev,
    trial.screen,
)
echo, STORE, SKUS = server.echo, server.STORE, trial.SKUS
FILE = trial.FILE.with_name("catch-echo.json")
REPEAT = FILE.with_name("catch-echo-repeat.json")
LABELS = {"price": "blind", "hold": "hold", "partial": "recover", "full": "origin"}


def sources():
    return {"base": server.sources(), "runner": prev.trial.digest(__file__)}


def choose(doc, log, read):
    old, new = doc["groups"]
    ids = doc["ids"]
    bad = log[1]
    # Deliberately unsafe control only inside the private dummy lab.
    blind = echo.fare.review(
        approved=ids,
        products=w.read(bad["raw"].encode()),
        entries=old["entries"],
        requested_ms=bad["start"],
        observed_ms=bad["end"],
        now_ms=doc["now"],
        consent=True,
        fresh=True,
        kr_single=True,
    )
    need(not echo.correlated(ids, bad["raw"].encode(), bad["headers"][echo.HEADER]))
    held = {s: {"status": "hold"} for s in SKUS}

    def assess(entries):
        return read.review(
            store=STORE,
            entries=entries,
            now_ms=doc["now"],
            consent=True,
            origin_current=True,
            kr_single=True,
        )

    partial = assess(
        {s: (new if s in doc["changed"] else old)["entries"][s] for s in SKUS}
    )
    return {
        "price": blind,
        "hold": held,
        "partial": partial,
        "full": assess(new["entries"]),
    }


def take(binary, levels):
    snapshots = []
    images = {}
    original = trial.calibrate

    def save(panel, sku, limits):
        out = original(panel, sku, limits)
        for raw in out.values():
            images[lab.digest(raw)] = base64.b64encode(zlib.compress(raw, 9)).decode()
        return out

    class Store(server.Store):
        def listing(self):
            p = self.proxy
            if not p.log:
                p.get("prime", self.relative, {}, lab.now() + 1000)
                first = p.log[0]
                return {k: first[k] for k in ("raw", "start", "end")}
            second = not snapshots
            item = echo.read(
                store=STORE,
                approved=self.approved,
                fetch=p.route("regular" if second else "direct"),
                recover=p.route("origin") if second else None,
                consent=lambda: True,
                until_ms=lab.now() + 900,
            )
            need(item and item.attempts == (2 if second else 1))
            snapshots.append(item)
            return {
                "raw": item.raw.decode(),
                "start": item.requested_ms,
                "end": item.observed_ms,
            }

    log = []

    @contextmanager
    def store():
        with server.store(Store) as site, server.proxy(site, binary) as proxy:
            proxy.log = log
            site.proxy = proxy
            yield site

    def decide(doc):
        return choose(doc, log, snapshots[-1])

    with (
        patch.object(shop, "store", store),
        patch.object(trial, "calibrate", save),
        patch.object(trial, "decide", decide),
    ):
        data = trial.take(levels)
    return data | {"lab": sources(), "http": log, "images": images}


def http(doc):
    ids = doc["ids"]
    old, new = doc["groups"]
    log = doc["http"]
    exact([r["state"] for r in log], ["MISS", "HIT", "BYPASS", "DIRECT"])
    exact([r["route"] for r in log], ["prime", "regular", "origin", "direct"])
    exact(log[0]["raw"], log[1]["raw"])
    exact(log[0]["raw"], old["view"]["raw"])
    exact(log[0]["headers"], {})
    tokens = set()
    stamps = []
    for i, r in enumerate(log):
        need(r["status"] == 200 and r["age"] is None)
        need(r["start"] <= r["end"] and (not i or log[i - 1]["end"] <= r["start"]))
        if i:
            token = r["headers"][echo.HEADER]
            exact(r["headers"], echo.headers(token))
            need(token not in tokens)
            tokens.add(token)
            exact(echo.correlated(ids, r["raw"].encode(), token), i > 1)
        if i == 1:
            exact(r["origin"], [])
            need(r["start"] >= doc["switch"])
        else:
            (meta,) = r["origin"]
            need(meta["bytes"] == len(r["raw"].encode()) and meta["modified"])
            stamps.append(meta["modified"])
        if i < 2:
            need(r["cache"] == "public, max-age=30" and r["last_modified"] == stamps[0])
        else:
            need(
                r["cache"] == meta["cache"] == "private, no-store"
                and r["last_modified"] is meta["outgoing"] is None
            )
    for view, r in zip(
        (old["view"], new["view"], doc["last"]), (log[0], log[2], log[3]), strict=True
    ):
        need(view["start"] <= r["start"] <= r["end"] <= view["end"])
        exact(view["raw"], r["raw"])
    need(len(set(stamps)) == 1)
    latest = doc["last"]
    read = echo.Read(
        STORE,
        tuple(sorted(ids.items())),
        latest["start"],
        latest["end"],
        1,
        latest["raw"].encode(),
    )
    exact(doc["answers"], choose(doc, log, read))
    return {
        "unchanged_modified": True,
        "first_bytes": len(log[0]["raw"].encode()),
        "checked_bytes": len(log[2]["raw"].encode()),
        "recovery_ms": new["view"]["end"] - log[1]["start"],
        "direct_ms": latest["end"] - latest["start"],
    }


def verify(doc):
    exact(doc["lab"], sources())
    stats = http(doc)
    templates = {value for row in doc["templates"].values() for value in row.values()}
    need(set(doc["images"]) == templates and len(templates) == 13)
    for key, value in doc["images"].items():
        need(lab.digest(zlib.decompress(base64.b64decode(value, validate=True))) == key)
    exact(doc["sources"], trial.pins())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0)
    a, b = doc["levels"]
    exact(sorted([a, b]), [93000, 96000])
    t = w.num(doc["t"])
    now = w.num(doc["now"])
    need(t <= doc["switch"] < now < t + 1000 and doc["last"]["end"] <= now)
    ids = doc["ids"]
    exact(sorted(ids), list(SKUS))
    exact(
        doc["rows"],
        [{"sku": n, "start_ms": t - 3000, "end_ms": t + 10000} for n in SKUS],
    )
    for kind, edge, due, lo, hi in (
        ("jobs", "start", t - 3000, t - 1800, t),
        ("end_jobs", "end", t + 10000, t + 10500, t + 13000),
    ):
        for name, event in zip(SKUS, doc[kind], strict=True):
            need(
                event["sku"] == name
                and event["edge"] == edge
                and event["due_ms"] == due
                and lo <= event["at"] < hi
            )
    old, new = doc["groups"]
    trial.check_view(doc["last"], ids, t, b)
    exact(doc["changed"], shop.changed(ids, new["view"], old["bills"]))
    exact(doc["changed"], list(SKUS[:3]))
    for group, level, stop in ((old, a, doc["switch"]), (new, b, doc["last"]["start"])):
        trial.check_view(group["view"], ids, t, level)
        for name, bill in zip(SKUS, group["bills"], strict=True):
            shop.receipt(
                bill, name, prev.price(name) - 4000, level, group["view"]["end"], stop
            )
            exact(
                group["entries"][name],
                {
                    "bill": prev.quote(bill),
                    "verified": {
                        "status": "verified",
                        "sku": name,
                        "total": bill["total"],
                        "announced_end_ms": None,
                        "until_ms": t + 5901,
                    },
                    "guard": {"status": "current", "until_ms": t + 5901},
                },
            )
    frames = json.loads(zlib.decompress(base64.b64decode(doc["frames"], validate=True)))
    need(set(frames) == set(SKUS))
    score = {k: {"exact": 0, "wrong": 0, "held": 0} for k in LABELS.values()}
    first = []
    durations = []
    gaps = []
    for name, bill in zip(SKUS, doc["control"], strict=True):
        shop.receipt(bill, name, prev.price(name) - 4000, b, now, t + 3000)
        need(
            set(frames[name]) == set(LABELS)
            and set(doc["templates"][name]) == {"blank", "exact", "wrong"}
        )
        for key, label in LABELS.items():
            sample = frames[name][key]
            proof = screen.grade(sample, t, t + 5000)
            need(proof["covered"] and not proof["unknown"])
            gaps.append(proof["gap_ms"])
            decision = doc["answers"][key][name]
            if decision["status"] != "matched":
                need(key == "hold" and not proof["shown"] and not proof["sends"])
                score[label]["held"] += 1
                continue
            wrong = bill["total"] != decision["total"]
            if wrong:
                need(key == "price" and proof["wrong"] and sample["first"] is None)
                exact(decision["total"], trial.expected(name, a))
                trace = [
                    [start, "exact" if state == "wrong" else state, deltas]
                    for start, state, deltas in sample["trace"]
                ]
                proof = screen.grade(
                    screen._summary(trace) | {"trace": trace, "sends": sample["sends"]},
                    t,
                    t + 5000,
                )
            need(proof["timely"] and proof["first_ms"] < 1000)
            need(
                now
                <= sample["sends"][0][0]
                < min(t + 1000, decision["start_before_ms"])
                and sample["sends"][0][2] <= bill["start"]
            )
            score[label]["wrong" if wrong else "exact"] += 1
            first.append(proof["first_ms"])
            durations.append(proof["ms"])
    exact(
        [[r["exact"], r["wrong"], r["held"]] for r in score.values()],
        [[3, 3, 0], [0, 0, 6], [6, 0, 0], [6, 0, 0]],
    )
    return stats | {
        "score": score,
        "first_ms": [min(first), max(first)],
        "visible_ms": [min(durations), max(durations)],
        "gap_ms": max(gaps),
    }


def pair():
    out = []
    for f, levels in ((FILE, [96000, 93000]), (REPEAT, [93000, 96000])):
        row = json.loads(f.read_bytes())
        exact(row["levels"], levels)
        exact(row["report"], verify(row))
        out.append(row)
    need(out[0]["t"] < out[1]["t"])
    return out


def main(args):
    if args:
        need(len(args) == 2 and args[0] in ("--measure", "--repeat"))
        target, levels = (
            (FILE, [96000, 93000])
            if args[0] == "--measure"
            else (REPEAT, [93000, 96000])
        )
        need(not target.exists())
        doc = take(args[1], levels)
        doc["report"] = verify(doc)
        with target.open("xb") as out:
            out.write((w.encode(doc) + "\n").encode())
        print(doc["report"])
    else:
        for doc in pair():
            print(doc["report"])


if __name__ == "__main__":
    main(sys.argv[1:])
