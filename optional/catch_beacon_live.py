"""Live isolated Woo publish -> buyer cart -> six independent virtual displays."""

import base64
import hashlib
import json
import sys
import tempfile
import zlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import catch_beacon as replay
from . import catch_beacon_woo as lab
from . import catch_ledger_screen as prior

b, flow, woo, screen = replay.b, replay.flow, lab.ledger, prior.screen
ROOT, need, exact = lab.ROOT, lab.need, lab.exact
FILE = ROOT / "results/measured/catch-beacon-live.json"
LANES = {
    mode + "-" + intent: (mode, intent)
    for mode in ("cached", "head", "origin")
    for intent in woo.INTENTS
}
N = 13


def sources():
    return {
        "lab": lab.sources(),
        "adapter": replay.sources(),
        "display": prior.sources(),
        "test": lab.digest(Path(__file__).read_bytes()),
    }


def notify(panel, amount):
    import dbus

    panel.check()
    return int(
        panel.notify.Notify(
            "OfferWatch",
            dbus.UInt32(0),
            "",
            "OfferWatch   /   OW-LEDGER-01",
            f"배송비 포함 {amount:,}원",
            dbus.Array([], signature="s"),
            dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
            dbus.Int32(3500),
            timeout=2,
        )
    )


def calibrate(panel, price):
    blank = panel.stable()
    images = {"blank": panel.pixels()}
    for mark, amount in (("exact", price), ("wrong", price + 1), ("exact", price)):
        ref = notify(panel, amount)
        value = panel.stable(blank)
        pix = panel.pixels()
        need(
            images.setdefault(mark, pix) == pix
            and hashlib.sha256(pix).hexdigest() == value
        )
        panel.close(ref)
        need(panel.stable(value) == blank)
    need(len(set(images.values())) == 3)
    return images


class Vendor:
    def __init__(self, site):
        self.site = site
        self.calls = []

    def read(self, op, *args):
        before = screen.now()
        value = self.site.cart(*args) if op == "cart" else self.site.read(op)
        self.calls.append([op, before, screen.now(), value])
        return value

    def head(self):
        return self.read("head")

    def offer(self):
        return self.read("offer")

    def cart(self, sku, qty, code):
        need(sku == lab.SCOPE["sku"])
        bill = self.read("cart", qty, code)
        return {
            "sku": sku,
            "qty": bill["qty"],
            "code": bill["code"],
            "total": bill["total"],
            "applied": bill["ok"],
            "stock": bill["ok"],
            "checked_ms": bill["end"],
        }


def take():
    doc = {"sources": sources(), "templates": {}, "waves": []}
    with (
        tempfile.TemporaryDirectory() as folder,
        lab.store() as site,
        screen.Screens(LANES) as boards,
        ThreadPoolExecutor(max_workers=6) as pool,
    ):
        db = {k: Path(folder) / (k + ".db") for k in LANES}
        for k, (_, intent) in LANES.items():
            b.device(db[k], "start", replay.policy(intent, 1, 100000, site.deadline))
        reference = boards.screens[next(iter(LANES))]
        images = {}
        old = None
        for i, event in enumerate(woo.CALENDAR[:N], 1):
            price = woo.price(event, 1)["total"]
            if price not in images:
                images[price] = calibrate(reference, price)
            boards.images = images[price]
            doc["templates"][str(price)] = {
                k: lab.digest(v) for k, v in boards.images.items()
            }
            boards.start()
            prior.wait(screen.now() + 60)
            t = screen.now()
            need(site.publish(event) == i)
            published = screen.now()
            latest = site.read("offer")
            available = screen.now()
            cached = old or latest
            old = latest
            vendors = {k: Vendor(site) for k in LANES}
            logs = {k: {"calls": vendors[k].calls} for k in LANES}

            def check(
                k, vendors=vendors, cached=cached, logs=logs, price=price, latest=latest
            ):
                v = vendors[k]
                action = flow.check(db[k], v, cached, LANES[k][0])
                logs[k]["check"] = action["status"]
                if action["status"] != "candidate":
                    return None
                card = action["card"]
                need(
                    card["sku"] == lab.SCOPE["sku"]
                    and card["total"] == price
                    and card["campaign"] == latest["campaign"]
                )
                need(flow.begin(db[k], v, card)["status"] == "ready")
                return card

            cards = {}
            for k, card in zip(LANES, pool.map(check, LANES), strict=True):
                if not card:
                    continue
                issued = screen.now()
                need(issued + 3800 < t + 5000)
                identifier = notify(boards.screens[k], card["total"])
                boards.sends[k].append([issued, identifier, screen.now()])
                cards[k] = card
            for k, card in cards.items():
                prior.wait(boards.sends[k][0][0] + 3790)
                interval = prior.interval(list(boards.frames[k]))
                before = screen.now()
                done = flow.receipt(db[k], vendors[k], card, interval)
                end = screen.now()
                duplicate = b.device(
                    db[k],
                    "receipt",
                    b.envelope(
                        b.head(latest),
                        {
                            "card": card,
                            "outcome": "shown",
                            "start_ms": interval[0],
                            "stop_ms": interval[1],
                        },
                    ),
                )
                logs[k]["receipt"] = [
                    *interval,
                    before,
                    end,
                    done["status"],
                    duplicate["status"],
                ]
            prior.wait(t + 5160)
            samples = boards.finish()
            for k in LANES:
                logs[k]["confirmed"] = b.device(db[k], "status")["confirmed"]
            print(i, price, [samples[k]["ms"] for k in LANES], flush=True)
            packed = base64.b64encode(
                zlib.compress(b.ledger.encode(samples).encode())
            ).decode()
            doc["waves"].append(
                {
                    "start": t,
                    "published": published,
                    "available": available,
                    "latest": latest,
                    "cached": cached,
                    "logs": logs,
                    "pixels": packed,
                }
            )
    doc.update(
        before=site.before,
        after=site.after,
        versions=site.versions,
        deadline=site.deadline,
    )
    return doc


