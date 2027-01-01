"""Lab-only paired retention experiment on the isolated WooCommerce screen fixture."""

import gzip
import sys
from contextlib import ExitStack
from unittest.mock import patch

from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_history as history

from . import lantern_latch_pulse_paths as paths
from . import lantern_latch_pulse_screen_run as old

need = old.need
SKUS, SERIES, CAPS, PANELS = old.SKUS, old.SERIES, old.CAPS, old.PANELS
SLOTS = 4
ARMS = ("current_html", "history_html", "fixed", "shared")
CASES = (
    (
        "borrow_first",
        (
            [99000, 102000],
            [102000, 102000],
            [100000, 102000],
            [99900, 102000],
            [99000, 102000],
            [98000, 102000],
        ),
        "none",
    ),
    (
        "borrow_second",
        (
            [102000, 98000],
            [102000, 102000],
            [102000, 100000],
            [102000, 99500],
            [102000, 99300],
            [102000, 99000],
        ),
        "none",
    ),
    (
        "simultaneous",
        (
            [99000, 98000],
            [102000, 102000],
            [100000, 100000],
            [99900, 99500],
            [99500, 99000],
            [99000, 98000],
        ),
        "none",
    ),
    (
        "mixed_return",
        (
            [99000, 102000],
            [102000, 102000],
            [100000, 102000],
            [99900, 102000],
            [99500, 101000],
            [99000, 98000],
        ),
        "none",
    ),
    ("both", ([102000, 102000], [99000, 98000]), "none"),
    ("unchanged", ([99000, 98000], [98000, 99000], [99000, 98000]), "none"),
    ("price", ([102000, 102000], [99000, 102000]), "price"),
    ("stock", ([102000, 102000], [99000, 102000]), "stock"),
    ("mixed", ([102000, 102000], [99000, 98000]), "mixed"),
    ("denied", ([102000, 102000], [99000, 98000]), "denied"),
    ("withdraw", ([102000, 102000], [99000, 98000]), "withdraw"),
    ("expired", ([102000, 102000], [99000, 98000]), "expired"),
)
csv = old.csv


def sources():
    return old.sources() | {
        path: old.base.digest((old.ROOT / path).read_bytes())
        for path in (
            "optional/lantern_latch_pulse_pool_screen_run.py",
            "research/lantern-latch-pulse-pool-screen-plan.ko.md",
            "tools/lantern_latch_pulse_history.py",
            "tools/lantern_latch_pulse_pool.py",
            "tools/lantern_latch_pulse_local.py",
        )
    }


def review(device, raw, initial, full, caps, seq, at, after):
    """Only a trusted lab host copies reviewed candidates into a fresh test DB."""
    doc = history.inspect(raw)
    need(doc["seq"] == seq and doc["at"] == at and doc["series"] == SERIES)
    prices = doc["prices"]
    head = p.checkpoint(SERIES, seq, at, prices)
    need(prices == full["prices"] and head == full["head"])
    if not after:
        need(seq == 1 and initial is None)
        return p.enroll(device, SERIES, caps, full, seq), []
    need(after == 1 and seq > after and initial is not None)
    with p.locked(device, "agent") as state:
        need(state["series"] == SERIES and state["caps"] == caps)
        need(not state.get("closed") and not state["pending"])
        first = history.inspect(initial)
        need(state["head"] == p.checkpoint(SERIES, 1, first["at"], first["prices"]))
        need(state["prices"] == first["prices"])
        result = history.review(initial, raw, state["caps"])
        need(result["through"] == seq and result["observed_at_ms"] == at)
        need(result["sent"] is False and result["may_display"] is False)
        pending, unknown = result["pending"], result["unknown"]
        need(not set(unknown).intersection(pending))
        state.update(head=head, prices=prices, pending=pending, unknown=unknown)
        return p.reply(state, "updated"), unknown


class Direct:
    """Capture only the seller's submitted CSV and pass the four bodies in memory."""

    def __init__(self):
        self.raws = []
        self.first = {}

    def observe(self, edit):
        raw = csv(edit)
        self.raws.append(raw)
        return raw

    def make(self, shop_db, after):
        need(after in (0, 1) and bool(self.first) == bool(after))
        docs = paths.make(shop_db, after)
        with p.locked(shop_db, "publisher") as shop:
            full = p.public(shop, 0)
        need(full["head"][0] == after + len(self.raws))
        bodies = {arm: paths.encode(arm, docs[arm]) for arm in ARMS[:2]}
        for policy in ARMS[2:]:
            bodies[policy] = history.publish(
                list(self.raws),
                series=SERIES,
                slots=SLOTS,
                policy=policy,
                previous=self.first.get(policy),
            )
            doc = history.inspect(bodies[policy])
            need(doc["policy"] == policy and doc["slots"] == SLOTS)
        self.raws.clear()
        return bodies, full

    def receive(self, server, publication, devices, series, caps, seq, at, after):
        need(server is self and series == SERIES and caps == CAPS)
        need(set(devices) == set(ARMS) and len(set(devices.values())) == len(ARMS))
        bodies, full = publication
        rows = {}
        for arm in ARMS:
            raw = bodies[arm]
            need(type(raw) is bytes and 0 < len(raw) <= p.LIMIT)
            start = old.now()
            compressed = gzip.compress(raw, compresslevel=6, mtime=0)
            data = gzip.decompress(compressed)
            need(data == raw)
            fetched = old.now()
            if arm in ARMS[:2]:
                doc = paths.decode(arm, data)
                answer = paths.apply(
                    arm, devices[arm], doc, series, caps, seq, at, after
                )
                unknown = []
            else:
                answer, unknown = review(
                    devices[arm], data, self.first.get(arm), full, caps, seq, at, after
                )
                if not after:
                    self.first[arm] = data
            rows[arm] = {
                "start": start,
                "fetched": fetched,
                "end": old.now(),
                "raw": len(data),
                "gzip": len(compressed),
                "sha256": old.base.digest(data),
                "answer": answer,
                "unknown": unknown,
            }
        if after:
            self.first.clear()
        return rows


def measure():
    sig = sources()
    adapter = Direct()
    # Retain the original WP-CLI edits, observation timing, carts, authorization
    # checks, rotating virtual screens, duplicate attempts and frame monitor.
    with (
        patch.dict(old.base.display.PANEL, PANELS),
        patch.object(old.prev, "PANELS", PANELS),
        patch.object(old, "CASES", CASES),
        patch.object(old, "ARMS", ARMS),
        patch.object(old, "csv", adapter.observe),
        patch.object(old, "paths", adapter),
        ExitStack() as stack,
    ):
        screens = [stack.enter_context(old.base.display.desktop()) for _ in ARMS]
        for screen in screens:
            old.prev.calibrate(screen)
        with old.lab.isolated() as site:
            data = {
                "sources": sig,
                "templates": [s.templates for s in screens],
                "before": old.command(site, old.COUNT),
            }
            data["rows"] = old.exercise(site, adapter, screens)
            data["after"] = old.command(site, old.COUNT)
            need(
                data["before"] == data["after"]
                and not adapter.raws
                and not adapter.first
            )
    need(sig == sources())
    return data


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    old.sprint.save(measure())
