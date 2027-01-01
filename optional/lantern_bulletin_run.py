"""Simultaneous screen observations with a held-out coupon and a real expiration."""

import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from . import (
    lantern_bulletin_model as model,
)
from . import (
    lantern_bulletin_shop as shop,
)
from . import (
    native_display as native,
)
from .lantern_bulletin_shop import SKU, TARGET, millis, notice, require

MODES = ("single", "context", "model", "mixed", "marker", "json")
CONTROLS = ("shipping", "denied", "revoked", "expired")


def badge(code, total):
    require(
        notice.CODE.fullmatch(code) and total in (TARGET, TARGET + 1), "Unknown panel"
    )
    return (
        f"OfferWatch   /   {SKU}   ·   {code}",
        f"쿠폰 적용 및 배송비 포함 {total:,}원",
    )


@contextmanager
def desktops():
    with ExitStack() as stack:
        screens = {k: stack.enter_context(native.desktop()) for k in MODES}
        blanks = {k: v.stable() for k, v in screens.items()}
        yield screens, blanks


def calibrate(screens, blank, code):
    # Calibration is performed AFTER the run so the rendering path never needs
    # the reference coupon in advance. Test the changed code and the 1 KRW foil.
    other = code[:7] + str((int(code[-1]) + 1) % 10)
    frames = {}
    for label, c, total in (
        ("right", code, TARGET),
        ("amount", code, TARGET + 1),
        ("code", other, TARGET),
    ):
        with patch.dict(native.PANEL, {label: badge(c, total)}):
            ids = {k: s.send(label) for k, s in screens.items()}
        with ThreadPoolExecutor(len(screens)) as pool:

            def stable(k):
                return screens[k].stable(blank[k])

            frames[label] = dict(zip(screens, pool.map(stable, screens), strict=True))
            for k, s in screens.items():
                s.close(ids[k])

            def cleared(k, label=label):
                return screens[k].stable(frames[label][k]) == blank[k]

            require(all(pool.map(cleared, screens)), "Uncleared screen")
    require(
        all(len({blank[k], *(d[k] for d in frames.values())}) == 4 for k in screens),
        "Ambiguous calibration",
    )
    return frames["right"]


def longest(trace, pixels, end):
    first = last = None
    best = [None, 0]
    for instant, value in trace:
        if instant >= end:
            break
        if value != pixels:
            first = None
            continue
        if first is None or instant - last > 100:
            first = instant
        last = instant
        if instant - first > best[1]:
            best = [first, instant - first]
    return best


