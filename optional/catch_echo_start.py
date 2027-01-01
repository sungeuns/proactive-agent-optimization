"""Compare two local candidate sets using identical reads, cart records and twenty displays."""

import base64
import json
import sys
import tempfile
import zlib
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_catch_echo_private as private

from . import catch_echo as previous
from . import catch_echo_scan as study

server, shop, lab, echo, scan, w = (
    study.server,
    study.shop,
    study.lab,
    study.echo,
    study.scan,
    study.w,
)
prev, screen, trial, need, exact = (
    previous.prev,
    previous.screen,
    previous.trial,
    study.need,
    study.exact,
)
SKUS = study.SKUS[:10]
LANES = ("retain", "rebuild")
FILE = study.FILE.with_name("catch-echo-start.json")
REPEAT = FILE.with_name("catch-echo-start-more.json")
PLAN = study.PLAN.with_name("catch-echo-start-plan.ko.md")
PHP = Path(__file__).with_suffix(".php")


def window():
    raw = shop.replace(shop.windows(), b"96000-1000*$n", b"95000-100*($n-101)")
    return shop.replace(
        raw, b"foreach(range(1,6) as $n) {", b"foreach(range(101,110) as $n) {"
    )


def worker():
    raw = shop.replace(server.worker(), b"'echo','tune'", b"'birth','echo','tune'")
    return shop.replace(
        raw,
        b"$data = ow_echo_run($op);",
        b"require $lab.'/birth.php'; $data = ow_birth_run($op);",
    )


class Store(server.Store):
    def __init__(self, site, stack):
        lab.shop.woo._check(site)
        with (site.root / "birth.php").open("xb") as out:
            out.write(PHP.read_bytes())
        raw = window()
        with patch.object(shop, "windows", lambda: raw):
            super().__init__(site, stack)


def sources():
    return {
        "base": study.sources(),
        "files": [
            prev.trial.digest(p)
            for p in (private.__file__, __file__, PLAN, PHP, trial.__file__)
        ],
        "worker": lab.digest(worker()),
        "window": lab.digest(window()),
    }


def unit(name):
    return 95000 - 100 * SKUS.index(name)


def options(old, limit=10):
    return study.options(SKUS, old, limit)


def view(item):
    return {
        "start": item.requested_ms,
        "end": item.observed_ms,
        "raw": item.raw.decode(),
        "attempts": item.attempts,
    }


def compare(row, read):
    result = {}
    for lane in LANES:
        names = row[lane]
        result[lane] = private.review_selected(
            read,
            store=study.STORE,
            entries={n: row["entries"][n] for n in names},
            now_ms=row["now"],
            consent=True,
            origin_current=True,
            kr_single=True,
        )
    return result


