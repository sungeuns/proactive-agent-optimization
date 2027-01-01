"""Preannounced seller windows, persistent check planner and live Woo cart-to-screen A/B."""

import base64
import hashlib
import json
import sys
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_catch_window_device as device

from . import catch_ledger_screen as prior
from . import catch_window as trial
from . import catch_window_woo as lab

w = trial.w
ROOT, need, exact = lab.ROOT, lab.need, lab.exact
screen = prior.screen
FILE = ROOT / "results/measured/catch-window-live.json"
LANES = ("regular", "biggest", "html", "json")
SKUS = lab.SKUS
PERIOD = 8000


def sources():
    return {
        "lab": lab.sources(),
        "clock": trial.digest(device.__file__),
        "run": trial.digest(__file__),
        "trial": trial.sources(),
        "screen": prior.sources(),
    }


def price(sku):
    return 100000 - int(sku[-1]) * 1000


def notify(panel, sku, amount):
    import dbus

    panel.check()
    return int(
        panel.notify.Notify(
            "OfferWatch",
            dbus.UInt32(0),
            "",
            "OfferWatch   /   " + sku,
            f"배송비 포함 {amount:,}원",
            dbus.Array([], signature="s"),
            dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
            dbus.Int32(3500),
            timeout=2,
        )
    )


def calibrate(panel, sku):
    blank = panel.stable()
    images = {"blank": panel.pixels()}
    for mark, amount in (
        ("exact", price(sku)),
        ("wrong", price(sku) + 1),
        ("exact", price(sku)),
    ):
        ref = notify(panel, sku, amount)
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


def inputs(raw, slots, db):
    copies = {"html": w.visible(raw).encode(), "json": w.encode(raw).encode()}
    methods = {
        k: list(trial.choose(k, trial.masks(trial.GROUPS, list(range(8))), 2))
        for k in LANES[:2]
    }
    for mode, body in copies.items():
        rows = w.from_html(body) if mode == "html" else w.validate(w.read(body))
        output = device.device(
            db[mode], "start", {"policy": trial.policy(rows, slots, 2), "rows": rows}
        )
        methods[mode] = [slots.index(x["at_ms"]) for x in output["schedule"]]
    return methods


