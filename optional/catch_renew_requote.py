"""One previously unsent SKU. Re-check shipping before a real isolated desktop alert."""

import base64
import json
import sys
import tempfile
import zlib
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_delivery as run

r, d, need, exact, w = run.r, run.delivery, run.need, run.exact, run.w
now, wait = run.lab.now, run.wait
SKU = run.SKUS[0]
FILE = run.OUTPUT.with_name("catch-renew-requote.json")
PLAN = run.PLAN.with_name("catch-renew-requote-plan.ko.md")


def sources():
    return {
        "base": run.sources(),
        "files": [run.live.trial.digest(p) for p in (PLAN, __file__)],
    }


def options(t):
    return {
        "watches": {SKU: r.settings(t)["watches"][SKU]},
        "until_ms": t + 14000,
        "consent": True,
        "kr_single": True,
    }


def live(site, proxy, board, root, doc):
    t = doc["t"]
    db1, db2 = root / "quick.db", root / "later.db"
    watches = db1, db2
    devices = [root / (k + ".sqlite") for k in ("original", "quick", "later")]

    def start(path, at):
        config = run.live.config([], [at])
        config["policy"].update(skus=run.SKUS, visits=1, grace_ms=900)
        exact(run.live.device.device(path, "start", config)["times_ms"], [at])

    for file, offset in zip(devices, [0, 1200, 6500], strict=True):
        start(file, t + offset)
    wait(t - 16800)
    doc["activated"] = site.tick()
    wait(t - 12000)
    for path in watches:
        d.open_watch(path, approved=site.approved, **run.BASE, **options(t))
    wait(t - 11000)
    history = [run.observe(site, proxy, t - 10000)]
    doc["initial"] = run.as_dict(history[0])
    doc["initial_cart"] = site.cart(SKU)
    wait(t - 8300)
    site._call("early")
    wait(t - 7000)
    history.append(run.observe(site, proxy, t - 6000))
    doc["normal"] = run.as_dict(history[-1])
    doc["normal_cart"] = site.cart(SKU)
    wait(t - 2750)
    site._call("discount")
    board.start()

    def visit(i, at, paths):
        db = devices[i]

        def invoke(op, data=None):
            return run.live.device.device(db, op, data)

        wait(at)
        auth = invoke("take")
        need(
            auth["status"] == "catalog"
            and auth["path"] == run.lab.catalog.path(run.SKUS)
        )
        ticket = {"ticket": auth["ticket"]}

        def guard():
            return invoke("guard", ticket)["status"] == "current"

        current = run.observe(site, proxy, at + 1000, guard)
        data = run.packet([*history, current])
        row = {"at": at, "first": run.as_dict(current), "packet": data.decode()}
        exact(
            invoke(
                "scan",
                ticket
                | {"products": w.read(current.raw), "checked_ms": current.observed_ms},
            ),
            {"status": "checkouts", "skus": run.SKUS},
        )
        cards = []
        for path in paths:
            fn = (
                run.new_process
                if i
                else lambda action, *args, **kwargs: action(*args, **kwargs)
            )
            result = fn(d.claim, path, current, data, limit=1, **run.BASE, **run.TRUST)
            exact(result["check"], [] if i == 2 else [SKU])
            cards.append(result["ticket"])
        row["claimed"] = now()
        if i == 2:
            exact(cards, [None])
            row["checked"] = []
            return row, None
        bill = row["bill"] = site.cart(SKU)
        detail = run.live.quote(bill)
        verified = invoke("quote", ticket | detail)
        if i == 0:
            site.tune(95000)
            row["changed"] = now()
        last = run.observe(site, proxy, at + 1000, guard)
        row["last"] = run.as_dict(last)
        entries = row["entries"] = {
            SKU: {
                "bill": detail,
                "verified": verified,
                "guard": invoke("guard", ticket),
            }
        }
        answers = []
        for path, card in zip(paths, cards, strict=True):
            answers.append(
                d.arm(
                    path,
                    current,
                    data,
                    last,
                    run.packet([*history, last]),
                    entries=entries,
                    ticket=card,
                    **run.BASE,
                    **run.TRUST,
                )
            )
        row["armed"] = now()
        row["answers"] = answers
        if i == 0:
            exact(answers, [{SKU: {"status": "hold"}}] * 2)
            for path, card in zip(paths, cards, strict=True):
                d.finish(path, receipts={}, ticket=card, consent=True, **run.BASE)
        else:
            a = answers[0][SKU]
            need(a["status"] == "matched" and a["total"] == 95000)
            need(
                guard()
                and d.once(paths[0], ticket=cards[0], sku=SKU, consent=True, **run.BASE)
            )
            begin = now()
            ref = run.live.notify(board.screens["quick"], SKU, a["total"])
            board.sends["quick"].append([begin, ref, now()])
            row["oracle"] = site.cart(SKU)
        return row, cards[0]

    doc["first"], _ = visit(0, t, watches)
    doc["retry"], token = visit(1, t + 1200, [db1])
    wait(t + 6310)
    frames = board.finish()
    doc["frames"] = frames
    f = frames["quick"]
    receipts = run.evidence({SKU: {"packet": f}}, doc["retry"]["answers"][0], t + 1200)
    doc["completed"] = d.finish(
        db1, receipts=receipts, ticket=token, consent=True, **run.BASE
    )
    doc["completed_ms"] = now()
    doc["late"], _ = visit(2, t + 6500, [db2])
    for path in watches:
        d.cancel(path, **run.BASE)
    for device in devices:
        exact(run.live.device.device(device, "cancel")["status"], "cancelled")
    wait(t + 10500)
    doc["closed"] = site.tick()
    doc["log"] = proxy.log


def take(binary):
    doc = {"sources": sources()}
    with ExitStack() as stack:
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        board = stack.enter_context(r.screen.Screens(["hold", "quick"]))
        with patch.object(
            r.trial, "expected", lambda _, level: 99000 if level == 96000 else 95000
        ):
            board.images = r.trial.calibrate(
                board.screens["quick"], SKU, [96000, 95000]
            )
        doc["images"] = {
            k: base64.b64encode(zlib.compress(raw, 9)).decode()
            for k, raw in board.images.items()
        }
        raw = run.worker()
        stack.enter_context(patch.object(r.server, "worker", lambda: raw))
        site = stack.enter_context(r.server.store(run.Store))
        proxy = stack.enter_context(r.server.proxy(site, binary))
        site.tune(96000)
        t = (now() // 1000 + 24) * 1000
        (site.lab / "returns.json").write_text(w.encode([t // 1000, "fare"]))
        ids = site._call("prepare")
        site.allow(ids)
        doc.update(t=t, ids=ids)
        live(site, proxy, board, root, doc)
    return doc | {"before": site.before, "after": site.after, "versions": site.versions}


if __name__ == "__main__":
    if sys.argv[1:]:
        need(len(sys.argv) == 3 and sys.argv[1] == "--measure" and not FILE.exists())
        doc = take(sys.argv[2])
        with FILE.open("xb") as out:
            out.write((w.encode(doc) + "\n").encode())
        print(doc["completed"])
    else:
        from .catch_renew_requote_review import verify

        print(verify(json.loads(FILE.read_bytes())))
