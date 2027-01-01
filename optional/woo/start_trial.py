"""Read the public announcement after enrollment, restart, then price real lab carts."""

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.native_trials import publish
from tools.sale_times import iso, render, select

from .blind import ms
from .fresh import BUYER, cart
from .fresh_buyer import KEYS
from .fresh_origin import process, rpc
from .prices import require
from .probe import ROOT, seed, tick
from .reader import SKU, page
from .screen import Session
from .updates import grade_inboxes
from .zone_trial import serve

REPORT = ROOT / "results/woo-start-trial.json"
LANES = ("html", "native", "plain", "offer", "time", "language", "json", "signal")
CASES = (
    tuple(("aligned", ko, n, n) for n in (2, 5, 8, 11) for ko in (False, True))
    + tuple(("late", ko, 5, 5 + d) for d in (2, 4) for ko in (False, True))
    + (("early", True, 9, 5), ("shipping", False, 5, 5), ("revoked", True, 5, 5))
)


def stamp(epoch):
    return iso(datetime.fromtimestamp(epoch, timezone.utc))


def pages(snapshot, ad, base, ko):
    html, markup = snapshot["html"], snapshot["markup"]
    require(
        markup.startswith(html) and page(html, False) == page(markup, True) == 150000,
        "Not an equal native pair",
    )
    private = {
        "offerId": SKU,
        "contentLanguage": "ko",
        "feedLabel": "KR",
        "productAttributes": {
            "salePriceEffectiveDate": {"startTime": stamp(ad), "endTime": stamp(ad + 4)}
        },
    }
    hint = select(
        json.dumps(private).encode(), "merchant", SKU, "KR", "ko", stamp(base - 1)
    )
    plain = html + render(hint, "plain", ko)
    return dict(
        zip(
            KEYS,
            (
                html,
                markup,
                plain,
                html + render(hint, "markup", ko),
                html + render(hint, "time", ko),
                plain,
                render(hint, "json"),
                "",
            ),
            strict=True,
        )
    )


def observe(ask, product, start, end):
    readings = []
    for instant in (start - 1, start + 0.25, end - 1, end + 0.25):
        tick(instant)
        readings.append(cart(ask, product)[1])
    return readings


def trial(ask, product, screens, pool, spec, revise=None, *, reader=None):
    case, ko, ad, actual = spec
    with TemporaryDirectory(prefix="ow-start-") as tmp, ExitStack() as stack:
        _, initial = cart(ask, product)
        require(initial[2] == 140000, "Sale leaked into registration")
        subprocess.run([*BUYER, tmp, str(initial[2])], cwd=ROOT, check=True, timeout=12)
        enrolled = ms()
        origin = enrolled // 1000 + (5 if reader else 4 if revise else 3)
        base = origin * 1000
        start = origin + actual
        end = start + 4
        price = 99999 if case == "shipping" else 100000
        command = [sys.executable, "-B", "-m", "optional.woo.start_reader", tmp]
        if revise:
            history = revise(ask, tmp, spec, origin, price)
            current = history[1]
            made, planned, snapshot, schedule = (
                current[k] for k in ("saved", "planned", "source", "checks")
            )
        else:
            saved = ask("discovery", op="schedule", first=start, end=end, price=price)
            require(saved == {"alarm": start, "end": end}, "Unexpected stored dates")
            made = ms()
            snapshot = ask("discovery", op="snapshot")
            if reader:
                extraction, schedule = reader(tmp, spec, origin)
            else:
                sources = pages(snapshot, origin + ad, origin, ko)
                schedule = json.loads(
                    subprocess.check_output(
                        [*command, "plan"],
                        input=json.dumps({"pages": sources, "origin": origin}).encode(),
                        cwd=ROOT,
                        timeout=10,
                    )
                )
            planned = ms()
        buyer = stack.enter_context(process(command))
        restored = json.loads(buyer.stdout.readline())
        require(
            restored == {k: {"origin": origin, "times": schedule[k]} for k in KEYS},
            "Restart failed",
        )
        require(json.loads(buyer.stdout.readline()) == {"ready": True}, "Missing watch")
        ready = ms()
        require(ready < base, "Late planner")
        alarm = None if reader else actual * 1000 + 550
        moments = sorted(
            (set() if reader else {alarm})
            | {t for checks in schedule.values() for t in checks}
        )
        total = max(moments[-1] + 1000, (end - origin) * 1000 + 500)
        screens.start(origin, KEYS, coverage_ms=total)
        truth = pool.submit(observe, ask, product, start, end)
        revoked = None
        if case == "revoked":
            tick(origin + 1)
            require(rpc(buyer, "revoke") == {"active": 0}, "Revocation failed")
            revoked = ms()
        rows = []
        for t in moments:
            tick(origin + t / 1000)
            before = ms()
            hints = {k: int(t in times) for k, times in schedule.items()}
            if t == alarm:
                hints["h"] = int(ask("discovery", op="due", alarm=start) == [SKU])
            orders, receipts, issued = serve(ask, product, buyer, pool, screens, hints)
            rows.append(
                {
                    "t": t,
                    "from": before,
                    "to": ms(),
                    "hints": hints,
                    "carts": orders,
                    "receipts": receipts,
                    "issued": issued,
                }
            )
        tick(origin + total / 1000)
        reference = truth.result()
        middle = 104999 if case == "shipping" else 90000
        require(
            [v[2] for v in reference] == [140000, middle, middle, 140000],
            "Cart oracle mismatch",
        )
        eligible = middle <= 100000 and revoked is None
        traces = screens.finish(
            start=actual * 1000, end=(actual + 4) * 1000, eligible=eligible
        )
        grade_inboxes(Path(tmp), rows, revoked)
        ask("discovery", op="end")
        return {
            **({"original": history[0]} if revise else {}),
            **({"extraction": extraction} if reader else {}),
            "spec": spec,
            "initial": initial,
            "enrolled": enrolled,
            "saved": made,
            "planned": planned,
            "ready": ready,
            "base": base,
            "revoked": revoked,
            "source": snapshot,
            "checks": schedule,
            "oracle": reference,
            "rows": rows,
            "eligible": eligible,
            "screens": traces,
        }


def run(save, corrections=False):
    if corrections:
        from . import start_corrections as c

        cases, lanes, revise, path, progress = (
            c.CASES,
            c.LANES,
            c.revise,
            c.REPORT,
            "start-revise-progress",
        )
    else:
        cases, lanes, revise, path, progress = (
            CASES,
            LANES,
            None,
            REPORT,
            "start-progress",
        )
    from .runtime import store

    with (
        store(bytecode=True) as ask,
        ExitStack() as stack,
        ThreadPoolExecutor(10) as pool,
    ):
        product = seed(ask)
        screens = Session(stack)
        data = {"lanes": lanes, "versions": ask("versions"), "trials": []}
        for spec in cases:
            trial_data = trial(ask, product, screens, pool, spec, revise)
            data["trials"].append(trial_data)
            print(
                spec,
                " ".join(
                    k + ":" + r["score"]["outcome"]
                    for k, r in trial_data["screens"].items()
                ),
                flush=True,
            )
            screens.screens.append(screens.screens.pop(0))
            if save:
                publish(ROOT / f"artifacts/{progress}.json", json.dumps(data).encode())
        data["orders"] = ask("orders")["count"]
        require(data["orders"] == 0, "Unexpected order")
        if save:
            publish(
                path,
                (
                    json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n"
                ).encode(),
            )
        return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--corrections", action="store_true")
    args = parser.parse_args()
    run(args.save, args.corrections)
