"""Controlled fee changes between receipt and presentation on 24 private screens."""

import base64
import json
import sys
import tempfile
import zlib
from contextlib import ExitStack
from pathlib import Path

from . import catch_fare_shop as shop

lab, batch, w, need, exact, fare = (
    shop.lab,
    shop.batch,
    shop.w,
    shop.need,
    shop.exact,
    shop.fare,
)
ROOT, SKUS, prev, screen = shop.ROOT, batch.SKUS, batch.prev, batch.screen
FILE = ROOT / "results/measured/catch-fare.json"
REPEAT = FILE.with_name("catch-fare-repeat.json")
LANES = ("price", "hold", "partial", "full")


def pins():
    return {"base": shop.pins(), "runner": prev.trial.digest(__file__)}


def expected(sku, level):
    unit = prev.price(sku) - 4000
    return unit + (4000 if unit < level else 0)


def calibrate(panel, sku, levels):
    old, new = [expected(sku, level) for level in levels]
    blank = panel.stable()
    images = {"blank": panel.pixels()}
    for mark, total in (
        ("exact", new),
        ("wrong", old if old != new else new + 1),
        ("exact", new),
    ):
        ref = prev.notify(panel, sku, total)
        value = panel.stable(blank)
        pix = panel.pixels()
        need(images.setdefault(mark, pix) == pix and lab.digest(pix) == value)
        panel.close(ref)
        need(panel.stable(value) == blank)
    need(len(set(images.values())) == 3)
    return images


def decide(doc):
    ids, view = doc["ids"], doc["last"]
    common = {
        "approved": ids,
        "products": w.read(view["raw"].encode()),
        "requested_ms": view["start"],
        "observed_ms": view["end"],
        "now_ms": doc["now"],
        "consent": True,
        "fresh": True,
    }
    old, new = doc["groups"]
    price = fare.notice.review(**common, entries=old["entries"])
    hold = fare.review(**common, entries=old["entries"], kr_single=True)
    full = fare.review(**common, entries=new["entries"], kr_single=True)
    partial = fare.review(
        **common,
        entries={s: (new if s in doc["changed"] else old)["entries"][s] for s in SKUS},
        kr_single=True,
    )
    return {"price": price, "hold": hold, "partial": partial, "full": full}


