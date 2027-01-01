"""Compare scheduled starts and witnessed discounts. All I/O stays in a disposable lab."""

import base64
import json
import sys
import tempfile
import zlib
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_catch_renew as renew

from . import catch_notice_shop as markup
from . import catch_seen as prev

server, shop, lab, w, echo, screen = (
    prev.server,
    prev.shop,
    prev.lab,
    prev.w,
    prev.echo,
    prev.screen,
)
live, study, trial, need, exact = (
    prev.prev,
    prev.study,
    prev.trial,
    prev.need,
    prev.exact,
)
SKUS = prev.SKUS[:8]
MODES = ("html", "prior", "dates", "regular")
FILE = prev.FILE.with_name("catch-renew.json")
REPEAT = FILE.with_name("catch-renew-missed.json")
PLAN = prev.PLAN.with_name("catch-renew-plan.ko.md")
PHP = Path(__file__).with_suffix(".php")
HELPER = study.ROOT / "tools/offerwatch_catch_renew.php"
STORE = study.STORE


def worker():
    raw = shop.replace(
        server.worker(),
        b"'echo','tune'",
        b"'prepare','restore','discount','fragments','mask','echo','tune'",
    )
    return shop.replace(
        raw,
        b"$data = ow_echo_run($op);",
        b"require $lab.'/renew.php'; $data = ow_renew_run($op);",
    )


def window():
    return shop.replace(
        prev.parent.window(),
        b"foreach(range(101,110) as $n) {",
        b"foreach(range(101,108) as $n) {",
    )


class Store(server.Store):
    def __init__(self, site, stack):
        lab.shop.woo._check(site)
        for name, source in (("renew.php", PHP), ("renew-helper.php", HELPER)):
            with (site.root / name).open("xb") as out:
                out.write(source.read_bytes())
        raw = window()
        with patch.object(shop, "windows", lambda: raw):
            super().__init__(site, stack)

    def allow(self, ids):
        super().allow(ids)
        self.relative = renew.path(ids)
        (self.lab / "current.query").write_bytes(
            self.relative.partition("?")[2].encode()
        )

    def publish(self, doc):
        (self.lab / "regular.json").write_text(w.encode(doc["regular"] if doc else {}))


def sources():
    return {
        "base": prev.sources(),
        "files": [
            live.trial.digest(p)
            for p in (
                renew.__file__,
                __file__,
                PLAN,
                PHP,
                HELPER,
                markup.bridge.__file__,
            )
        ],
        "worker": lab.digest(worker()),
        "window": lab.digest(window()),
    }


def settings(t):
    return {
        "store": STORE,
        "origin_current": True,
        "kr_single": True,
        "consent": True,
        "limit": 8,
        "watches": {
            n: {"registered_ms": t - 12000, "last_shown_ms": None, "cap": 100000}
            for n in SKUS
        },
    }


def view(site, proxy, guard, until):
    current = renew.read(
        store=STORE,
        approved=site.approved,
        fetch=proxy.route("direct"),
        consent=guard,
        until_ms=until,
    )
    need(current is not None)
    return current


def choices(t, first, prior, pages):
    html = []
    dates = []
    for n, raw in sorted(pages.items()):
        price, sep, script = raw.partition("<script ")
        promotion, unit = markup.bridge.html_price(price)
        eligible = promotion and unit + 4000 <= 100000
        if eligible:
            html.append(n)
        item = markup.reader.product(
            (sep + script).encode(),
            n,
            "http://offerwatch.invalid/?product=notice-" + n[3:],
        )
        need(item["unit"] == unit and item["status"] == "timed")
        if eligible and item["start_ms"] > t - 12000:
            dates.append(n)
    earlier = echo.fare.snapshot(dict(prior.scope), prior.raw)
    witnessed = renew.select(first, now_ms=first.observed_ms, **settings(t))
    return {
        "prior": [n for n in html if earlier[n]["status"] == "no_discount"],
        "dates": dates,
        "html": html,
        "regular": sorted(witnessed["check"]),
    }


def review(doc, first, last):
    opts = settings(doc["t"])
    entries = doc["entries"]
    common = renew.private.review_selected(
        last,
        store=STORE,
        entries=entries,
        now_ms=doc["now"],
        consent=True,
        origin_current=True,
        kr_single=True,
    )
    final = renew.review(
        first,
        last,
        entries={n: entries[n] for n in doc["choices"]["regular"]},
        now_ms=doc["now"],
        **opts,
    )
    exact(final, {n: common[n] for n in final})
    return common


