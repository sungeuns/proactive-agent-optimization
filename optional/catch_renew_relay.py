"""Run the same isolated display experiment through three loopback seller publications."""

import json
import sys
from contextlib import ExitStack
from unittest.mock import patch

from tools import offerwatch_renew_digest as digest

from . import catch_renew_reconnect as prev
from . import catch_renew_relay_wire as wire

run = prev.run
need, exact, now = run.need, prev.exact, prev.now
ROOT = prev.ROOT
FOLDER = ROOT / "artifacts"
PLAN = run.PLAN.with_name("catch-renew-relay-plan.ko.md")
OUTPUT = run.OUTPUT.with_name("catch-renew-relay.json")
METHODS = ("archive", "latest", "active")
MODES = (*run.MODES, "latest")
STORE = run.r.STORE


def sources():
    return [
        run.live.trial.digest(p)
        for p in (
            PLAN,
            __file__,
            digest.__file__,
            prev.__file__,
            wire.__file__,
            wire.lab.__file__,
            wire.meter.__file__,
        )
    ]


def current(item):
    return [
        item.requested_ms,
        item.observed_ms,
        [
            [p["sku"], int(p["prices"]["regular_price"]), int(p["prices"]["price"])]
            for p in run.w.read(item.raw)
        ],
    ]


def publish(panel, name):
    need(name in METHODS)
    if name == "archive":
        return panel
    return digest.publish(panel, store=STORE, latest=name == "latest")


class Channel:
    def __init__(self, stack):
        ctx = stack.enter_context(wire.tls())
        self.sites = {name: stack.enter_context(wire.origin(ctx)) for name in METHODS}
        self.readers = {}
        self.previous = None
        self.records = []
        self.original = run.candidates
        self.pack = run.packet

    def get(self, raw, name):
        begin = now()
        size = self.sites[name].update(raw)
        start = now()
        if name not in self.readers:
            self.readers[name] = self.sites[name].connect()
        actual = self.readers[name].get()
        when = now()
        exact(actual, raw)
        self.records.append([name, begin, start, when, size, actual.decode("ascii")])
        return actual

    def select(self, doc, history, first):
        choices, notes = self.original(doc, history, first)
        rows = [*history, first]
        csv = prev.panel(rows)
        sample = current(first)
        order = METHODS[::-1] if doc["case"] == "B" else METHODS
        replies = {name: self.get(publish(csv, name), name) for name in order}
        private = run.r.settings(doc["t"])["watches"]
        result = digest.review(
            replies["latest"],
            store=STORE,
            latest=True,
            sample=sample,
            watches={s: [r["registered_ms"], r["cap"]] for s, r in private.items()},
            now=now(),
            until=doc["t"] + 10000,
            limit=4,
            consent=True,
        )
        choices["latest"] = result["check"]
        packet = digest.restore(replies["active"], store=STORE, sample=sample)
        exact(packet, digest.cal.pack(replies["archive"]))
        exact(packet, self.pack(rows))
        self.previous = (rows, packet)
        return choices, notes

    def packet(self, rows):
        if self.previous is not None:
            expected, raw = self.previous
            self.previous = None
            need(rows == expected)
            return raw
        msg = self.get(publish(prev.panel(rows), "active"), "active")
        packet = digest.restore(msg, store=STORE, sample=current(rows[-1]))
        exact(packet, self.pack(rows))
        return packet

    def report(self):
        return {
            "records": self.records,
            "cost": {k: v.finish() for k, v in self.sites.items()},
        }


def take(binary, case):
    with ExitStack() as stack:
        channel = Channel(stack)
        stack.enter_context(patch.object(run, "MODES", MODES))
        stack.enter_context(patch.object(run, "candidates", channel.select))
        stack.enter_context(patch.object(run, "packet", channel.packet))
        doc = run.take(binary, case)
        return doc | {"relay": channel.report(), "relay_sources": sources()}


def probe():
    from . import catch_renew_delivery_review as grade

    doc = json.loads(run.OUTPUT.read_bytes())[0]
    rows = list(grade.read_views(doc).values())
    with ExitStack() as stack:
        channel = Channel(stack)
        csv = prev.panel(rows[:4])
        for key in METHODS:
            raw = publish(csv, key)
            channel.get(raw, key)
            channel.get(raw, key)
        report = channel.report()
        for key in METHODS:
            exact(report["cost"][key]["revision"], 1)
        print(report["cost"])
        sample = current(rows[3])
        exact(
            digest.restore(
                digest.publish(csv, store=STORE), store=STORE, sample=sample
            ),
            run.packet(rows[:4]),
        )
        print(json.loads(publish(csv, "latest")))


def main(args):
    if args == ["--probe"]:
        probe()
    elif args:
        need(len(args) == 2 and args[0] == "--measure" and not OUTPUT.exists())
        for case in run.CASES:
            path = FOLDER / f"renew-relay-{case}.json"
            need(not path.exists())
            doc = take(args[1], case)
            with path.open("xb") as f:
                f.write(run.w.encode(doc).encode())
            print(
                case,
                doc["completed"],
                doc["selected"]["latest"],
                doc["relay"]["cost"],
                flush=True,
            )
    else:
        from .catch_renew_relay_review import verify

        print(verify(json.loads(OUTPUT.read_bytes())))


if __name__ == "__main__":
    main(sys.argv[1:])
