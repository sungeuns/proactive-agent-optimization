"""Recheck only the necessary private guest quotes, in small independent groups."""

import base64
import json
import sys
import tempfile
import zlib
from pathlib import Path

from tools import offerwatch_catch_fare_slice as slices

from . import catch_fare_shop as shop

fare, w, need, exact, lab, prev = (
    shop.fare,
    shop.w,
    shop.need,
    shop.exact,
    shop.lab,
    shop.batch.prev,
)
FILE = shop.FILE.with_name("catch-fare-slice.json")
PLAN = shop.PLAN.with_name("catch-fare-slice-plan.ko.md")
LEVELS = [(96000, 96000)] + [
    (a, b) for v in (95000, 94100, 85100) for a, b in ((96000, v), (v, 96000))
]
MODES = ("partial", "full")


def pins():
    return {
        "base": shop.pins(),
        "files": [prev.trial.digest(p) for p in (slices.__file__, __file__, PLAN)],
    }


def args(ids, view, now):
    return {
        "approved": ids,
        "products": w.read(view["raw"].encode()),
        "requested_ms": view["start"],
        "observed_ms": view["end"],
        "now_ms": now,
        "fresh": True,
        "consent": True,
        "kr_single": True,
    }


def select(ids, result, mode):
    if mode == "full":
        return sorted(ids)
    b = {r["sku"]: prev.quote(r) for r in result["initial"]}
    return slices.recheck(bills=b, **args(ids, result["middle"], result["choose"]))[
        "recheck"
    ]


def session(site, ids, mode, change):
    with tempfile.TemporaryDirectory() as tmp:
        (site.lab / "current.query").write_bytes(
            fare.path(ids).partition("?")[2].encode()
        )
        t = lab.now() + 55
        policy = prev.config([], [t])
        policy["policy"].update(visits=1, skus=sorted(ids), grace_ms=2000)

        def invoke(i, op, data=None):
            return prev.device.device(Path(tmp) / f"ticket-{i}", op, data)

        for i in (0, 1):
            exact(invoke(i, "start", policy)["times_ms"], [t])
        prev.prior.wait(t)
        tickets = []
        entries = {}
        row = {"t": t}
        for i in (0, 1):
            auth = invoke(i, "take")
            need(
                auth["status"] == "catalog"
                and auth["path"] == lab.catalog.path(sorted(ids))
            )
            ticket = {"ticket": auth["ticket"]}
            tickets.append(ticket)
            view = site.listing()
            row["middle" if i else "first"] = view
            exact(
                invoke(
                    i,
                    "scan",
                    ticket
                    | {
                        "checked_ms": view["end"],
                        "products": w.read(view["raw"].encode()),
                    },
                ),
                {"status": "checkouts", "skus": sorted(ids)},
            )
            if i:
                row["choose"] = lab.now()
            keys = select(ids, row, mode) if i else sorted(ids)
            carts = list(site.jobs.map(site.cart, keys))
            row["extra" if i else "initial"] = carts
            for b in carts:
                quote = prev.quote(b)
                verified = invoke(i, "quote", ticket | quote)
                need(verified["status"] == "verified")
                entries[b["sku"]] = {"verified": verified, "bill": quote}
            if not i and change is not None:
                site.tune(change)
        if row["extra"]:
            row["last"] = site.listing()
        latest = row.get("last", row["middle"])
        guards = [invoke(i, "guard", ticket) for i, ticket in enumerate(tickets)]
        for s, entry in entries.items():
            entry["guard"] = guards[int(s in keys)]
        row.update(entries=entries, now=lab.now())
        row["answers"] = fare.review(entries=entries, **args(ids, latest, row["now"]))
        row["done"] = lab.now()
        for i in (0, 1):
            need(invoke(i, "cancel")["status"] == "cancelled")
            need(invoke(i, "guard", tickets[i])["status"] == "cancelled")
        return row


def take():
    data = {"sources": pins(), "cases": []}
    with shop.store() as site:
        seed = data["seed"] = shop.big.Store.seed_products(site)
        ids = seed["ids"]
        site.allow(ids)
        for index, (a, b) in enumerate(LEVELS):
            pair = {}
            for mode in MODES[:: 1 if index % 2 else -1]:
                site.tune(a)
                obs = [
                    session(site, group, mode, None if i or a == b else b)
                    for i, group in enumerate(slices.groups(ids))
                ]
                print(
                    a,
                    b,
                    mode,
                    sum(len(o["extra"]) for o in obs),
                    max(o["done"] - o["t"] for o in obs),
                    flush=True,
                )
                pair[mode] = obs
            pair["oracle"] = list(site.jobs.map(site.cart, shop.SKUS))
            data["cases"].append(pair)
    data.update(before=site.before, after=site.after, versions=site.versions)
    return data


