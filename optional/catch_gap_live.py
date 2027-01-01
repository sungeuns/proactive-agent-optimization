"""Live Store API and screen evidence with only three of six sale windows announced."""

import base64
import inspect
import json
import sys
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import offerwatch_catch_gap_device as device

from . import catch_gap as study
from . import catch_gap_shop as lab
from . import catch_window_live as original

trial, w, gap = study.window, study.w, study.gap
ROOT, need, exact = lab.ROOT, lab.need, lab.exact
screen, prior, notify, calibrate, price = (
    original.screen,
    original.prior,
    original.notify,
    original.calibrate,
    original.price,
)
FILE = ROOT / "results/measured/catch-gap-live.json"
LANES = ("regular", "prior", "html", "json")
SKUS = lab.SKUS
PERIOD = 8000


def sources():
    return {
        "shop": {k: v for k, v in lab.sources().items() if k != "runner"},
        "interfaces": [
            lab.digest(inspect.getsource(x).encode())
            for x in (lab.Store, lab.store, lab.worker, lab.query)
        ],
        "clock": trial.digest(device.__file__),
        "ordering": trial.digest(device.priority.__file__),
        "extension": trial.digest(ROOT / "research/catch-gap-priority-plan.ko.md"),
        "run": trial.digest(__file__),
        "study": study.sources(),
        "screen": original.sources(),
    }


def config(announced, slots):
    p = trial.policy(announced, slots, 2)
    p["skus"] = list(SKUS)
    return {
        "policy": p,
        "rows": announced,
        "allow_catalog": True,
        "cap": 100000,
        "max_gap": 3,
    }


def inputs(announced, slots, db=None):
    copies = {
        "html": w.visible(announced).encode(),
        "json": w.encode(announced).encode(),
    }
    initial = w.plan(announced, config(announced, slots)["policy"])
    methods = {
        "regular": list(trial.regular(8, 2)),
        "prior": [slots.index(c["at_ms"]) for c in initial["schedule"]],
    }
    for mode, body in copies.items():
        rows = w.from_html(body) if mode == "html" else w.validate(w.read(body))
        data = config(rows, slots)
        result = gap.evaluate(data)
        methods[mode] = [slots.index(v) for v in result["times_ms"]]
        if db is not None:
            actual = device.device(db[mode], "start", data)
            exact(actual["times_ms"], result["times_ms"])
    return methods


def quote(bill):
    return {k: bill[k] for k in ("sku", "qty", "unit", "fee", "total", "on_sale")} | {
        "stock": bill["on_sale"],
        "checked_ms": bill["end"],
    }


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
        windows = trial.rows(study.WINDOWS, base, PERIOD)
        need(
            site.seed([(r["start_ms"] // 1000, r["end_ms"] // 1000) for r in windows])
            == windows
        )
        raw = site.export()
        exact(raw, windows)
        methods = inputs(raw[:3], slots, db)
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
                    need(
                        check["status"] == "catalog"
                        and check["at_ms"] == t
                        and check["path"] == lab.catalog.path(SKUS)
                    )
                    tickets[k] = {"ticket": check["ticket"]}
                a = screen.now()
                raw_body = site.raw()
                observed = screen.now()
                items = lab.catalog.normalize(raw_body, SKUS)
                wave["reads"][k] = [a, observed, raw_body.decode("utf8")]
                if k in db:
                    picked = device.device(
                        db[k],
                        "scan",
                        tickets[k]
                        | {"products": w.read(raw_body), "checked_ms": observed},
                    )
                    need(picked["status"] == "checkouts")
                    selected = picked["skus"]
                else:
                    selected = [
                        x["sku"]
                        for x in items
                        if x["on_sale"]
                        and x["unit"] <= 100000
                        and x["sku"] not in seen[k]
                    ]
                for sku in selected:
                    need(sku not in seen[k])
                    seen[k].add(sku)
                    queries.append((k, sku, pool.submit(site.cart, sku)))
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
                    action = device.device(db[k], "quote", tickets[k] | quote(bill))
                    need(
                        action["status"] == "verified"
                        and action["total"] == bill["total"]
                        and action["sku"] == sku
                        and action["announced_end_ms"]
                        == (
                            windows[SKUS.index(sku)]["end_ms"]
                            if sku in SKUS[:3]
                            else None
                        )
                        and action["until_ms"] > t + 5000
                    )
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
    windows = trial.rows(study.WINDOWS, base, PERIOD)
    exact(doc["windows"], windows)
    need(0 < doc["registered"] < base - 2000)
    methods = doc["methods"]
    exact(methods, {"regular": [2, 6], "prior": [0, 3], "html": [1, 4], "json": [1, 4]})
    exact(inputs(windows[:3], slots), methods)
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
        for item in wave["jobs"]:
            need(t - 1000 <= item["at"] < t)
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
            a, z, raw = wave["reads"][k]
            items = lab.catalog.normalize(raw.encode("utf8"), SKUS)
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
    for job in doc["end_jobs"]:
        need(job["at"] >= slots[-1] + 6500)
    jobs.extend(doc["end_jobs"])
    need(len(jobs) == 12 and len({(j["sku"], j["edge"]) for j in jobs}) == 12)
    for job in jobs:
        need(job["edge"] in ("start", "end"))
        need(job["due_ms"] == windows_by_sku[job["sku"]][job["edge"] + "_ms"])
        delayed.append(job["at"] - job["due_ms"])
        need(0 <= delayed[-1] < 2000)
    ms = trial.masks(study.WINDOWS, list(range(8)))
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