def take():
    doc = {"sources": sources(), "observations": [], "templates": {}}
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        db = {k: folder / (k + ".db") for k in LANES[2:]}
        boards = {}
        for sku in SKUS:
            board = stack.enter_context(screen.Screens(LANES))
            board.images = calibrate(board.screens["regular"], sku)
            doc["templates"][sku] = {k: lab.digest(v) for k, v in board.images.items()}
            boards[sku] = board
        site = stack.enter_context(lab.store())
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=6))
        base = (screen.now() // 1000 + 10) * 1000
        slots = [base + n * PERIOD for n in range(8)]
        windows = trial.rows(trial.GROUPS, base, PERIOD)
        need(
            site.seed([(r["start_ms"] // 1000, r["end_ms"] // 1000) for r in windows])
            == windows
        )
        raw = site.export()
        exact(raw, windows)
        methods = inputs(raw, slots, db)
        doc.update(base=base, windows=raw, methods=methods, registered=screen.now())
        seen = {k: set() for k in LANES}
        for i, t in enumerate(slots):
            prior.wait(t - 1000)
            jobs = site.tick()
            active = [m for m, v in methods.items() if i in v]
            wave = {"jobs": jobs, "reads": {}, "carts": {}}
            doc["observations"].append(wave)
            if not active:
                continue
            for board in boards.values():
                board.start()
            prior.wait(t)
            tickets = {}
            queries = []
            for k in active:
                if k in db:
                    check = device.device(db[k], "take")
                    need(check["status"] == "check" and check["at_ms"] == t)
                    tickets[k] = {"ticket": check["ticket"]}
                a = screen.now()
                items = site.current()
                wave["reads"][k] = [a, screen.now(), items]
                for item in items:
                    sku = item["sku"]
                    if (
                        item["on_sale"]
                        and item["unit"] <= 100000
                        and sku not in seen[k]
                    ):
                        queries.append((k, sku, pool.submit(site.cart, sku)))
                        seen[k].add(sku)
            for k, sku, future in queries:
                bill = future.result()
                wave["carts"].setdefault(k, {})[sku] = bill
                need(
                    bill["on_sale"]
                    and bill["sku"] == sku
                    and bill["total"] == price(sku)
                    and bill["qty"] == 1
                )
                if k in db:
                    need(
                        device.device(db[k], "guard", tickets[k])["status"] == "current"
                    )
                issued = screen.now()
                need(issued < t + 1150)
                ref = notify(boards[sku].screens[k], sku, bill["total"])
                boards[sku].sends[k].append([issued, ref, screen.now()])
            prior.wait(t + 5190)
            evidence = {sku: board.finish() for sku, board in boards.items()}
            print(i, {k: list(v) for k, v in wave["carts"].items()}, flush=True)
            wave["frames"] = base64.b64encode(
                zlib.compress(w.encode(evidence).encode())
            ).decode()
        for key in db:
            need(device.device(db[key], "take")["status"] == "spent")
            need(device.device(db[key], "cancel")["status"] == "cancelled")
        prior.wait(slots[-1] + 6500)
        doc["end_jobs"] = site.tick()
    doc.update(before=site.before, after=site.after, versions=site.versions)
    return doc


def verify(doc):
    exact(doc["sources"], sources())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0)
    templates = doc["templates"]
    need(
        set(templates) == set(SKUS)
        and len({v["blank"] for v in templates.values()}) == 1
    )
    need(len({p for marker in templates.values() for p in marker.values()}) == 13)
    for marker in templates.values():
        need(
            set(marker) == {"exact", "blank", "wrong"}
            and all(len(bytes.fromhex(h)) == 32 for h in marker.values())
        )
    base = doc["base"]
    slots = [base + n * PERIOD for n in range(8)]
    windows = trial.rows(trial.GROUPS, base, PERIOD)
    exact(doc["windows"], windows)
    need(doc["registered"] < base - 2000)
    methods = doc["methods"]
    exact(
        methods, {"regular": [2, 6], "biggest": [0, 3], "html": [2, 5], "json": [2, 5]}
    )
    for kind, rows in (
        ("html", w.from_html(w.visible(windows).encode())),
        ("json", w.read(w.encode(windows).encode())),
    ):
        exact(
            [
                slots.index(v["at_ms"])
                for v in w.plan(rows, trial.policy(rows, slots, 2))["schedule"]
            ],
            methods[kind],
        )
    results = {k: {} for k in LANES}
    delayed = []
    first = []
    elapsed = []
    gaps = []
    windows_by_sku = {s["sku"]: s for s in windows}
    unknown = 0
    jobs = []
    for i, (wave, t) in enumerate(zip(doc["observations"], slots, strict=True)):
        active = [k for k, v in methods.items() if i in v]
        jobs.extend(wave["jobs"])
        need(set(wave["reads"]) == set(active))
        if not active:
            need("frames" not in wave and not wave["carts"])
            continue
        evidence = json.loads(
            zlib.decompress(base64.b64decode(wave["frames"], validate=True))
        )
        need(set(evidence) == set(SKUS))
        expected = []
        for sku, row in windows_by_sku.items():
            sale = row["start_ms"] <= t < row["end_ms"]
            expected.append(
                {
                    "sku": sku,
                    "on_sale": sale,
                    "unit": price(sku) - 4000 if sale else 120000,
                }
            )
        need(set(wave["carts"]) == set(active))
        for k in active:
            a, z, items = wave["reads"][k]
            need(t <= a <= z < t + 1150)
            exact(items, expected)
            group = wave["carts"][k]
            need(
                set(group)
                == {
                    r["sku"]
                    for r in expected
                    if r["on_sale"] and r["sku"] not in results[k]
                }
            )
            for sku, bill in group.items():
                start, end = bill["start"], bill["end"]
                need(z <= start <= end < t + 1150)
                due = price(sku)
                exact(
                    bill,
                    {
                        "start": start,
                        "end": end,
                        "sku": sku,
                        "qty": 1,
                        "on_sale": True,
                        "regular": 120000,
                        "unit": due - 4000,
                        "stored": due - 4000,
                        "fee": 4000,
                        "total": due,
                    },
                )
                results[k][sku] = i
        for sku, samples in evidence.items():
            need(set(samples) == set(LANES))
            for k, sample in samples.items():
                g = screen.grade(sample, t, t + 5000)
                need(g["covered"] and not g["wrong"])
                unknown += g["unknown"]
                gaps.append(g["gap_ms"])
                if results[k].get(sku) == i:
                    need(g["timely"] and g["runs"] == 1)
                    need(
                        wave["carts"][k][sku]["end"] <= sample["sends"][0][0]
                        and sample["clear"] < windows_by_sku[sku]["end_ms"]
                    )
                    first.append(g["first_ms"])
                    elapsed.append(g["ms"])
                else:
                    need(not g["shown"] and not g["sends"])
    jobs.extend(doc["end_jobs"])
    need(len(jobs) == 12 and len({(j["sku"], j["edge"]) for j in jobs}) == 12)
    for job in jobs:
        need(job["edge"] in ("start", "end"))
        need(job["due_ms"] == windows_by_sku[job["sku"]][job["edge"] + "_ms"])
        delayed.append(job["at"] - job["due_ms"])
        need(0 <= delayed[-1] < 2000)
    ms = trial.masks(trial.GROUPS, list(range(8)))
    return {
        "positions": results,
        "regular_phases": [trial.covered(ms, trial.regular(8, 2, s)) for s in range(4)],
        "unknown": unknown,
        "gap_ms": max(gaps),
        "ms": [min(elapsed), max(elapsed)],
        "first": [min(first), max(first)],
        "job_delay_ms": [min(delayed), max(delayed)],
    }


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        captured = take()
        print(verify(captured))
        if sys.argv[1] == "--measure":
            with FILE.open("x") as f:
                print(w.encode(captured), file=f)
    print(verify(json.loads(FILE.read_bytes())))