def compete(screens, blank, grant, html, choose, client, pool):
    start = millis()
    require(
        all(s.snapshot() == blank[k] for k, s in screens.items()), "Prior notification"
    )
    active = grant["start"] <= start < grant["until"] and grant["allowed"]
    inputs = {}
    lanes = {k: {"choice": None, "at": None, "bill": None, "send": None} for k in MODES}
    bills = []
    answer = None
    inference = None
    pending = {}
    notices = {}
    trace = {k: [] for k in MODES}
    if active:
        for k, raw in html.items():
            parsed = notice.parse(raw, SKU)
            require(parsed.source == k, "Source label mismatch")
            inputs[k] = parsed
        # Each version is parsed separately. Only equal times and visible
        # strings are admitted to this paired experiment.
        require(len({(v.end, v.text) for v in inputs.values()}) == 1, "Unequal inputs")
        end = min(grant["until"], inputs["plain"].end * 1000)
    else:
        end = grant["until"]

    def decide(modes, choice=None):
        # A single local watch can use the same evidence for identical decisions
        # made in the same step. Later model decisions have a separate guest.
        shared = {}
        for k in modes:
            row = lanes[k]
            src = k if k in ("marker", "json") else "plain"
            value = inputs[src].choose("merchant" if src == k else k, choice)
            row.update(choice=value, at=millis())
            if not value or end - row["at"] < 600:
                continue
            if value not in shared:
                idx = shared[value] = len(bills)
                bills.append(None)
                pending[idx] = (value, pool[1].submit(verify, value))
            row["bill"] = shared[value]

    def verify(code):
        if end - millis() < 600:
            return None
        return shop.quote(client, code, grant, end // 1000)

    if active and start < end:
        inference = pool[0].submit(choose, inputs["plain"].question())
        several = len(inputs["plain"].codes) > 1
        early = [k for k in MODES if k != "model" and (k != "mixed" or not several)]
        decide(early)
    while True:
        if inference is not None and inference.done():
            answer, elapsed = inference.result()
            decide(["model", "mixed"] if several else ["model"], answer)
            inference = None
        for idx, (code, task) in list(pending.items()):
            if not task.done():
                continue
            bill = bills[idx] = task.result()
            del pending[idx]
            if not bill:
                for lane in lanes.values():
                    if lane["bill"] == idx:
                        lane["bill"] = None
                continue
            bill["code"] = code
            if bill["total"] != TARGET:
                continue
            for k, row in lanes.items():
                if row["bill"] == idx and end - millis() >= 600:
                    require(
                        k not in notices and row["choice"] == code, "Multiple alerts"
                    )
                    with patch.dict(
                        native.PANEL, {"now": badge(row["choice"], bill["total"])}
                    ):
                        row["send"] = millis()
                        notices[k] = screens[k].send(
                            "now", min(end - row["send"], 4000)
                        )
        for k, s in screens.items():
            pixels = s.snapshot()
            t = millis()
            if k in notices:
                trace[k].append((t, pixels))
            else:
                require(pixels == blank[k], "Unrequested notification")
        if (
            not pending
            and inference is None
            and (
                millis() >= end
                or all(millis() - lanes[k]["send"] >= 680 for k in notices)
            )
        ):
            break
        time.sleep(0.007)
    for k, n in notices.items():
        screens[k].close(n)
    time.sleep(0.09)
    require(
        all(screens[k].snapshot() == blank[k] for k in screens),
        "Notification did not close",
    )
    return {
        "start": start,
        "answer": answer,
        "inferMs": elapsed if answer is not None else None,
        "bills": bills,
        "lanes": lanes,
    }, trace


def trial(ask, client, mode, kind, case, displays, choose, pool):
    registered = millis()
    grant = {
        "start": registered,
        "until": registered + 30000,
        "zone": "JP" if kind == "shipping" else "KR",
        "allowed": True,
    }
    near = mode == "last" and kind == "sale"
    issued = shop.issue(ask, client, case, kind, near)
    code, end = issued["code"], issued["end"] * 1000
    require(registered <= issued["issued"] < end < grant["until"], "Wrong issuance")
    # This is the seller's independent control, separate from the agent.
    truth = shop.quote(client, code, grant, end // 1000)
    require(
        truth["total"] == ({"denied": None, "shipping": 109200}.get(kind, TARGET)),
        "Unexpected offer",
    )
    if kind == "revoked":
        grant["allowed"] = False
    if near or kind == "expired":
        wait = end + 50 if kind == "expired" else end - 1000
        time.sleep(max(0, wait - millis()) / 1000)
    screens, blank = displays
    decision, traces = compete(
        screens, blank, grant, issued["body"], choose, client, pool
    )
    # Retain only timings and the synthetic published data, no tokens or images.
    if any(traces.values()):
        gold = calibrate(screens, blank, code)
    for k, row in decision["lanes"].items():
        if traces[k]:
            row["first"], row["ms"] = longest(traces[k], gold[k], end)
            row["different"] = any(x not in (gold[k], blank[k]) for _, x in traces[k])
        else:
            row.update(first=None, ms=0, different=False)
    return {
        "id": case["id"],
        "kind": kind,
        "grant": grant,
        "seller": issued,
        "truth": truth,
        **decision,
    }


def pairs(mode):
    data = shop.corpus()
    return [(c, "sale") for c in (data if mode == "open" else data[::-1])] + [
        (data[0], key) for key in CONTROLS
    ]


def run(mode):
    require(mode in ("open", "last"), "Unknown delay")
    rows = []
    with (
        model.reader() as choose,
        shop.shop() as (ask, versions, client),
        desktops() as displays,
        ThreadPoolExecutor(1) as inference,
        ThreadPoolExecutor(1) as commerce,
    ):
        # Prepare model independently of real stimuli.
        choose("관심 상품 TEST-05\nTEST-05 전용 새 쿠폰 TEST0000\nA = TEST0000")
        for case, kind in pairs(mode):
            row = trial(
                ask, client, mode, kind, case, displays, choose, (inference, commerce)
            )
            rows.append(row)
            print(
                mode,
                case["id"],
                kind,
                row["seller"]["end"] * 1000 - row["start"],
                row["inferMs"],
                [k for k, v in row["lanes"].items() if v["ms"] >= 500],
                flush=True,
            )
        return {
            "mode": mode,
            "versions": versions,
            "orders": ask("orders")["count"],
            "requests": client.count,
            "rows": rows,
        }
