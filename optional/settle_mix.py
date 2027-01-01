"""Virtual-timing replay of the shipped Settle client. No live merchant or display."""

import argparse
import hashlib
import io
import json
import statistics
import zipfile
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import handoff_demo as d
from tools import notice, notice_window, settle_kit
from tools import settle as s

ROOT = settle_kit.ROOT
OUT = ROOT / "results/settle-mix.json"
MODES = ("plain", "pace", "guard", "pace+guard", "fixed", "slack", "slack+guard")
WIDTH = (600, 950, 1199, 1200, 1600)
SIG = ("early", "late", "lost")
LIMITS = (450, 850, 1250)
T = d.T


@dataclass(frozen=True)
class Case:
    name: str
    save: int = 0
    estimate: int = 0
    width: int = 1600
    signal: str = "early"
    before: tuple = d.FREE
    after: tuple = d.FIRST

    @property
    def cut(self):
        return self.save + 169 if self.save else 0

    @property
    def marked(self):
        if not self.save or self.signal == "lost":
            return None
        if self.signal == "early":
            return 0
        return 300 if self.name == "late" else 500

    def active(self, now):
        return self.marked is not None and self.marked <= now < self.cut

    def target(self, now):
        return next(
            (
                i
                for i, fee in enumerate(
                    self.after if now >= self.cut else self.before, 10
                )
                if fee == 0
            ),
            0,
        )


FIRST = (
    Case("steady", after=d.FREE),
    Case("urgent", width=600, after=d.FREE),
    Case("raise", 450, 750),
    Case("waive", 450, 750, before=d.FIRST, after=d.FREE),
    Case("block", 450, 750, after=d.ALL),
    Case("open", 450, 750, before=d.ALL, after=d.FREE),
    Case("slow", 1000, 1300),
    Case("short", 1000, 550),
    Case("late", 450, 750, signal="late"),
    Case("lost", 450, 0, signal="lost"),
    Case("cancel", 450, 750, after=d.FREE),
    Case("long", 1000, 2200),
)
CASES = FIRST + tuple(
    Case(f"{w}/{x}/{kind}", x, x + 300, w, kind)
    for w, x, kind in product(WIDTH, LIMITS, SIG)
)


def profiles():
    rows = [
        r
        for b in json.loads((ROOT / "results/notice-window.json").read_bytes())[
            "batches"
        ]
        for r in b["rows"]
    ]
    s.require(
        statistics.median(r["save"][1] - r["save"][0] for r in rows if r.get("save"))
        == 168.5
    )
    out = []
    for r in rows:
        if len(r["traffic"]) == 5 and r.get("attempt"):
            a, _, c, e, f = [v["time"] for v in r["traffic"]]
            out.append(
                [
                    a - r["start"] - 75,
                    r["origin"] - a,
                    c - r["gates"][0][-1],
                    e - c,
                    f - e,
                    r["attempt"] - f,
                ]
            )
    s.require(len(out) == 32)
    return out


class Merchant(d.Shop):
    def __init__(self, case, profile):
        super().__init__(case.before, case.after, case.cut, (0,) * 5, end=32)
        self.case = case
        self.profile = profile
        self.pending = False
        self.hint = 0

    def product(self, i):
        row = super().product(i)
        if self.case.active(self.now) and (
            i == 10 or self.case.name in ("block", "open")
        ):
            self.hint = max(1, min(1501, self.case.estimate - self.now))
            row["extensions"][s.KEY] = {"wait_ms": self.hint}
        return row

    def panel(self):
        return super().panel() | {s.KEY: {"clear": not self.pending}}

    def serve(self, method, *args):
        t = self.now
        self.now += self.profile[len(self.traffic)]
        # Read the list and quote at completion. On final GET include both
        # checks and an internal revision change between them.
        self.pending = (
            self.case.marked is not None
            and t < self.case.cut
            and self.case.marked <= self.now
        )
        result = method(*args)
        self.starts[-1] = t
        self.traffic[-1][0] = T + t
        return result

    def __call__(self, *args):
        return self.serve(super().__call__, *args)

    def again(self, key):
        return self.serve(super().again, key)


