"""Time two local readers on the same synthetic publication after row omissions."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import lantern_latch_pulse_gap_window_overlap_partial as partial

from . import lantern_latch_pulse_gap_window_overlap_batch_run as base
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

STEM = base.kit.STEM + "-partial"
PLAN = ROOT / "research" / (STEM + "-plan.ko.md")
PLAN_SHA = "49d1cf1795607a5ea23aa009eb7237d68a2dc15e80d176be98196b17c4ebe1cd"
FILE = ROOT / "results/measured" / (STEM + "-speed.json")
ARMS = {"batch": base.batch, "partial": partial}
CASES = {
    "none": (),
    "other": (1999,),
    "one": (99,),
    "ten": range(90, 100),
    "all": range(100),
}
one = base.one


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    paths = (
        Path(__file__),
        Path(base.__file__),
        Path(base.feed.__file__),
        base.kit.PUBLISHER,
        Path(one.merchant.__file__),
        Path(one.__file__),
        Path(base.batch.__file__),
        Path(partial.__file__),
    )
    return {
        "plan": PLAN_SHA,
        "files": {str(p.relative_to(ROOT)): digest(p.read_bytes()) for p in paths},
    }


def exclude(raw, skus):
    """Remove whole rows from the *published* sheet, keeping the original clock."""
    if not skus:
        return raw
    packet = one.merchant.parse(raw)
    rows = packet[-1]
    packet[-1] = [row for row in rows if row[0] not in skus]
    need(0 < len(packet[-1]) == len(rows) - len(skus))
    return one.encode(packet)


def trial(arm, path, start, end, first, last, users, expected, missing):
    handle = ARMS[arm].handle
    result = handle(path, "init", start, start, first, users)
    exact(result, dict.fromkeys(users, one.view("started", through=start)))

    if arm == "batch" and missing:
        # A rejected request cannot be a fast alternative to completed work.
        for now in (end + 1, end + 3):
            try:
                handle(path, "sync", now, end, last)
            except ValueError:
                continue
            raise ValueError("expected whole-batch rejection")
        empty = handle(path, "take", start, start)
        exact(empty, dict.fromkeys(users, one.view("empty")))
        return {"status": "hold", "reviews": 0}

    def visit():
        updated = handle(path, "sync", end + 1, end, last)
        keys = [k for k, v in updated.items() if v["pending"]]
        reviews = handle(path, "take", end + 2, end, keys=keys) if keys else {}
        return updated, reviews

    (updated, reviews), elapsed = base.timed(visit)
    exact(reviews, expected)
    replay = handle(path, "sync", end + 3, end, last)
    empty = handle(path, "take", end + 3, end)
    for tag in users:
        absent = tag in missing
        exact(
            updated[tag],
            one.view(
                "missing" if absent else "advanced",
                through=end,
                pending=tag in expected,
            ),
        )
        exact(
            replay[tag],
            one.view("missing" if absent else "replay", through=end, pending=False),
        )
        exact(empty[tag], one.view("missing" if absent else "empty"))
    need(updated.keys() == replay.keys() == empty.keys() == users.keys())
    return {
        "status": "ok",
        "visit": elapsed,
        "reviews": len(reviews),
        "missing": len(missing),
        "digest": digest(canonical(reviews)),
        "repeat": sum(v["status"] == "review" for v in empty.values()),
    }


def measure():
    doc = {"sources": sources(), "cases": []}
    with TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        storage = Path(tmp)
        doc["environment"] = base.settings(storage)
        for rep in range(6):
            start, end, first, full, configs, truth = base.issue(None, 2000, rep)
            users = dict(list(configs.items())[:100])
            order = list(ARMS) if rep % 2 == 0 else list(reversed(ARMS))
            for label, indices in CASES.items():
                omit = {f"SKU{i:04d}" for i in indices}
                last = exclude(full, omit)
                missing = {k for k, user in users.items() if user["sku"] in omit}
                expected = {
                    k: v for k, v in truth.items() if k in users and k not in missing
                }
                row = {
                    "round": rep,
                    "case": label,
                    "end": end,
                    "price_sheets": [[len(b), digest(b)] for b in (first, last)],
                    "order": order,
                    "methods": {},
                }
                for arm in order:
                    with TemporaryDirectory(dir=storage) as folder:
                        row["methods"][arm] = trial(
                            arm,
                            Path(folder) / "group.db",
                            start,
                            end,
                            first,
                            last,
                            users,
                            expected,
                            missing,
                        )
                doc["cases"].append(row)
                print(rep, label, len(expected), flush=True)
    exact(sources(), doc["sources"])
    return doc


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as target:
        target.write(raw)
    print(len(raw), digest(raw))