def take(levels):
    result = {"sources": pins(), "levels": levels, "templates": {}, "groups": []}
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        dbs = [folder / f"{n}.db" for n in range(2)]
        boards = {}
        for sku in SKUS:
            board = stack.enter_context(screen.Screens(LANES))
            board.images = calibrate(board.screens[LANES[0]], sku, levels)
            result["templates"][sku] = {
                k: lab.digest(v) for k, v in board.images.items()
            }
            boards[sku] = board
        site = stack.enter_context(shop.store())
        site.tune(levels[0])
        t, rows, jobs = batch.seed(site)
        ids = site._call("pins")
        site.allow(ids)
        result.update(t=t, rows=rows, jobs=jobs, ids=ids)
        config = prev.config([], [t])
        config["policy"].update(visits=1, grace_ms=900)

        def invoke(i, op, data=None):
            return prev.device.device(dbs[i], op, data)

        for i in range(2):
            need(invoke(i, "start", config)["times_ms"] == [t])
        for board in boards.values():
            board.start()
        prev.prior.wait(t)
        tickets = []
        for i in range(2):
            auth = invoke(i, "take")
            need(auth["status"] == "catalog" and auth["path"] == lab.catalog.path(SKUS))
            ticket = {"ticket": auth["ticket"]}
            tickets.append(ticket)
            view = site.listing()
            selected = invoke(
                i,
                "scan",
                ticket
                | {"products": w.read(view["raw"].encode()), "checked_ms": view["end"]},
            )
            exact(selected, {"status": "checkouts", "skus": list(SKUS)})
            if i:
                # The two strategies share the same independent oracle receipts on screen.
                result["changed"] = shop.changed(
                    ids, view, result["groups"][0]["bills"]
                )
            bills = list(site.jobs.map(site.cart, SKUS))
            entries = {}
            for b in bills:
                data = prev.quote(b)
                verdict = invoke(i, "quote", ticket | data)
                need(verdict["status"] == "verified")
                entries[b["sku"]] = {"bill": data, "verified": verdict}
            result["groups"].append({"view": view, "bills": bills, "entries": entries})
            if i == 0:
                result["switch"] = lab.now()
                site.tune(levels[1])
        result["last"] = site.listing()
        for i, group in enumerate(result["groups"]):
            for event in group["entries"].values():
                event["guard"] = invoke(i, "guard", tickets[i])
        result["now"] = lab.now()
        answers = result["answers"] = decide(result)
        for name, board in boards.items():
            for mode in LANES:
                decision = answers[mode][name]
                if decision["status"] != "matched":
                    continue
                idx = int(
                    mode == "full" or mode == "partial" and name in result["changed"]
                )
                need(invoke(idx, "guard", tickets[idx])["status"] == "current")
                start = lab.now()
                need(start < min(t + 1000, decision["start_before_ms"]))
                ref = prev.notify(board.screens[mode], name, decision["total"])
                board.sends[mode].append([start, ref, lab.now()])
        result["control"] = list(site.jobs.map(site.cart, SKUS))
        need(lab.now() < t + 3000)
        prev.prior.wait(t + 5180)
        evidence = {s: b.finish() for s, b in boards.items()}
        result["frames"] = base64.b64encode(
            zlib.compress(w.encode(evidence).encode())
        ).decode()
        for i in range(2):
            need(
                invoke(i, "cancel")["status"] == "cancelled"
                and invoke(i, "guard", tickets[i])["status"] == "cancelled"
            )
        prev.prior.wait(t + 10500)
        result["end_jobs"] = site.tick()
    result.update(before=site.before, after=site.after, versions=site.versions)
    return result


def check_view(view, ids, t, level):
    need(t <= view["start"] <= view["end"] < t + 1000)
    items = fare.snapshot(ids, view["raw"].encode())
    exact(items, fare.read_visible(fare.visible(items), list(SKUS)))
    exact(
        items,
        {
            s: {
                "sku": s,
                "status": "timed",
                "unit": prev.price(s) - 4000,
                "fee": expected(s, level) - prev.price(s) + 4000,
                "start_ms": t - 3000,
                "end_ms": t + 10000,
            }
            for s in SKUS
        },
    )