class Device:
    """Local owner callback shared by the real Window and Settle reader."""

    def __init__(self, shop, mode):
        self.shop = shop
        self.mode = mode
        self.opened = sum(shop.profile[:2]) + 100
        self.closed = self.opened + shop.case.width
        times = {"clock": lambda: T + self.shop.now, "mono": lambda: self.shop.now}
        if mode in ("pace", "pace+guard"):
            self.gate = notice_window.Window(d.WATCH, self, "pace", **times)
        else:
            self.gate = notice.Gate(d.WATCH, self, "plain", **times)
        self.shown = 0

    def stop(self):
        pass

    def sleep(self, seconds):
        self.shop.now += round(seconds * 1000)

    def owner(self, msg, check):
        if msg["state"] == "confirm-ready":
            return self.gate.confirm()
        s.require(msg["state"] == "wait-ready" and self.shop.now + 100 == self.opened)
        self.shop.now = self.opened
        delay = 0
        if self.mode == "fixed":
            delay = 1000
        elif self.mode.startswith("slack"):
            delay = max(0, min(1000, self.shop.case.width - 450))
        self.shop.now += min(delay, self.shop.case.width)
        ready = self.gate.ready(T + self.opened, T + self.closed)
        if ready is None:
            self.shop.now += 600
            ready = self.gate.ready(T + self.opened, T + self.closed)
        return ready is True

    def deliver(self, result):
        alert = result["alerts"][0]
        s.require(alert["total"] == 100000)
        self.shown = {"LEAD-A": 10, "LEAD-B": 11, "LEAD-C": 12}[alert["sku"]]
        return True


def trial(case, mode, profile):
    s.require(mode in MODES)
    shop = Merchant(case, profile)
    device = Device(shop, mode)
    with (
        TemporaryDirectory() as tmp,
        patch.object(s.c, "millis", lambda: T + shop.now),
        patch.object(s.h, "steady", lambda: shop.now),
    ):
        home = Path(tmp).resolve() / "watch"
        shop.now = -6000
        s.h.begin(home, d.POLICY, "address")
        shop.now = 0
        try:
            result = s.tick(
                home,
                "guard" if mode.endswith("guard") else "plain",
                owner=device.owner,
                factory=lambda _: shop,
                sleep=device.sleep,
            )
        except ValueError:
            s.require(len(shop.traffic) == 5)
            result = {"state": "rejected", "alerts": []}
        shop.now += profile[-1]
        device.gate.deliver(result)
        return [
            shop.hint,
            len(shop.traffic),
            shop.starts[2] if len(shop.starts) > 2 else -1,
            shop.now,
            device.shown,
            result["state"],
        ]


def measure():
    archive = settle_kit.package()
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        for name in z.namelist():
            if name.startswith("tools/") and (ROOT / name).is_file():
                s.require(z.read(name) == (ROOT / name).read_bytes())
    out = {
        "zip": hashlib.sha256(archive).hexdigest(),
        "profiles": profiles(),
        "rows": {},
    }
    for i, case in enumerate(CASES):
        out["rows"][case.name] = {
            m: [trial(case, m, p) for p in out["profiles"]] for m in MODES
        }
        if i % 5 == 0:
            print(i, case.name, flush=True)
    return out


