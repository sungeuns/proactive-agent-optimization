"""Paired one-unit quote choices on temporary WooCommerce and private virtual screens."""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.native_display import PANEL
from optional.native_trials import now, publish
from pao.core import Agent
from pao.demo import offer
from tools.basket_choice import choose, estimate, options, verify_quote
from tools.zone_offer import sentence

from .basket_store import PRICES, lab
from .buyer import setup
from .prices import require
from .probe import ROOT
from .reader import SKU, page
from .receipt_trial import wait
from .screen import Session
from .skill_trial import compact
from .sweep_trial import clock
from .sweep_wire import tag

LANES = ("html", "markup", "plain", "first", "copy", "typed", "undo", "pair")
PLAN = tuple(
    ("normal", p, b, 15000, "either") for p in PRICES for b in (False, True)
) + (
    ("cheap", 100000, False, 5000, "either"),
    ("tie", 100000, False, 10000, "either"),
    ("stale", 100000, False, 15000, "either"),
    ("stale", 100000, True, 15000, "either"),
    ("required", 100000, False, 15000, "required"),
    ("required", 100000, True, 15000, "required"),
    ("never", 100000, True, 15000, "never"),
    ("never", 110000, True, 15000, "never"),
    ("revoke", 100000, True, 15000, "either"),
    ("revoke", 100000, False, 15000, "either"),
)
REPORT = ROOT / "results/basket-woo.json"
PENDING = ROOT / "artifacts/basket-progress.json"


def conditions(spec):
    name, _, before, fee, _ = spec
    return {
        "minimum": 100000,
        "fee": fee,
        "before_coupon": before if name != "stale" else not before,
    }


def display(choice, amount):
    return f"cart_{choice}_{amount}"


def calibration(screens, cases):
    displays = set()
    for name, p, b, fee, approval in cases:
        rule = {"minimum": 100000, "fee": fee, "before_coupon": b}
        values = estimate(p, 10000, rule)
        for k in options(approval):
            if values[k] <= 100000:
                displays.add((k, values[k]))
    for k, v in sorted(displays):
        desc = "쿠폰 적용" if k == "use" else "쿠폰 미사용"
        title = display(k, v)
        PANEL[title] = ("OfferWatch   /   UTC", f"{desc} · 배송비 포함 {v:,}원")
    for screen in screens.screens:
        blank = screen.stable()
        screen.glyphs = {}
        for k, v in sorted(displays):
            key = display(k, v)
            ref = screen.send(key)
            pixels = screen.stable(blank)
            require(pixels not in screen.templates, "Overlapping price labels")
            screen.templates[pixels] = "wrong"
            screen.glyphs[key] = pixels
            screen.close(ref)
            require(screen.stable(pixels) == blank, "Uncleared calibration")


def document(key, doc, terms):
    body = doc["markup" if key == "markup" else "html"]
    if key in ("copy", "typed"):
        body += "<p>" + sentence("KR", terms, "ko") + "</p>"
        if key == "typed":
            body += (
                '<script type="application/json" id="shipping">'
                + compact(terms).decode()
                + "</script>"
            )
    return body


def decide(key, doc, grant):
    p = page(doc, key == "markup")
    if grant != "either":
        return p, options(grant)
    if key == "pair":
        return p, options(grant)
    if key in ("copy", "typed"):
        phrase = re.search(r"<p>(KR 배송비 [^<>]*)</p>", doc)
        m = re.fullmatch(
            r"KR 배송비 ([0-9,]+)원\. 쿠폰 적용 (전|후) 주문액이 ([0-9,]+)원 이상이면 무료입니다\.",
            phrase[1],
        )
        rule = {
            "minimum": int(m[3].replace(",", "")),
            "fee": int(m[1].replace(",", "")),
            "before_coupon": m[2] == "전",
        }
        if key == "typed":
            data = json.loads(doc.split('id="shipping">')[1].split("</script>")[0])
            require(data == rule, "Disagreeing shipping evidence")
            rule = data
        return p, (choose(estimate(p, 10000, rule), grant),)
    return p, ("use" if key in ("html", "markup") else key,)


def quote(ask, product, method):
    before = now()
    result = ask("basket", id=product, policy=method)
    return result | {"start": before, "end": now()}


def references(ask, product, mode):
    a = now()
    raw = ask("rest", id=product, coupon="save10" if mode == "use" else "")
    return [a, now(), raw]