def verify(doc):
    exact(doc["sources"], pins())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0)
    levels = doc["levels"]
    exact(sorted(levels), [93000, 96000])
    t, now, ids = w.num(doc["t"]), w.num(doc["now"]), doc["ids"]
    need(sorted(ids) == list(SKUS) and t <= doc["switch"] <= now < t + 1000)
    exact(
        doc["rows"],
        [{"sku": s, "start_ms": t - 3000, "end_ms": t + 10000} for s in SKUS],
    )
    for phase, key, due, a, b in (
        ("start", "jobs", t - 3000, t - 1800, t),
        ("end", "end_jobs", t + 10000, t + 10500, t + 13000),
    ):
        for job, name in zip(doc[key], SKUS, strict=True):
            exact(job, {"sku": name, "edge": phase, "due_ms": due, "at": job["at"]})
            need(a <= job["at"] < b)
    old, new = doc["groups"]
    last = doc["last"]
    check_view(last, ids, t, levels[1])
    need(last["end"] <= now)
    for group, level, start, stop in zip(
        doc["groups"],
        levels,
        [t, doc["switch"]],
        [doc["switch"], last["start"]],
        strict=True,
    ):
        view = group["view"]
        check_view(view, ids, t, level)
        need(start <= view["start"])
        for b, name in zip(group["bills"], SKUS, strict=True):
            shop.receipt(b, name, prev.price(name) - 4000, level, view["end"], stop)
            exact(
                group["entries"][name],
                {
                    "bill": prev.quote(b),
                    "verified": {
                        "status": "verified",
                        "sku": name,
                        "total": b["total"],
                        "announced_end_ms": None,
                        "until_ms": t + 5901,
                    },
                    "guard": {"status": "current", "until_ms": t + 5901},
                },
            )
    exact(doc["changed"], shop.changed(ids, new["view"], old["bills"]))
    exact(doc["changed"], list(SKUS[:3]))
    exact(doc["answers"], decide(doc))
    frames = json.loads(zlib.decompress(base64.b64decode(doc["frames"], validate=True)))
    need(set(frames) == set(doc["templates"]) == set(SKUS))
    need(len({h for obj in doc["templates"].values() for h in obj.values()}) == 13)
    score = {k: {"exact": 0, "wrong": 0, "held": 0} for k in LANES}
    gaps, firsts, durations = [], [], []
    for name, b in zip(SKUS, doc["control"], strict=True):
        shop.receipt(b, name, prev.price(name) - 4000, levels[1], now, t + 3000)
        need(set(frames[name]) == set(LANES))
        templates = doc["templates"][name]
        need(
            set(templates) == {"blank", "exact", "wrong"}
            and all(len(bytes.fromhex(v)) == 32 for v in templates.values())
        )
        for k, sample in frames[name].items():
            proof = screen.grade(sample, t, t + 5000)
            need(proof["covered"] and not proof["unknown"])
            gaps.append(proof["gap_ms"])
            decision = doc["answers"][k][name]
            if decision["status"] != "matched":
                need(
                    k == "hold"
                    and decision["status"] == "fare_changed"
                    and not proof["shown"]
                    and not proof["sends"]
                )
                score[k]["held"] += 1
                continue
            wrong = decision["total"] != b["total"]
            if wrong:
                need(k == "price" and proof["wrong"] and sample["first"] is None)
                exact(decision["total"], expected(name, levels[0]))
                # Confirm the calibrated OLD amount was persistently displayed.
                trace = [
                    [a, "exact" if state == "wrong" else state, g]
                    for a, state, g in sample["trace"]
                ]
                proof = screen.grade(
                    screen._summary(trace) | {"sends": sample["sends"], "trace": trace},
                    t,
                    t + 5000,
                )
            need(proof["timely"] and proof["first_ms"] < 1000)
            need(
                now
                <= sample["sends"][0][0]
                < min(t + 1000, decision["start_before_ms"])
                and sample["sends"][0][2] <= b["start"]
            )
            score[k]["wrong" if wrong else "exact"] += 1
            firsts.append(proof["first_ms"])
            durations.append(proof["ms"])
    exact(
        [[r["exact"], r["wrong"], r["held"]] for r in score.values()],
        [[3, 3, 0], [3, 0, 3], [6, 0, 0], [6, 0, 0]],
    )
    return {
        "score": score,
        "first_ms": [min(firsts), max(firsts)],
        "duration_ms": [min(durations), max(durations)],
        "gap_ms": max(gaps),
        "decision_ms": now - t,
    }


def pair():
    rows = []
    for f, levels in ((FILE, [96000, 93000]), (REPEAT, [93000, 96000])):
        data = json.loads(f.read_bytes())
        exact(data["levels"], levels)
        exact(data["report"], verify(data))
        rows.append(data)
    need(rows[0]["t"] < rows[1]["t"])
    return rows


def main(args):
    need(args in ([], ["--measure"], ["--repeat"], ["--replay"]))
    if args in (["--measure"], ["--repeat"]):
        path, levels = (
            (FILE, [96000, 93000])
            if args == ["--measure"]
            else (REPEAT, [93000, 96000])
        )
        need(not path.exists())
        data = take(levels)
        print(data["now"] - data["t"], flush=True)
        data["report"] = verify(data)
        with path.open("xb") as f:
            f.write((w.encode(data) + "\n").encode())
        print(data["report"])
    else:
        for data in pair():
            print(data["report"])


if __name__ == "__main__":
    main(sys.argv[1:])