def oracle(case, mode, p):
    """Pure arithmetic for these one-edit fixtures, independent of the client."""
    listing, blank, address, add, final, deliver = p
    opened = listing + blank + 100
    closes = opened + case.width
    guard = mode.endswith("guard")
    hint = min(max(case.estimate - listing, 1), 1501) if case.active(listing) else 0
    base = mode.split("+")[0]
    reserve = {
        "plain": 0,
        "pace": 600 if case.width >= 1200 else 0,
        "guard": 0,
        "fixed": 1000,
        "slack": min(1000, max(case.width - 450, 0)),
    }[base]
    before = opened + min(reserve, case.width)
    if before >= closes or (guard and hint > 1500):
        return [hint, 2, -1, before + deliver, 0, "not-ready"]
    start = max(before, listing + hint if guard else 0)
    quote = start + address
    sku = case.target(quote)
    if sku == 0:
        return [hint, 3, start, quote + deliver, 0, "empty"]
    added = quote + add

    def price(t):
        return (case.before if t < case.cut else case.after)[sku - 10]

    if price(added):
        return [hint, 4, start, added + deliver, 0, "above"]
    check = added + final
    handoff = check + deliver
    uncertain = case.marked is not None and case.marked <= check and added < case.cut
    if (guard and uncertain) or price(check):
        state = "rejected"
    elif case.target(check) != sku:
        state = "reranked"
    elif check >= closes:
        state = "not-ready"
    else:
        state = "checked"
    return [
        hint,
        5,
        start,
        handoff,
        sku if state == "checked" and handoff < closes else 0,
        state,
    ]


def classify(case, row):
    *_, time, shown, _ = row
    if not shown:
        return "miss" if case.target(case.cut) else "silent"
    if case.target(time) != shown:
        return "wrong"
    if case.target(time + 3000) != shown:
        return "later"
    return "hit"


def scores(out, cases, mode):
    counts = dict.fromkeys(
        (
            "hit",
            "miss",
            "wrong",
            "later",
            "silent",
            "requests",
            "eligible",
            "starts",
            "wait_ms",
            "blocked",
            "after_close",
            "room",
            "room_hit",
            "room_error",
        ),
        0,
    )
    for case in cases:
        for p, row in zip(out["profiles"], out["rows"][case.name][mode], strict=True):
            verdict = classify(case, row)
            counts[verdict] += 1
            closes = sum(p[:2]) + 100 + case.width
            counts["after_close"] += row[2] >= closes
            if case.target(case.cut) and case.cut + 450 <= closes:
                counts["room"] += 1
                counts["room_hit"] += verdict == "hit"
                counts["room_error"] += verdict in ("wrong", "later")
            counts["eligible"] += bool(case.target(case.cut))
            counts["requests"] += row[1]
            counts["blocked"] += row[-1] == "rejected"
            if row[2] >= 0:
                counts["starts"] += 1
                counts["wait_ms"] += row[2] - sum(p[:2]) - 100
    return counts


def summarize(out):
    from collections import Counter

    s.require(out["profiles"] == profiles())
    s.require(
        out["zip"] == "f3f7326afcf098a1646799d51d45a3701158d2d83d19e59606911a0c6d0d7e4f"
    )
    s.require(set(out["rows"]) == {c.name for c in CASES})
    for case in CASES:
        modes = out["rows"][case.name]
        s.require(set(modes) == set(MODES))
        for mode, rows in modes.items():
            for p, r in zip(out["profiles"], rows, strict=True):
                calc = oracle(case, mode, p)
                if r != calc:
                    raise ValueError((case.name, mode, p, r, calc))
    extra = CASES[len(FIRST) :]
    groups = {"first": FIRST, "extra": extra}
    groups.update({str(w): [c for c in extra if c.width == w] for w in WIDTH})
    groups.update({v: [c for c in extra if c.signal == v] for v in SIG})
    stats = {}
    for name, cases in groups.items():
        per = {m: scores(out, cases, m) for m in MODES}
        pairs = {}
        for ref in ("pace", "guard", "slack"):
            counts = Counter()
            for c in cases:
                arms = out["rows"][c.name]
                for a, b in zip(arms[ref], arms["pace+guard"], strict=True):
                    counts[classify(c, a) + ">" + classify(c, b)] += 1
            pairs[ref] = dict(counts)
        stats[name] = {"arms": per, "to_mix": pairs}
    return stats


def verify(data):
    stats = summarize(data)
    s.require(stats == data["summary"])
    return stats


def save(out):
    out["summary"] = summarize(out)
    OUT.write_text(json.dumps(out, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        save(measure())
    stats = verify(json.loads(OUT.read_bytes()))
    for group in ("first", "extra"):
        print(group, stats[group]["arms"])