def trial(ask, product, pool, screens, home, spec, docs):
    kind, p, b, fee, approval = spec
    ask("terms", before_coupon=b, cost=fee)
    initial = ask("rest", id=product, coupon="" if approval == "never" else "save10")
    verify_quote(initial, SKU, 150000, 10000, approval)
    users = {}
    for k, screen in zip(LANES, screens.screens, strict=True):
        for mark in screen.glyphs.values():
            screen.templates[mark] = "wrong"
        folder = home / k
        folder.mkdir()
        setup(folder, initial["total"])
        user = Agent(folder / "watch.db", clock)
        sid = (folder / "id").read_text()
        require(user.watch(sid)["state"] == "active", "Not enrolled")
        users[k] = (user, sid)
    epoch = clock() + 2
    base = epoch * 1000
    scheduled = ask("discovery", op="schedule", first=epoch, end=epoch + 2, price=p)
    require(scheduled == {"alarm": epoch, "end": epoch + 2}, "Not scheduled")
    revoked = None
    if kind == "revoke":
        for user, sid in users.values():
            user.revoke(sid)
        revoked = now()
    require(now() < base - 350, "Late enrollment")
    screens.start(epoch, LANES, coverage_ms=2000)
    wait(base, 25)
    began = now()
    policy = pool.submit(ask, "terms_signal")
    raw = ask("discovery", op="snapshot")
    actual = policy.result()
    require(
        actual == {"before_coupon": b, "minimum": 100000, "fee": fee}, "Store changed"
    )
    disclosed = conditions(spec)
    reads = {}
    jobs = {}
    wanted = {}
    for k in LANES:
        if revoked:
            break
        body = document(k, raw, disclosed)
        key = tag(body.encode())
        docs[key] = body
        price, methods = decide(k, body, approval)
        require(price == p, "Missed sale")
        reads[k] = [key, now()]
        wanted[k] = methods
    sent = now()
    order = list(wanted)
    offset = getattr(screens, "offset", 0)
    for k in order[offset:] + order[:offset]:
        methods = wanted[k]
        jobs[k] = [pool.submit(quote, ask, product, m) for m in methods]
    truths = {k: pool.submit(references, ask, product, k) for k in ("plain", "use")}
    lanes = {}
    for k, futures in jobs.items():
        checks = [f.result() for f in futures]
        amounts = dict(
            verify_quote(c["quote"], SKU, p, 10000, approval) for c in checks
        )
        option = min(amounts, key=lambda key: amounts[key])
        total = amounts[option]
        user, sid = users[k]
        state = user.decide(
            sid, offer(2, total=total, sku=SKU, until=epoch + 2), 2, "basket-check"
        )
        if state == "recorded":
            require(total <= 100000, "Wrong price notification")
            target = screens.screens[LANES.index(k)]
            label = display(option, total)
            mark = target.glyphs[label]
            target.templates[mark] = "exact"
            screens.sent[k] = now() - base
            target.send(label, timeout=300)
        lanes[k] = {
            "checks": checks,
            "option": option,
            "total": total,
            "state": state,
            "when": now(),
        }
    refs = {k: f.result() for k, f in truths.items()}
    values = {}
    for k, (_, _, q) in refs.items():
        route, amount = verify_quote(q, SKU, p, 10000, "either")
        require(k == route, "Wrong control")
        values[k] = amount
    best = values[choose(values, approval)]
    require(now() < base + 2000, "Late quote")
    wait(base, 2040)
    after = ask("rest", id=product, coupon="" if approval == "never" else "save10")
    require(after == initial, "No recovery")
    ask("discovery", op="cancel")
    views = screens.finish(start=0, end=2000, eligible=best <= 100000 and not revoked)
    return {
        "spec": spec,
        "initial": initial,
        "after": after,
        "base": base,
        "scheduled": scheduled,
        "actual": actual,
        "disclosed": disclosed,
        "revoked": revoked,
        "began": began,
        "reads": reads,
        "sent": sent,
        "controls": refs,
        "lanes": lanes,
        "screens": views,
        "receipts": {
            k: [[r["sku"], r["total"]] for r in a.receipts()]
            for k, (a, _) in users.items()
        },
    }


REPEAT = REPORT.with_name("basket-repeat.json")
PROGRESS = PENDING.with_name("basket-repeat-progress.json")


class TimedSession(Session):
    """Same grading and acquisition times. Keep distinct causes of unknown samples."""

    def watch(self):
        import hashlib

        from optional.native_trials import check_drift, ms

        self.errors = []
        try:
            epoch, steady = now(), ms()
            while now() < self.origin - 300:
                if self.stop.wait(0.03):
                    return
            while now() < self.origin + self.coverage_ms + 400:
                for k, screen, series in zip(
                    self.keys, self.screens, self.traces, strict=True
                ):
                    start = now()
                    pixels = screen.pixels()
                    end = now()
                    state = screen.templates.get(
                        hashlib.sha256(pixels).hexdigest(), "unknown"
                    )
                    if state == "unknown" or not 0 <= end - start <= 2:
                        self.errors.append([k, len(series), end - start, state])
                        state = "unknown"
                    t = (start if state == "blank" else end) - self.origin
                    require(not series or series[-1][0] < t, "Clock change")
                    series.append([t, state])
                if self.stop.wait(0.023):
                    return
            check_drift(epoch, steady)
        except Exception as exc:  # noqa: BLE001 - joined and raised by Session.finish
            self.error = exc


def run(probe=False, repeat=False):
    target = PROGRESS if repeat else PENDING
    cases = (PLAN[10], PLAN[11]) if probe else PLAN
    with (
        lab() as ask,
        ExitStack() as stack,
        ThreadPoolExecutor(4 if repeat else 11) as pool,
    ):
        product = ask(
            "seed", items=[{"sku": SKU, "price": 150000}], before_coupon=True
        )["ids"][SKU]
        data = {"versions": ask("versions"), "docs": {}, "rows": []}
        screens = (TimedSession if repeat else Session)(stack)
        calibration(screens, cases)
        print(
            "Calibrated",
            len(screens.screens[0].glyphs),
            "amount and coupon labels",
            flush=True,
        )
        for i, spec in enumerate(cases):
            if repeat:
                screens.offset = i % len(LANES)
            with TemporaryDirectory(prefix="ow-basket-watch-") as home:
                row = trial(ask, product, pool, screens, Path(home), spec, data["docs"])
            if repeat:
                row["unknown"] = screens.errors
                row["offset"] = screens.offset
            data["rows"].append(row)
            print(
                spec, [row["screens"][k]["score"]["outcome"] for k in LANES], flush=True
            )
            screens.screens.append(screens.screens.pop(0))
            if not probe:
                publish(target, compact(data))
        data["orders"] = ask("orders")["count"]
        require(data["orders"] == 0, "Unexpected order")
        if not probe:
            publish(target, compact(data) + b"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--probe", action="store_true")
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--repeat", action="store_true")
    args = cli.parse_args()
    run(args.probe, args.repeat)