def take(binary, early):
    doc = {"sources": sources(), "early": early, "images": {}, "templates": {}}
    with ExitStack() as stack:
        db = Path(stack.enter_context(tempfile.TemporaryDirectory())) / "visit.db"
        boards = {}
        for name in SKUS:
            board = boards[name] = stack.enter_context(screen.Screens(LANES))
            with patch.object(trial, "expected", lambda sku, _: unit(sku) + 4000):
                board.images = trial.calibrate(board.screens[LANES[0]], name, [0, 0])
            doc["templates"][name] = {
                k: lab.digest(raw) for k, raw in board.images.items()
            }
            for raw in board.images.values():
                doc["images"][lab.digest(raw)] = base64.b64encode(
                    zlib.compress(raw, 9)
                ).decode()
        body = worker()
        stack.enter_context(patch.object(server, "worker", lambda: body))
        site = stack.enter_context(server.store(Store))
        proxy = stack.enter_context(server.proxy(site, binary))
        site.tune(96000)
        t = (lab.now() // 1000 + 14) * 1000
        (site.lab / "birth.json").write_text(w.encode([t // 1000, early]))
        ids = site._call("birth")
        site.allow(ids)
        doc.update(ids=ids, t=t)

        def invoke(op, data=None):
            return prev.device.device(db, op, data)

        config = prev.config([], [t])
        config["policy"].update(skus=SKUS, visits=1, grace_ms=900)
        exact(invoke("start", config)["times_ms"], [t])
        prev.prior.wait(t - 6900)
        doc["early_jobs"] = site.tick()
        proxy.get("prime", site.relative, {}, t - 4000)
        prev.prior.wait(t - 1800)
        doc["later_jobs"] = site.tick()
        for board in boards.values():
            board.start()
        prev.prior.wait(t)
        auth = invoke("take")
        need(auth["status"] == "catalog" and auth["path"] == lab.catalog.path(SKUS))
        ticket = {"ticket": auth["ticket"]}

        def guard():
            return invoke("guard", ticket)["status"] == "current"

        def read(mode, retry=None):
            item = echo.read(
                store=study.STORE,
                approved=ids,
                consent=guard,
                fetch=proxy.route(mode),
                recover=proxy.route(retry) if retry else None,
                until_ms=t + 1000,
            )
            need(item)
            return item

        origin = read("regular", "origin")
        old = study.old_names(ids, proxy.log[1:])
        selected = scan.rebuild(origin, now_ms=lab.now(), **options(old))
        direct = read("direct")
        exact(scan.rebuild(direct, now_ms=lab.now(), **options(old)), selected)
        exact(
            invoke(
                "scan",
                ticket
                | {"products": w.read(origin.raw), "checked_ms": origin.observed_ms},
            ),
            {"status": "checkouts", "skus": SKUS},
        )
        doc.update(
            rebuild=selected["check"],
            retain=sorted(set(old) & set(selected["check"])),
            first=view(origin),
            direct=view(direct),
        )
        bills = list(site.jobs.map(site.cart, selected["check"]))
        entries = {}
        for bill in bills:
            data = prev.quote(bill)
            verified = invoke("quote", ticket | data)
            need(verified["status"] == "verified")
            entries[bill["sku"]] = {"bill": data, "verified": verified}
        final = read("direct")
        for entry in entries.values():
            entry["guard"] = invoke("guard", ticket)
        doc.update(
            entries=entries, last=view(final), log=proxy.log, bills=bills, now=lab.now()
        )
        doc["out"] = compare(doc, final)
        for lane in LANES if early == 1 else LANES[::-1]:
            for name, decision in doc["out"][lane].items():
                need(guard() and decision["status"] == "matched")
                before = lab.now()
                need(before < min(decision["start_before_ms"], t + 1000))
                ref = prev.notify(boards[name].screens[lane], name, decision["total"])
                boards[name].sends[lane].append([before, ref, lab.now()])
        doc["oracle"] = list(site.jobs.map(site.cart, SKUS))
        need(lab.now() < t + 3000)
        prev.prior.wait(t + 5180)
        evidence = {s: b.finish() for s, b in boards.items()}
        doc["frames"] = base64.b64encode(
            zlib.compress(w.encode(evidence).encode())
        ).decode()
        need(invoke("cancel")["status"] == "cancelled" and not guard())
        prev.prior.wait(t + 10500)
        doc["closed"] = site.tick()
    return doc | {"before": site.before, "after": site.after, "versions": site.versions}


def verify(doc):
    exact(doc["sources"], sources())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0)
    t = w.num(doc["t"])
    ids, log, early = doc["ids"], doc["log"], doc["early"]
    exact(sorted(ids), SKUS)
    need(early in (1, 8))
    exact([r["state"] for r in log], ["MISS", "HIT", "BYPASS", "DIRECT", "DIRECT"])
    exact([r["route"] for r in log], ["prime", "regular", "origin", "direct", "direct"])
    exact([len(r["origin"]) for r in log], [1, 0, 1, 1, 1])
    need(
        t - 6900 <= log[0]["start"] <= log[0]["end"] < t - 3000 and t <= log[1]["start"]
    )
    for key, names, edge, due, lo, hi in (
        ("early_jobs", SKUS[:early], "start", t - 8000, t - 6900, log[0]["start"]),
        ("later_jobs", SKUS[early:], "start", t - 3000, t - 1800, t),
        ("closed", SKUS, "end", t + 10000, t + 10500, t + 14000),
    ):
        for job, name in zip(doc[key], names, strict=True):
            exact(job, {"sku": name, "edge": edge, "due_ms": due, "at": job["at"]})
            need(lo <= job["at"] <= hi)
    exact(log[0]["raw"], log[1]["raw"])
    tokens = set()
    for i, r in enumerate(log):
        need(r["start"] <= r["end"] and (not i or log[i - 1]["end"] <= r["start"]))
        if i:
            exact(study.wire(r, ids, tokens), (i > 1, i > 1))
        items = echo.fare.snapshot(ids, r["raw"].encode())
        for k, name in enumerate(SKUS):
            if i > 1 or k < early:
                exact(
                    items[name],
                    {
                        "sku": name,
                        "unit": unit(name),
                        "fee": 4000,
                        "status": "timed",
                        "start_ms": t - (8000 if k < early else 3000),
                        "end_ms": t + 10000,
                    },
                )
            else:
                exact(
                    items[name],
                    {"sku": name, "unit": 120000, "fee": None, "status": "no_discount"},
                )
    now = doc["now"]
    need(t <= now < t + 1000)
    reads = []
    for tag, r, n in zip(("first", "direct", "last"), log[2:], (2, 1, 1), strict=True):
        v = doc[tag]
        exact((v["raw"], v["attempts"]), (r["raw"], n))
        need(t <= v["start"] <= r["start"] <= r["end"] <= v["end"] <= now)
        reads.append(
            echo.Read(
                study.STORE,
                tuple(sorted(ids.items())),
                v["start"],
                v["end"],
                n,
                v["raw"].encode(),
            )
        )
    need(
        doc["first"]["start"] >= log[1]["end"]
        and doc["direct"]["start"] >= doc["first"]["end"]
    )
    first, direct, latest = reads
    old = study.old_names(ids, log[1:])
    exact(doc["retain"], old)
    exact(old, SKUS[:early])
    limited = []
    for cap in (1, 3, 10):
        q = scan.rebuild(first, now_ms=first.observed_ms, **options(old, cap))
        exact(q, scan.rebuild(direct, now_ms=direct.observed_ms, **options(old, cap)))
        limited.append([cap, len(q["check"]), len(set(q["check"]) - set(old))])
        if cap == 10:
            exact(doc["rebuild"], q["check"])
            exact(sorted(q["check"]), SKUS)
    exact(doc["out"], compare(doc, latest))
    for name, b in zip(doc["rebuild"], doc["bills"], strict=True):
        shop.receipt(
            b, name, unit(name), 96000, direct.observed_ms, latest.requested_ms
        )
        exact(
            doc["entries"][name],
            {
                "bill": prev.quote(b),
                "verified": {
                    "sku": name,
                    "status": "verified",
                    "total": unit(name) + 4000,
                    "announced_end_ms": None,
                    "until_ms": t + 5901,
                },
                "guard": {"status": "current", "until_ms": t + 5901},
            },
        )
    images = {img for s in SKUS for img in doc["templates"][s].values()}
    need(images == set(doc["images"]) and len(images) == 21)
    for digest, raw in doc["images"].items():
        need(
            lab.digest(zlib.decompress(base64.b64decode(raw, validate=True))) == digest
        )
    frames = json.loads(zlib.decompress(base64.b64decode(doc["frames"], validate=True)))
    exact(sorted(frames), SKUS)
    first_ms = []
    durations = []
    gaps = []
    report = {k: [] for k in LANES}
    for name, b in zip(SKUS, doc["oracle"], strict=True):
        shop.receipt(b, name, unit(name), 96000, now, t + 3000)
        need(set(frames[name]) == set(LANES))
        for k, sample in frames[name].items():
            proof = screen.grade(sample, t, t + 5000)
            need(proof["covered"] and not proof["unknown"] and not proof["wrong"])
            gaps.append(proof["gap_ms"])
            if name not in doc["out"][k]:
                need(not proof["shown"] and not proof["sends"])
                continue
            answer = doc["out"][k][name]
            need(answer["status"] == "matched" and answer["total"] == b["total"])
            need(proof["timely"] and proof["first_ms"] < 1000)
            need(
                now <= sample["sends"][0][0] < min(t + 1000, answer["start_before_ms"])
                and sample["sends"][0][2] <= b["start"]
            )
            report[k].append(name)
            first_ms.append(proof["first_ms"])
            durations.append(proof["ms"])
    exact(report, {"retain": SKUS[:early], "rebuild": SKUS})
    return {
        "eligible": len(SKUS),
        "retained": len(report["retain"]),
        "rebuilt": len(report["rebuild"]),
        "new": len(set(report["rebuild"]) - set(old)),
        "limited": limited,
        "first_ms": [min(first_ms), max(first_ms)],
        "visible_ms": [min(durations), max(durations)],
        "gap_ms": max(gaps),
    }


def pair():
    out = []
    for f, early in ((FILE, 1), (REPEAT, 8)):
        doc = json.loads(f.read_bytes())
        exact(doc["early"], early)
        exact(doc["report"], verify(doc))
        out.append(doc)
    need(out[0]["t"] < out[1]["t"])
    return out


def main(args):
    if args:
        need(len(args) == 2 and args[0] in ("--measure", "--repeat"))
        target, early = (FILE, 1) if args[0] == "--measure" else (REPEAT, 8)
        need(not target.exists())
        doc = take(args[1], early)
        doc["report"] = verify(doc)
        with target.open("xb") as out:
            out.write((w.encode(doc) + "\n").encode())
        print(doc["report"])
    else:
        for doc in pair():
            print(doc["report"])


if __name__ == "__main__":
    main(sys.argv[1:])
