"""Equal-budget second visits. Local synthetic sales and isolated notification daemons."""

import base64
import json
import multiprocessing
import sys
import tempfile
import zlib
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_catch_seen as seen

from . import catch_echo_start as parent
from . import receipt_native as native

server, shop, lab, echo, w = (
    parent.server,
    parent.shop,
    parent.lab,
    parent.echo,
    parent.w,
)
prev, screen, trial, need, exact = (
    parent.prev,
    parent.screen,
    parent.trial,
    parent.need,
    parent.exact,
)
study = parent.study
SKUS = study.SKUS[:20]
MODES = ["deadline", "price", "history"]
BASE = {"scope": "lab-consent", "store": study.STORE}
OK = BASE | {"consent": True, "origin_current": True, "kr_single": True}
PLAN = study.PLAN.with_name("catch-seen-plan.ko.md")
FILE = study.FILE.with_name("catch-seen.json")
REPEAT = FILE.with_name("catch-seen-more.json")
PHP = Path(__file__).with_suffix(".php")


def window():
    return shop.replace(
        parent.window(),
        b"foreach(range(101,110) as $n) {",
        b"foreach(range(101,120) as $n) {",
    )


def worker():
    raw = shop.replace(server.worker(), b"'echo','tune'", b"'schedule','echo','tune'")
    return shop.replace(
        raw,
        b"$data = ow_echo_run($op);",
        b"require $lab.'/seen.php'; $data = ow_seen_run($op);",
    )


class Store(server.Store):
    def __init__(self, site, stack):
        lab.shop.woo._check(site)
        with (site.root / "seen.php").open("xb") as out:
            out.write(PHP.read_bytes())
        raw = window()
        with patch.object(shop, "windows", lambda: raw):
            super().__init__(site, stack)


def sources():
    return {
        "base": parent.sources(),
        "files": [
            prev.trial.digest(p)
            for p in (seen.__file__, __file__, PLAN, PHP, native.__file__)
        ],
        "worker": lab.digest(worker()),
        "window": lab.digest(window()),
    }


def unit(name):
    return 95000 - 100 * SKUS.index(name)


def baseline(mode, item, now):
    queue = seen.scan.rebuild(item, now_ms=now, **study.options(SKUS, SKUS, 10))
    if mode == "deadline":
        return queue["check"]
    products = echo.fare.snapshot(dict(item.scope), item.raw)
    return sorted(
        queue["check"] + queue["deferred"], key=lambda n: products[n]["unit"]
    )[:10]


def options(ids, t):
    return BASE | {
        "approved": ids,
        "watches": SKUS,
        "cap": 100000,
        "until_ms": t + 35000,
        "budget": 30,
        "consent": True,
        "kr_single": True,
        "retry_missed": True,
    }


def order(n):
    return ["first"] + (MODES if n == 9 else MODES[::-1])


def blocked(n):
    return SKUS[n:10] + SKUS[10 : 10 + n]


def analyze(row):
    t = row["at"]
    frames = json.loads(zlib.decompress(base64.b64decode(row["frames"], validate=True)))
    exact(sorted(frames), SKUS)
    outcomes = {}
    gaps = []
    for name, sample in frames.items():
        proof = screen.grade(sample, t, t + 5000)
        need(proof["covered"] and not proof["unknown"] and not proof["wrong"])
        gaps.append(proof["gap_ms"])
        if name not in row["names"]:
            need(not proof["shown"] and not proof["sends"])
            continue
        a = row["out"][name]
        need(a["status"] == "matched" and a["total"] == unit(name) + 4000)
        ((begin, ref, end),) = sample["sends"]
        need(row["now"] <= begin <= end < min(t + 1000, a["start_before_ms"]))
        if name in row["withdraw"]:
            r = row["withdraw"][name]
            exact(r["queue"], [[0, 1], [0, 0], [0, 0]])
            need(
                r["id"] == ref
                and end <= r["at"] <= r["clear"] < t + 3000
                and not proof["shown"]
            )
            outcomes[name] = {
                "status": "missed",
                "withdrawn": True,
                "cleared_ms": r["clear"],
            }
        else:
            need(proof["timely"] and proof["first_ms"] < 1000)
            outcomes[name] = {
                "status": "visible",
                "total": a["total"],
                "first_ms": sample["first"],
                "last_ms": sample["last"],
                "clear_ms": sample["clear"],
            }
    return outcomes, max(gaps)


