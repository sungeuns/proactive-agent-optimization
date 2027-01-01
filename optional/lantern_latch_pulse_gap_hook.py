"""Verify the temporary Woo callback trace and replay real event publications locally."""

import argparse
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_hook_run as run
from . import lantern_latch_pulse_gap_screen as screen
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

live = run.live
SKUS = live.SKUS
ARMS = ("callback", "latest", "fee_check")
FILE = run.FILE
PIN = "542f11302dab43381347f84a37ec792bc50035c2d2c0c0778fe885b4be258cbe"
clock = screen.s.clock


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and raw == canonical(doc))
    return doc


def observed(doc):
    """Check chronology, saved terms, current API responses and every guest total."""
    exact(doc["sources"], run.sources())
    exact(doc["before"], doc["after"])
    exact(sorted(doc["before"]), ["orders", "sessions"])
    exact(doc["before"]["orders"], 0)
    clock(doc["before"]["sessions"])
    last = 0
    until = 0
    evidence = []
    counters = Counter()
    for i, (row, mode) in enumerate(zip(doc["rows"], run.MODES, strict=True)):
        exact(row["mode"], mode)
        start, edit, stop = row["edit"]
        clock(last, start, edit["at"], stop)
        fee = 7000 if mode == "fee_up" else 4000
        pair = {"opening": (98000, 98000), "restore": (120000, 120000)}.get(
            mode, (95000, 94000)
        )
        units = dict(zip(SKUS, pair, strict=True))
        hooks = {}
        changed = False
        if not i:
            screen.edit(row["edit"], last, run.shop.H, run.shop.NORMAL, "new")
        else:
            clock(start, edit["start"], edit["at"])
            if mode == "restore":
                exact(edit["until"], 0)
            elif mode in ("fee_up", "fee_back"):
                exact(edit["until"], until)
            else:
                exact(edit["until"], (edit["start"] // 1000 + 60) * 1000)
            if mode in ("fee_up", "fee_back"):
                exact(edit["products"], [])
                previous = 4000 if fee == 7000 else 7000
                (event,) = edit["shipping"]
                clock(edit["start"], event["at"], edit["at"])
                exact(event, {"at": event["at"], "old": previous, "new": fee})
                changed = True
                counters.update(shipping_callbacks=1, fee_carts=2)
            else:
                exact(edit["shipping"], [])
                before = edit["start"]
                for k, event in zip(SKUS, edit["products"], strict=True):
                    clock(before, event["at"], edit["at"])
                    before = event["at"]
                    exact(
                        event,
                        {"sku": k, "unit": units[k], "stored": units[k], "at": before},
                    )
                    hooks[k] = event["unit"] + 4000
                    counters.update(product_callbacks=1, reloaded_matches=1)
        until = edit["until"]
        exact(sorted(row["carts"]), list(SKUS))
        prices = {}
        for k, (a, q, z) in row["carts"].items():
            clock(stop, a, q["at"], q["end"], z)
            exact(
                q,
                {
                    "sku": k,
                    "unit": units[k],
                    "stock": True,
                    "quantity": 1,
                    "fee": fee,
                    "total": units[k] + fee,
                    "currency": "KRW",
                    "until": until,
                    "at": q["at"],
                    "end": q["end"],
                },
            )
            prices[k] = q["total"]
            counters["carts"] += 1
            if k in hooks:
                counters["hook_matches"] += int(hooks[k] == q["total"])
                counters["unchanged_callbacks"] += int(
                    hooks[k] == evidence[-1]["totals"][k]
                )
        last = max(v[2] for v in row["carts"].values())
        observed_at = max(v[1]["end"] for v in row["carts"].values())
        latest = {}
        exact("latest" in row, any(right == i for _, right in run.WINDOWS.values()))
        if "latest" in row:
            a, api, z = row["latest"]
            clock(last, a, api["start"], api["at"], z)
            exact(
                api,
                {
                    "start": api["start"],
                    "at": api["at"],
                    "fee": fee,
                    "units": units,
                    "until": until,
                },
            )
            latest = {k: api["units"][k] + api["fee"] for k in SKUS}
            exact(latest, prices)
            counters["product_gets"] += len(latest)
            last = z
            observed_at = api["at"]
        need(not until or last < until)
        # One publication cut per complete operation, never backdate a late read.
        at = observed_at // 1000 * 1000
        need(not evidence or evidence[-1]["at"] < at)
        evidence.append(
            {
                "at": at,
                "fee": fee,
                "totals": prices,
                "latest": latest,
                "hooks": hooks,
                "shipping": changed,
            }
        )
    return evidence, counters


def snapshot(item):
    rows = ["id,price,shipping,availability,observed_at"]
    fee = item["fee"]
    for k, v in item["totals"].items():
        rows.append(
            f"{k},{v - fee} KRW,KR:::{fee} KRW,in_stock,{live.stamp(item['at'])}"
        )
    return ("\n".join(rows) + "\n").encode()


def journal(arm, steps):
    """Track the last written amount. Only the fee repair may use interior carts."""
    need(arm in ARMS)
    previous = steps[0]["totals"].copy()
    rows = []
    observed_steps = steps[-1:] if arm == "latest" else steps[1:]
    for item in observed_steps:
        if arm == "latest":
            updates = item["latest"]
        elif arm == "fee_check" and item["shipping"]:
            updates = item["totals"]
        else:
            updates = item["hooks"]
        for k, current in sorted(updates.items()):
            if previous[k] != current:
                rows.append((item["at"], k, previous[k], current))
                previous[k] = current
    return rows


def replay(arm, steps, files, truth, reference):
    rows = journal(arm, steps)
    result = Counter(
        windows=1,
        rows=len(rows),
        rejected=0,
        identical=0,
        ordinal_mismatch=0,
        found=0,
        missed=len(truth),
        wrong=0,
    )
    try:
        blob = live.events.build(
            live.SERIES, 1, len(rows), files[0], live.log(rows), files[-1]
        )
    except ValueError:
        # The final checkout snapshot contradicts a silent shipping-only price change.
        need(not rows and steps[0]["totals"] != steps[-1]["totals"])
        result["rejected"] = 1
        return result
    result["identical"] = int(blob == reference)
    through = 2 + len({u for u, _, _, _ in rows if u < steps[-1]["at"]})
    with TemporaryDirectory() as folder:
        db = Path(folder).resolve() / "private.db"
        live.g.enroll(db, live.SERIES, 1, live.CAPS, files[0])
        if through != len(files):
            # An independently known complete revision can catch a missing step.
            try:
                live.g.review(db, len(files), blob)
            except ValueError:
                exact(live.g.status(db)["through"], 1)
                result["ordinal_mismatch"] = 1
            else:
                raise ValueError("Unexpected advance despite wrong revision")
        # Here the trusted counter covers only this source's own observations.
        reply = live.g.review(db, through, blob)
        exact(
            [reply["through"], reply["status"], reply["sent"], reply["may_display"]],
            [through, "updated", False, False],
        )
        got = set(reply["new"])
        exact(reply["new"], sorted(got))
        exact(
            reply["pending"],
            {k: {"total": steps[-1]["totals"][k], "seen_at": through} for k in got},
        )
        result.update(found=len(got & truth), wrong=len(got - truth))
        result["missed"] = len(truth - got)
    return result


def grade(doc):
    evidence, counts = observed(doc)
    totals = {arm: Counter() for arm in ARMS}
    cases = {}
    for name, (left, right) in run.WINDOWS.items():
        steps = evidence[left : right + 1]
        truth = {
            k
            for k, cap in live.CAPS.items()
            if steps[-1]["totals"][k] <= cap
            and any(item["totals"][k] > cap for item in steps[:-1])
        }
        files = list(map(snapshot, steps))
        reference = live.g.build(live.SERIES, 1, files)
        arms = {k: replay(k, steps, files, truth, reference) for k in ARMS}
        for k, result in arms.items():
            totals[k].update(result)
        cases[name] = {"eligible": len(truth), "arms": arms}
        counts["eligible"] += len(truth)
    return {"cases": cases, "arms": totals, **counts}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    parser.parse_args()
    result = grade(read())
    print(json.dumps({k: v for k, v in result.items() if k != "cases"}, sort_keys=True))