def verify(doc):
    exact(doc["sources"], sources())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0 and doc["versions"]["timezone"] == "Asia/Seoul")
    templates = doc["templates"]
    need(set(templates) == {str(woo.price(e, 1)["total"]) for e in woo.CALENDAR[:N]})
    need(len({p["blank"] for p in templates.values()}) == 1)
    need(
        len({v for p in templates.values() for v in p.values()})
        == 1 + 2 * len(templates)
    )
    for p in templates.values():
        need(
            set(p) == {"blank", "exact", "wrong"}
            and all(len(bytes.fromhex(v)) == 32 for v in p.values())
        )
    stats = {k: [] for k in LANES}
    totals = {k: Counter() for k in LANES}
    gaps, unknown, firsts, durations = [], 0, [], []
    previous = 0
    old = None
    for i, (event, wave) in enumerate(
        zip(woo.CALENDAR[:N], doc["waves"], strict=True), 1
    ):
        t = wave["start"]
        need(
            previous + 5050
            <= t
            <= wave["published"]
            <= wave["available"]
            < t + 5000
            < doc["deadline"]
        )
        previous = t
        latest = lab.expected(i, event, doc["deadline"])
        exact(latest, wave["latest"])
        exact(old or latest, wave["cached"])
        old = latest
        samples = json.loads(
            zlib.decompress(base64.b64decode(wave["pixels"], validate=True))
        )
        need(set(samples) == set(wave["logs"]) == set(LANES))
        for k, d in samples.items():
            grade = screen.grade(d, t, t + 5000)
            need(grade["covered"] and not grade["wrong"])
            gaps.append(grade["gap_ms"])
            unknown += grade["unknown"]
            log = wave["logs"][k]
            mode, intent = LANES[k]
            candidate = log["check"] == "candidate"
            ops = [a[0] for a in log["calls"]]
            if mode == "cached":
                expected = ["offer"] if candidate or log["check"] == "outdated" else []
            elif mode == "head":
                expected = ["head"] + (["offer"] if i > 1 else [])
            else:
                expected = ["offer"]
            if candidate:
                expected += ["cart", "head", "head", "head"]
            exact(ops, expected)
            totals[k].update(ops)
            stamp = wave["available"]
            for op, a, z, value in log["calls"]:
                need(stamp <= a <= z < t + 5000)
                stamp = z
                if op == "cart":
                    need(a <= value["start"] <= value["end"] <= z)
                    exact(
                        value,
                        woo.price(event, 1)
                        | {
                            "qty": 1,
                            "code": latest["code"],
                            "start": value["start"],
                            "end": value["end"],
                        },
                    )
                else:
                    exact(value, latest if op == "offer" else b.head(latest))
            if candidate:
                a, z, submitted, ended, status, duplicate = log["receipt"]
                need(grade["timely"] and grade["sends"] == 1)
                need((a, z) == prior.interval(list(screen._expand(d["trace"]))))
                need(
                    log["calls"][-2][2]
                    <= d["sends"][0][0]
                    <= a
                    < z
                    <= submitted
                    <= log["calls"][-1][1]
                    <= stamp
                    <= ended
                    < t + 5000
                )
                need(
                    z - a >= 3000
                    and ended - z <= 1000
                    and status == "confirmed"
                    and duplicate == "spent"
                )
                stats[k].append(i)
                durations.append(z - a)
                firsts.append(grade["first_ms"])
            else:
                need(not grade["shown"] and not grade["sends"] and "receipt" not in log)
                need(
                    log["check"]
                    in ("unavailable", "over", "repeat", "insufficient", "outdated")
                )
            need(log["confirmed"] == len(stats[k]))
    for k, (mode, intent) in LANES.items():
        target = sorted(i + 1 for i in woo.labels(intent, 1, 100000) if i < N)
        exact(stats[k], [1] if mode == "cached" else target)
    return {
        "positions": stats,
        "calls": {k: dict(v) for k, v in totals.items()},
        "min_ms": min(durations),
        "max_ms": max(durations),
        "first_ms": [min(firsts), max(firsts)],
        "max_gap": max(gaps),
        "unknown": unknown,
    }


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        capture = take()
        print(verify(capture))
        if sys.argv[1] == "--measure":
            with FILE.open("x") as stream:
                print(b.ledger.encode(capture), file=stream)
    print(verify(json.loads(FILE.read_bytes())))
