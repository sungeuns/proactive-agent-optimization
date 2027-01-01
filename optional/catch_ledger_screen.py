"""Reprice the virtual displays from the measured carts and observe before acknowledging."""

import base64
import hashlib
import json
import sys
import tempfile
import time
import zlib
from pathlib import Path

from tools import offerwatch_catch_ledger_watch as watch

from . import catch_ledger_woo as woo
from . import catch_signal_screen as screen

ROOT, need = woo.ROOT, woo.need
PLAN = ROOT / "research/catch-ledger-screen-plan.ko.md"
FILE = ROOT / "results/measured/catch-ledger-screen.json"
LANES = ("code", "campaign", "saving")
SCOPE = {
    "store": "test",
    "channel": "web",
    "currency": "KRW",
    "sku": "SKU0000",
    "qty": 1,
}
N = 13


def sources():
    return {
        str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in (
            Path(__file__),
            PLAN,
            woo.FILE,
            Path(woo.__file__),
            Path(watch.__file__),
            Path(screen.__file__),
            Path(screen.native.__file__),
        )
    }


def carts():
    data = json.loads(woo.FILE.read_bytes())
    woo.verify(data)
    return data["rows"][:N]


def notify(panel, amount):
    import dbus

    panel.check()
    return int(
        panel.notify.Notify(
            "OfferWatch",
            dbus.UInt32(0),
            "",
            "OfferWatch   /   SKU0000",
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


def interval(frames):
    # Use the end of a captured sample as the start and the start of the final sample as stop.
    begin = None
    runs = []
    for a, state, b in frames:
        if state == "exact":
            if begin is None:
                begin = b
            if a - begin >= 3000:
                runs.append((begin, a))
        else:
            begin = None
    need(runs and frames[-1][1] == "blank")
    return runs[-1]


def wait(until):
    time.sleep(max(0, until - screen.now()) / 1000)


def policy(key, t):
    return {
        **SCOPE,
        "consent": True,
        "cap": 100000,
        "until_ms": t + 300000,
        "step": 1000 if key == "saving" else 0,
        "intent": "saving" if key == "saving" else "campaign",
    }


def quote(ref, lane, index, row, t):
    coupon = row["coupon"]
    bill = row["carts"][0]
    return {
        **SCOPE,
        "watch": ref,
        "revision": index,
        "campaign": coupon["code" if lane == "code" else "campaign"],
        "checked_ms": t,
        "end_ms": t + 9000,
        "active": coupon["public"],
        "stock": True,
        "applied": bill["ok"],
        "total": bill["total"],
    }


def take():
    doc = {"sources": sources(), "templates": {}, "waves": []}
    with (
        tempfile.TemporaryDirectory() as folder,
        screen.Screens(LANES, sku=SCOPE["sku"]) as boards,
    ):
        db = {k: Path(folder) / (k + ".db") for k in LANES}
        refs = {
            k: watch.device(db[k], "start", policy(k, screen.now()))["watch"]
            for k in LANES
        }
        cache = {99000: boards.images}
        for i, row in enumerate(carts(), 1):
            price = row["carts"][0]["total"]
            if price not in cache:
                cache[price] = calibrate(boards.screens["code"], price)
            boards.images = cache[price]
            doc["templates"][str(price)] = {
                m: hashlib.sha256(v).hexdigest() for m, v in boards.images.items()
            }
            boards.start()
            t = screen.now() + 50
            wait(t)
            logs = {}
            cards = {}
            for k in LANES:
                event = watch.device(db[k], "check", quote(refs[k], k, i, row, t))
                log = {"check": event["status"]}
                logs[k] = log
                if event["status"] == "candidate":
                    card = watch.device(db[k], "resume")["card"]
                    need(
                        card == event["card"]
                        and card["total"] == price
                        and card["sku"] == SCOPE["sku"]
                    )
                    need(watch.device(db[k], "begin", card)["status"] == "ready")
                    issued = screen.now()
                    need(issued + 3700 < t + 5000)
                    identifier = notify(boards.screens[k], card["total"])
                    boards.sends[k].append([issued, identifier, screen.now()])
                    cards[k] = card
            wait(t + 4020)
            for k, card in cards.items():
                start, stop = interval(list(boards.frames[k]))
                confirmation = {
                    "outcome": "shown",
                    "card": card,
                    "start_ms": start,
                    "stop_ms": stop,
                }
                before = screen.now()
                status = watch.device(db[k], "receipt", confirmation)
                end = screen.now()
                duplicate = watch.device(db[k], "receipt", confirmation)
                logs[k]["receipt"] = [
                    start,
                    stop,
                    before,
                    end,
                    status["status"],
                    duplicate["status"],
                ]
            wait(t + 5160)
            result = boards.finish()
            for k in LANES:
                logs[k]["count"] = watch.device(db[k], "status")["confirmed"]
            print(i, price, [result[k]["ms"] for k in LANES], flush=True)
            packed = base64.b64encode(
                zlib.compress(watch.encode(result).encode())
            ).decode()
            doc["waves"].append({"start": t, "logs": logs, "pixels": packed})
    return doc


def verify(doc):
    need(doc["sources"] == sources())
    ref = carts()
    templates = doc["templates"]
    need(set(templates) == {str(r["carts"][0]["total"]) for r in ref})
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
    max_gap = unknown = 0
    durations = []
    last = 0
    for i, (row, wave) in enumerate(zip(ref, doc["waves"], strict=True), 1):
        t, logs = wave["start"], wave["logs"]
        need(t >= last + 5050)
        last = t
        frames = json.loads(
            zlib.decompress(base64.b64decode(wave["pixels"], validate=True))
        )
        need(set(frames) == set(logs) == set(LANES))
        for k, d in frames.items():
            g = screen.grade(d, t, t + 9000)
            need(g["covered"] and not g["wrong"])
            max_gap = max(max_gap, g["gap_ms"])
            unknown += g["unknown"]
            r = logs[k]
            if r["check"] == "candidate":
                a, b, submitted, ended, status, duplicate = r["receipt"]
                need(g["timely"] and g["sends"] == 1)
                need((a, b) == interval(list(screen._expand(d["trace"]))))
                need(
                    t <= a < b <= submitted <= ended < t + 9000
                    and b - a >= 3000
                    and ended - b <= 1000
                )
                need(status == "confirmed" and duplicate == "spent")
                stats[k].append(i)
                durations.append(b - a)
            else:
                need(not g["shown"] and not g["sends"] and "receipt" not in r)
                need(r["check"] in ("unavailable", "over", "repeat", "insufficient"))
            need(r["count"] == len(stats[k]))
    for lane in ("campaign", "saving"):
        need(stats[lane] == sorted(i + 1 for i in woo.labels(lane, 1, 100000) if i < N))
    need(stats["code"] == [1, 2, 3, 13])
    return {
        "positions": stats,
        "min_ms": min(durations),
        "max_ms": max(durations),
        "max_gap": max_gap,
        "unknown": unknown,
    }


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        capture = take()
        print(verify(capture))
        if sys.argv[1] == "--measure":
            with FILE.open("x") as stream:
                print(watch.encode(capture), file=stream)
    print(verify(json.loads(FILE.read_bytes())))