def visit(site, proxy, boards, folder, pool, mode, t, paused):
    db = folder / (mode + ".db")
    mem = folder / "watch.db"
    use = mode in ("history", "first")

    def call(fn, *args, **kwargs):
        if mode == "history":
            return pool.submit(fn, mem, *args, **kwargs).result(timeout=3)
        return fn(mem, *args, **kwargs)

    def invoke(op, data=None):
        return prev.device.device(db, op, data)

    config = prev.config([], [t])
    config["policy"].update(skus=SKUS, visits=1, grace_ms=900)
    exact(invoke("start", config)["times_ms"], [t])
    for name, board in boards.items():
        if name in paused:
            board.screens["slot"].pause(True)
        board.start()
    prev.prior.wait(t)
    auth = invoke("take")
    need(auth["status"] == "catalog" and auth["path"] == lab.catalog.path(SKUS))
    ticket = {"ticket": auth["ticket"]}

    def guard():
        return invoke("guard", ticket)["status"] == "current"

    def read():
        item = echo.read(
            store=study.STORE,
            approved=site.approved,
            consent=guard,
            fetch=proxy.route("direct"),
            until_ms=t + 1000,
        )
        need(item)
        return item

    first = read()
    exact(
        invoke(
            "scan",
            ticket | {"products": w.read(first.raw), "checked_ms": first.observed_ms},
        ),
        {"status": "checkouts", "skus": SKUS},
    )
    row = {"at": t, "first": parent.view(first), "mode": mode, "withdraw": {}}
    if use:
        result = call(seen.claim, first, **OK, limit=20 if mode == "first" else 10)
        token = result.pop("ticket")
        row["selection"] = result
        names = result["check"]
    else:
        names = baseline(mode, first, lab.now())
    row["names"] = names
    need(len(names) == (20 if mode == "first" else 10))
    bills = list(site.jobs.map(site.cart, names))
    entries = {}
    for bill in bills:
        data = prev.quote(bill)
        verified = invoke("quote", ticket | data)
        need(verified["status"] == "verified")
        entries[bill["sku"]] = {"bill": data, "verified": verified}
    final = read()
    for entry in entries.values():
        entry["guard"] = invoke("guard", ticket)
    row.update(bills=bills, entries=entries, last=parent.view(final), now=lab.now())
    if use:
        out = call(seen.arm, final, **OK, ticket=token, entries=entries)
    else:
        out = seen.private.review_selected(
            final,
            store=study.STORE,
            entries=entries,
            now_ms=row["now"],
            consent=True,
            origin_current=True,
            kr_single=True,
        )
    row["out"] = out
    for name, a in out.items():
        need(guard() and a["status"] == "matched")
        if use:
            need(call(seen.guard, **BASE, ticket=token, sku=name, consent=True))
        board = boards[name]
        begin = lab.now()
        need(begin < min(t + 1000, a["start_before_ms"]))
        ref = prev.notify(board.screens["slot"], name, a["total"])
        board.sends["slot"].append([begin, ref, lab.now()])
    row["oracle"] = list(site.jobs.map(site.cart, SKUS))
    for name in paused:
        panel = boards[name].screens["slot"]
        ref = boards[name].sends["slot"][0][1]
        before = lab.now()
        waiting = native.queue(panel)
        panel.close(ref)
        after = native.queue(panel)
        panel.pause(False)
        row["withdraw"][name] = {
            "queue": [waiting, after, native.queue(panel)],
            "id": ref,
            "at": before,
            "clear": lab.now(),
        }
    need(lab.now() < t + 3000)
    prev.prior.wait(t + 5180)
    frames = {n: b.finish()["slot"] for n, b in boards.items()}
    row["frames"] = base64.b64encode(zlib.compress(w.encode(frames).encode())).decode()
    outcomes, _ = analyze(row)
    if use:
        row["completed"] = call(
            seen.finish, **BASE, consent=True, ticket=token, outcomes=outcomes
        )
    need(invoke("cancel")["status"] == "cancelled" and not guard())
    return row


def take(binary, n):
    doc = {
        "sources": sources(),
        "early": n,
        "images": {},
        "templates": {},
        "visits": [],
    }
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        mem = folder / "watch.db"
        boards = {}
        for name in SKUS:
            board = boards[name] = stack.enter_context(screen.Screens(("slot",)))
            with patch.object(trial, "expected", lambda sku, _: unit(sku) + 4000):
                board.images = trial.calibrate(board.screens["slot"], name, [0, 0])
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
        t = (lab.now() // 1000 + 12) * 1000
        (site.lab / "schedule.json").write_text(w.encode(t // 1000))
        ids = site._call("schedule")
        site.allow(ids)
        doc.update(ids=ids, t=t)
        seen.open_watch(mem, **options(ids, t))
        prev.prior.wait(t - 1800)
        doc["start_jobs"] = site.tick()
        pool = None
        for i, mode in enumerate(order(n)):
            at = t + 7500 * i
            prev.prior.wait(at - 900)
            row = visit(
                site, proxy, boards, folder, pool, mode, at, blocked(n) if not i else []
            )
            doc["visits"].append(row)
            if i == 0:
                pool = stack.enter_context(
                    ProcessPoolExecutor(
                        1, mp_context=multiprocessing.get_context("spawn")
                    )
                )
                doc["reopen"] = pool.submit(seen.status, mem, **BASE).result(timeout=3)
                exact(doc["reopen"], row["completed"])
        doc["cancel"] = seen.cancel(mem, **BASE)
        doc["log"] = proxy.log
        prev.prior.wait(t + 34500)
        doc["closed"] = site.tick()
    return doc | {"before": site.before, "after": site.after, "versions": site.versions}


def pair():
    from .catch_seen_review import verify

    docs = []
    for f, n in ((FILE, 9), (REPEAT, 1)):
        doc = json.loads(f.read_bytes())
        exact(doc["early"], n)
        exact(doc["report"], verify(doc))
        docs.append(doc)
    need(docs[0]["t"] < docs[1]["t"])
    return docs


def main(args):
    if args:
        need(len(args) == 2 and args[0] in ("--measure", "--repeat"))
        target, n = (FILE, 9) if args[0] == "--measure" else (REPEAT, 1)
        need(not target.exists())
        doc = take(args[1], n)
        from .catch_seen_review import verify

        doc["report"] = verify(doc)
        with target.open("xb") as out:
            out.write((w.encode(doc) + "\n").encode())
        print(doc["report"], flush=True)
    else:
        for doc in pair():
            print(doc["report"])


if __name__ == "__main__":
    main(sys.argv[1:])