def check_view(view, ids, base, level, earliest):
    need(earliest <= view["start"] <= view["end"])
    expected = {}
    for name in ids:
        i = int(name[3:]) - 101
        unit = 95000 - 100 * i
        expected[name] = {
            "sku": name,
            "unit": unit,
            "fee": 0 if unit >= level else 4000,
            "status": "timed",
            "start_ms": (base - 600 - i) * 1000,
            "end_ms": (base + 900 + i) * 1000,
        }
    exact(fare.snapshot(ids, view["raw"].encode()), expected)


def verify(data):
    exact(data["sources"], pins())
    exact(data["before"], data["after"])
    need(data["before"]["orders"] == 0)
    ids = data["seed"]["ids"]
    exact(sorted(ids), shop.SKUS)
    base = data["seed"]["base"]
    end = base * 1000
    results = []
    for index, (case, (a, b)) in enumerate(zip(data["cases"], LEVELS, strict=True)):
        oracle = {x["sku"]: x["total"] for x in case["oracle"]}
        scores = {"from": a, "to": b}
        for mode in MODES[:: 1 if index % 2 else -1]:
            fresh = extra = elapsed = lists = age = changed = 0
            for j, (group, row) in enumerate(
                zip(slices.groups(ids), case[mode], strict=True)
            ):
                t = row["t"]
                need(end < t)
                first = row["first"]
                middle = row["middle"]
                final = row.get("last", middle)
                initial = b if j else a
                check_view(first, group, base, initial, t)
                check_view(middle, group, base, b, first["end"])
                need(middle["end"] <= row["choose"] <= row["now"] <= row["done"])
                selected = select(group, row, mode)
                if selected:
                    check_view(row["last"], group, base, b, row["choose"])
                else:
                    need("last" not in row)
                need(final["end"] <= row["now"])
                entries = {}
                for records, names, start, stop, level in (
                    (
                        row["initial"],
                        sorted(group),
                        first["end"],
                        middle["start"],
                        initial,
                    ),
                    (row["extra"], selected, row["choose"], final["start"], b),
                ):
                    for bill, s in zip(records, names, strict=True):
                        shop.receipt(
                            bill,
                            s,
                            95000 - 100 * (int(s[3:]) - 101),
                            level,
                            start,
                            stop,
                        )
                        entries[s] = {
                            "bill": prev.quote(bill),
                            "guard": {"status": "current", "until_ms": t + 7001},
                            "verified": {
                                "status": "verified",
                                "sku": s,
                                "total": bill["total"],
                                "announced_end_ms": None,
                                "until_ms": t + 7001,
                            },
                        }
                exact(entries, row["entries"])
                answers = fare.review(entries=entries, **args(group, final, row["now"]))
                exact(answers, row["answers"])
                done = fare.review(entries=entries, **args(group, final, row["done"]))
                for name, decision in done.items():
                    age = max(age, row["done"] - entries[name]["bill"]["checked_ms"])
                    if decision["status"] == "matched":
                        exact(decision["total"], oracle[name])
                        fresh += 1
                    else:
                        need(decision["status"] == "stale")
                changed += sum(oracle[r["sku"]] != r["total"] for r in row["initial"])
                extra += len(selected)
                elapsed += row["done"] - t
                lists += 2 + bool(selected)
                end = row["done"]
            scores[mode] = {
                "matched": fresh,
                "changed": changed,
                "extra": extra,
                "peak_age_ms": age,
                "visit_ms": elapsed,
                "lists": lists,
                "rest": lists + 3 * (100 + extra),
            }
        for name, bill in zip(shop.SKUS, case["oracle"], strict=True):
            shop.receipt(
                bill,
                name,
                95000 - 100 * (int(name[3:]) - 101),
                b,
                end,
                (base + 900) * 1000,
            )
        end = max(x["end"] for x in case["oracle"])
        results.append(scores)
    return results


def main(args):
    need(args in ([], ["--measure"]))
    if args:
        need(not FILE.exists())
        data = take()
        saved = {
            "report": verify(data),
            "observations": base64.b64encode(
                zlib.compress(w.encode(data).encode(), 9)
            ).decode(),
        }
        with FILE.open("xb") as f:
            f.write((w.encode(saved) + "\n").encode())
    saved = json.loads(FILE.read_bytes())
    data = json.loads(
        zlib.decompress(base64.b64decode(saved["observations"], validate=True))
    )
    exact(verify(data), saved["report"])
    print(w.encode(saved["report"]))


if __name__ == "__main__":
    main(sys.argv[1:])
