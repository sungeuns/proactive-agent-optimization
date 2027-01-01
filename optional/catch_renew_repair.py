"""A clocked comparison with a damaged copy of an independently archived price panel."""

import json
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_repair as seller

from . import catch_renew_delivery as run

PLAN = run.PLAN.with_name("catch-renew-repair-plan.ko.md")
OUTPUT = run.OUTPUT.with_name("catch-renew-repair.json")
FOLDER = OUTPUT.parents[2] / "artifacts"
MODES = ("html", "amount", "witness", "strict", "markup", "packet")
now, need, exact = run.lab.now, run.need, run.exact


def sources():
    return [run.live.trial.digest(p) for p in (PLAN, __file__, seller.__file__)]


def frame(item):
    rows = []
    for x in run.w.read(item.raw):
        prices = x["prices"]
        rows.append(
            [x["sku"], int(prices["regular_price"]), int(prices["price"]), x["on_sale"]]
        )
    return seller.frame(item.requested_ms, item.observed_ms, rows)


def corrupt(case, i, body):
    if i not in (1, 2):
        return body
    a, b, rows = seller.decode(body)
    low, high, later, other = (
        (102, 107, 103, 101) if case == "B" else (101, 108, 104, 102)
    )
    if i == 1:
        rows = [x for x in rows if x[0] != f"WX-{low}"]
    for row in rows:
        if row[0] in {f"WX-{n}" for n in ([later] if i == 1 else [high, other])}:
            need(row[3] is True)
            row[2] = row[1]
    return seller.frame(a, b, rows)


def manifest(t, slots):
    return [t - 16000, run.SKUS, slots]


def choices(doc, first, damaged, repaired, money):
    t = doc["t"]
    opts = {"since": t - 12000, "review": t}
    units = {}
    for sku, text in doc["html"].items():
        sale, unit = run.r.markup.bridge.html_price(text.partition("<script ")[0])
        need(sale and unit + 4000 <= 100000)
        units[sku] = unit

    def order(names):
        return sorted(names, key=lambda n: (units[n], n))[:4]

    def candidates(raw, strict):
        decision, packet = seller.read(raw, **opts, strict=strict)
        linked = run.delivery.bind(
            first, packet, store=run.r.STORE, origin_current=True
        )
        pick = run.r.renew.select(
            linked,
            store=run.r.STORE,
            **run.TRUST,
            watches=run.r.settings(t)["watches"],
            limit=4,
            now_ms=first.observed_ms,
        )
        exact(pick["check"], order(decision["check"]))
        return pick["check"]

    _, fixed = seller.read(repaired, **opts)
    observations = {
        n: {"id": doc["ids"][n], "from_ms": ev[0], "to_ms": ev[1], "unit": ev[2]}
        for n, _, _, *ev in json.loads(fixed)[2]
        if ev
    }
    html = run.visible.markup(observations)
    visible = run.visible.parse(html, doc["ids"])
    names = [
        n
        for n, v in visible.items()
        if v["from_ms"] > t - 12000
        and v["to_ms"] < first.requested_ms
        and v["unit"] > units[n]
    ]
    return {
        "html": order(units),
        "amount": candidates(money, False),
        "witness": candidates(damaged, False),
        "strict": candidates(damaged, True),
        "markup": order(names),
    }, html.decode()


class Local:
    def __init__(self, folder, case):
        self.folder = folder
        self.case = case
        self.slots = []
        self.copies = []
        self.record = {"written": [], "fetch": [], "checks": []}
        self.t = None
        self.restored = {}

    def save(self, item):
        i = len(self.slots)
        payload = frame(item)
        path = self.folder / f"{i}.json"
        with path.open("xb") as f:
            f.write(payload)
        self.slots.append([item.requested_ms, item.observed_ms, seller.digest(payload)])
        self.record["written"].append(now())
        self.copies.append(corrupt(self.case, i, payload))
        return item

    def fetch(self, i):
        begin = now()
        data = (self.folder / f"{i}.json").read_bytes()
        self.restored[i] = data
        self.record["fetch"].append([i, begin, now(), len(data)])
        return data

    def select(self, doc, history, first):
        self.t = doc["t"]
        need(len(self.copies) == 4)
        scope = manifest(self.t, self.slots)
        damaged, before = seller.resolve(scope, self.copies, None)
        fixed, after = seller.resolve(scope, self.copies, self.fetch)
        nominal = []
        for blob in self.copies:
            a, b, rows = seller.decode(blob)
            nominal.append(
                seller.frame(a, b, [[n, r, u, u < r] for n, r, u, _ in rows])
            )
        money, _ = seller.resolve(
            manifest(self.t, [[a, b, None] for a, b, _ in self.slots]), nominal, None
        )
        self.record["money"] = money.decode()
        self.record.update(damaged=damaged.decode(), before=before, after=after)
        for i, (_, status, _) in enumerate(after):
            if status == "restored":
                # Cache the verified bytes, so re-checks need no second archive lookup.
                self.copies[i] = self.restored[i]
        self.first = fixed
        return choices(doc, first, damaged, fixed, money)

    def packet(self, readings):
        need(readings[-1].requested_ms == self.slots[-1][0])
        body, log = seller.resolve(manifest(self.t, self.slots), self.copies, None)
        need(all(x[1] == "ok" for x in log))
        if not self.record["checks"]:
            need(body == self.first)
        choice, result = seller.read(body, since=self.t - 12000, review=self.t)
        need(not choice["uncertain"])
        self.record["checks"].append([now(), body.decode()])
        return result


def take(binary, case):
    original = run.observe
    with ExitStack() as stack:
        lab = Local(Path(stack.enter_context(tempfile.TemporaryDirectory())), case)
        stack.enter_context(
            patch.object(run, "observe", lambda *a: lab.save(original(*a)))
        )
        stack.enter_context(patch.object(run, "candidates", lab.select))
        stack.enter_context(patch.object(run, "packet", lab.packet))
        stack.enter_context(patch.object(run, "MODES", MODES))
        doc = run.take(binary, case)
    return doc | {"pilot": sources(), "repair": lab.record}


def main(args):
    if args:
        need(len(args) == 2 and args[0] == "--measure" and not OUTPUT.exists())
        for case in run.CASES:
            target = FOLDER / f"renew-repair-{case}.json"
            need(not target.exists())
            doc = take(args[1], case)
            with target.open("xb") as f:
                f.write(run.w.encode(doc).encode())
            print(
                case,
                doc["completed"],
                doc["selected"],
                doc["armed_ms"] - doc["t"],
                flush=True,
            )
        return
    from .catch_renew_repair_review import verify

    print(verify(json.loads(OUTPUT.read_bytes())))


if __name__ == "__main__":
    main(sys.argv[1:])