def exercise(site, proxy, boards, db, doc):
    t = doc["t"]

    def invoke(op, data=None):
        return live.device.device(db, op, data)

    config = live.config([], [t])
    config["policy"].update(skus=SKUS, visits=1, grace_ms=900)
    exact(invoke("start", config)["times_ms"], [t])
    site.publish(None)
    live.prior.wait(t - 16800)
    doc["activated"] = site.tick()
    live.prior.wait(t - 11000)
    earlier = view(site, proxy, lambda: True, t - 10000)
    checkpoint = renew.observe(
        earlier, store=STORE, origin_current=True, now_ms=lab.now(), previous=None
    )
    doc["initial"] = prev.parent.view(earlier)
    doc["cart_initial"] = list(site.jobs.map(site.cart, SKUS))
    live.prior.wait(t - 9000)
    doc["reset"] = site._call("restore")
    live.prior.wait(t - 7000)
    if doc["sample"]:
        middle = view(site, proxy, lambda: True, t - 6000)
        checkpoint = renew.observe(
            middle,
            store=STORE,
            origin_current=True,
            now_ms=lab.now(),
            previous=checkpoint,
        )
        doc["middle"] = prev.parent.view(middle)
    doc["cart_middle"] = list(site.jobs.map(site.cart, SKUS))
    site.publish(checkpoint)
    doc["refused"] = site._call("mask")
    live.prior.wait(t - 2800)
    exact(site._call("discount"), doc["ids"])
    start = lab.now()
    size = site._call("fragments")
    pages = (site.lab / "pages.json").read_bytes()
    need(len(pages) == size)
    doc["html"] = w.read(pages)
    doc["html_ms"] = [start, lab.now()]
    for board in boards.values():
        board.start()
    live.prior.wait(t)
    auth = invoke("take")
    need(auth["status"] == "catalog" and auth["path"] == lab.catalog.path(SKUS))
    ticket = {"ticket": auth["ticket"]}

    def guard():
        return invoke("guard", ticket)["status"] == "current"

    first = view(site, proxy, guard, t + 1000)
    exact(
        invoke(
            "scan",
            ticket | {"products": w.read(first.raw), "checked_ms": first.observed_ms},
        ),
        {"status": "checkouts", "skus": SKUS},
    )
    doc["first"] = prev.parent.view(first)
    doc["choices"] = choices(t, first, earlier, doc["html"])
    doc["bills"] = list(site.jobs.map(site.cart, SKUS))
    entries = doc["entries"] = {}
    for b in doc["bills"]:
        data = live.quote(b)
        verified = invoke("quote", ticket | data)
        need(verified["status"] == "verified")
        entries[b["sku"]] = {"bill": data, "verified": verified}
    last = view(site, proxy, guard, t + 1000)
    for row in entries.values():
        row["guard"] = invoke("guard", ticket)
    doc.update(last=prev.parent.view(last), log=proxy.log, now=lab.now())
    doc["review"] = review(doc, first, last)
    for mode in MODES if doc["sample"] else MODES[::-1]:
        for n in doc["choices"][mode]:
            decision = doc["review"][n]
            need(guard() and decision["status"] == "matched")
            board = boards[n]
            stamp = lab.now()
            need(stamp < min(t + 1000, decision["start_before_ms"]))
            ref = live.notify(board.screens[mode], n, decision["total"])
            board.sends[mode].append([stamp, ref, lab.now()])
    doc["oracle"] = list(site.jobs.map(site.cart, SKUS))
    need(lab.now() < t + 3000)
    live.prior.wait(t + 5220)
    frames = {n: board.finish() for n, board in boards.items()}
    doc["frames"] = base64.b64encode(zlib.compress(w.encode(frames).encode())).decode()
    need(invoke("cancel")["status"] == "cancelled" and not guard())
    live.prior.wait(t + 10500)
    doc["closed"] = site.tick()


def take(binary, sample):
    doc = {"sources": sources(), "sample": sample, "images": {}, "templates": {}}
    with ExitStack() as stack:
        db = Path(stack.enter_context(tempfile.TemporaryDirectory())) / "visit.sqlite"
        boards = {}
        for n in SKUS:
            b = boards[n] = stack.enter_context(screen.Screens(MODES))
            with patch.object(
                trial, "expected", lambda name, _: prev.unit(name) + 4000
            ):
                b.images = trial.calibrate(b.screens[MODES[0]], n, [0, 0])
            doc["templates"][n] = {k: lab.digest(raw) for k, raw in b.images.items()}
            for raw in b.images.values():
                doc["images"][lab.digest(raw)] = base64.b64encode(
                    zlib.compress(raw, 9)
                ).decode()
        raw = worker()
        stack.enter_context(patch.object(server, "worker", lambda: raw))
        site = stack.enter_context(server.store(Store))
        proxy = stack.enter_context(server.proxy(site, binary))
        site.tune(96000)
        t = (lab.now() // 1000 + 24) * 1000
        (site.lab / "sale-time.json").write_text(w.encode(t // 1000))
        ids = site._call("prepare")
        site.allow(ids)
        doc.update(ids=ids, t=t)
        exercise(site, proxy, boards, db, doc)
    return doc | {"before": site.before, "after": site.after, "versions": site.versions}


def pair():
    from .catch_renew_review import verify

    docs = []
    for path, sample in ((FILE, True), (REPEAT, False)):
        doc = json.loads(path.read_bytes())
        need(doc["sample"] is sample)
        exact(doc["report"], verify(doc))
        docs.append(doc)
    need(docs[0]["t"] < docs[1]["t"])
    return docs


def main(args):
    if args:
        need(len(args) == 2 and args[0] in ("--measure", "--repeat"))
        path, sample = (FILE, True) if args[0] == "--measure" else (REPEAT, False)
        need(not path.exists())
        doc = take(args[1], sample)
        from .catch_renew_review import verify

        doc["report"] = verify(doc)
        with path.open("xb") as out:
            out.write((w.encode(doc) + "\n").encode())
        print(doc["report"], flush=True)
    else:
        for doc in pair():
            print(doc["report"])


if __name__ == "__main__":
    main(sys.argv[1:])
