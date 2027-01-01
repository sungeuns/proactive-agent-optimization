"""Run new public coupon campaigns in isolated WooCommerce, mail and desktop fixtures."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore

from optional.inbox_lab import PIN, lab
from optional.native_display import PANEL
from optional.native_trials import now, publish
from optional.perk_panel import (
    CEILING,
    KEYS,
    PLAN,
    PRICE,
    PROGRESS,
    REFRESH,
    REFRESH_KEYS,
    RESULT,
    RPATH,
    RPROGRESS,
    SECONDS,
    SKU,
    badge,
    choose,
    doc,
    items,
    later,
    local,
)
from optional.variant_panel import utc
from pao.core import Agent, require
from pao.demo import offer
from tools import perks
from tools.basket_choice import verify_quote

from .fresh_trial import inbox
from .inbox_transport import checkpoint
from .perk_store import lab as commerce
from .pool_trial import clock
from .reader import page
from .receipt_trial import wait
from .rule_mail import send
from .rule_pixels import Separate
from .screen import encode
from .skill_trial import compact


class Monitors(Separate):
    def prepare(self, labels=None):
        if labels is None:
            labels = [
                (code, amount)
                for code in ("perk01", "perk02", "perk04", "perk12")
                for amount in (90000, 95000, 97500, 100000)
            ]
        badges = {}
        for code, amount in labels:
            badges[badge(code, amount)] = (
                f"OfferWatch   /   LAMP · {code}",
                f"쿠폰과 배송비 포함   {amount:,}원",
            )
        PANEL.update(badges)

        def prepare_one(screen):
            blank = screen.stable()
            for key in sorted(badges):
                ref = screen.send(key)
                pixels = screen.stable(blank)
                require(pixels not in screen.templates)
                screen.templates[pixels] = key
                screen.close(ref)
                require(screen.stable(pixels) == blank)

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(prepare_one, self.screens))

    def score(self, released, t, truth, receipts):
        self.thread.join(timeout=2)
        require(not self.thread.is_alive())
        if self.error:
            raise self.error
        labels = {}
        for i, (key, trace) in enumerate(zip(self.keys, self.traces, strict=True)):
            labels[key] = encode(trace)["states"]
            r = receipts[key]
            exact = (
                badge(r["code"], r["total"])
                if r and truth.get(r["code"]) == r["total"]
                else None
            )
            self.traces[i] = [
                [
                    ms,
                    raw
                    if raw in ("blank", "unknown")
                    else "exact"
                    if raw == exact
                    else "wrong",
                ]
                for ms, raw in trace
            ]
        return labels, self.finish(start=released, end=t, eligible=bool(truth))


def trial(n, box, ask, pid, phones, home, refresh=False):
    keys = REFRESH_KEYS if refresh else KEYS
    case = (REFRESH if refresh else PLAN)[n]
    kind = case[0]
    revoked = kind == "revoked"
    quota = SECONDS * 1000 - 240
    local_request = local(case, clock() + 600)
    codes = local_request["allowed"]
    capacity = BoundedSemaphore(7)
    approved = {}

    def reopen(key):
        return Agent(home / (key + ".db"), clock)

    prior = ask("rest", id=pid, coupon="")
    verify_quote(prior, SKU, PRICE, 10000, "never")
    require(prior["total"] == PRICE)
    for key in keys:
        a = reopen(key)
        base_offer = offer(1, prior["total"], sku=SKU)
        sid = a.propose(
            base_offer,
            "private",
            approved=True,
            ceiling=CEILING,
            kind="price",
            expires=perks.stamp(local_request["expires"]),
        )
        require(a.decide(sid, base_offer, 1, "init", activate=True) == "duplicate")
        if revoked:
            a.revoke(sid)
        require((a.watch(sid)["state"] == "active") == (not revoked))
        approved[key] = sid
    anchors = [checkpoint(box, i) for i in range(8)]
    epoch = clock() + 3
    base = epoch * 1000
    deadline = epoch + SECONDS
    phones.start(epoch, keys, coverage_ms=SECONDS * 1000)

    def ms():
        return now() - base

    def cart(code):
        start = ms()
        raw = ask("rest", id=pid, coupon=code)
        end = ms()
        if raw["status"] == "ready":
            verify_quote(raw, SKU, PRICE, raw["discount"], "required")
        else:
            require(raw["status"] == "coupon_rejected")
        return {"code": code, "start": start, "end": end, "quote": raw}

    def handle(key, i, body):
        agent = reopen(key)
        sid = approved[key]
        active = agent.watch(sid)["state"] == "active"
        received = perks.parse(body, key in ("typed", "latest_json"))
        targets = choose(key, received, local_request, utc(clock()), not active)
        at = ms()

        def check(code):
            require(active and code in codes)
            queued = ms()
            with capacity:
                if ms() >= quota:
                    return None
                return {"queued": queued, **cart(code)}

        def good(c):
            return (
                c is not None
                and c["quote"]["status"] == "ready"
                and c["quote"]["total"] <= CEILING
            )

        if key == "all":
            with ThreadPoolExecutor(3) as pool:
                calls = list(pool.map(check, targets))
        else:
            calls = []
            for code in targets:
                calls.append(check(code))
                if good(calls[-1]) or calls[-1] is None:
                    break
        winners = [r for r in calls if good(r)]
        commit = repeat = chosen = None
        decision = "revoked" if not active else "no_match"
        if winners and ms() < quota:
            selected = min(winners, key=lambda c: c["quote"]["total"])
            amount = selected["quote"]["total"]
            coupon = selected["code"]
            snap = offer(2, amount, sku=SKU, until=perks.stamp(received["until"]))
            decision = agent.decide(sid, snap, 2, coupon)
            commit = ms()
            if decision == "recorded":
                chosen = coupon
                if commit < quota:
                    phones.sent[key] = ms()
                    phones.screens[i].send(badge(coupon, amount), timeout=130)
            repeat = reopen(key).decide(sid, snap, 2, coupon)
        elif ms() >= quota:
            decision = "slow"
        return {
            "at": at,
            "targets": targets,
            "calls": calls,
            "commit": commit,
            "decision": decision,
            "replay": repeat,
            "chosen": chosen,
        }

    def announce(key, j):
        start = ms()
        body = perks.render(
            updated["notice"] if key in ("latest", "latest_json") else notice,
            key in ("typed", "latest_json"),
        )
        prepared = ms()
        (sent,) = send(box, j, base, [(0, body)])
        return [start, prepared, *sent[1:]]

    def control():
        with ThreadPoolExecutor(3) as pool:
            return list(pool.map(cart, [r["code"] for r in notice["coupons"]]))

    def reset():
        wait(base, SECONDS * 1000)
        require(
            ask("perk", op="stop", ids=result["ids"]) == {"draft": len(result["ids"])}
        )
        return ms()

    with ThreadPoolExecutor(22) as pool:
        readers = {}
        for i, key in enumerate(keys):
            j = (n + i) % 8
            readers[key] = pool.submit(
                inbox,
                box,
                j,
                base,
                anchors[j],
                lambda body, key=key, i=i: handle(key, i, body),
            )
        wait(base)
        began = ms()
        result = ask(
            "perk", op="issue", coupons=items(case), later=later(case), until=deadline
        )
        released = ms()
        end = pool.submit(reset)
        require(result["coupons"] == items(case))
        notice = doc(result["coupons"], deadline)
        require(all(result[k] == notice[k] for k in ("price", "shipping", "threshold")))
        compare = pool.submit(control)
        (item,) = ask("pages", ids=[pid])
        require(
            item["sku"] == SKU and item["stock"] and page(item["html"], False) == PRICE
        )
        updated = {}
        if refresh:
            started = ms()
            rows = ask("perk", op="refresh", ids=result["ids"])["coupons"]
            updated = {"start": started, "end": ms(), "notice": doc(rows, deadline)}
        ready = ms()
        require(ready < quota)
        writers = {}
        for offset in range(8):
            idx = (offset + 2 * n) % 8
            key = keys[idx]
            writers[key] = pool.submit(announce, key, (idx + n) % 8)
        sent = {k: f.result() for k, f in writers.items()}
        read = {k: f.result() for k, f in readers.items()}
        controls = compare.result()
        reset_at = end.result()
    require(all(released <= c["start"] <= c["end"] < 5000 for c in controls))
    truth = {
        r["code"]: r["quote"]["total"]
        for r in controls
        if not revoked
        and r["code"] in codes
        and r["quote"]["status"] == "ready"
        and r["quote"]["total"] <= CEILING
    }
    receipts = {}
    for key in keys:
        evidence = reopen(key).receipts()
        require(len(evidence) <= 1)
        if evidence:
            (e,) = evidence
            receipts[key] = {
                "sku": e["sku"],
                "code": e["event_id"],
                "total": e["total"],
                "until": e["valid_until"],
            }
        else:
            receipts[key] = None
    labels, screens = phones.score(released, 5000, truth, receipts)
    after = cart("perk01")
    require(
        after["quote"]["status"] == "coupon_rejected" and ask("orders") == {"count": 0}
    )
    return {
        "n": n,
        "case": list(case),
        "prior": prior,
        "local": local_request,
        "deadline": deadline,
        "began": began,
        "released": released,
        "notice": notice,
        **({"refresh": updated} if refresh else {}),
        "page": item["html"],
        "ready": ready,
        "sent": sent,
        "read": read,
        "control": controls,
        "reset": reset_at,
        "after": after,
        "screens": screens,
        "labels": labels,
        "unknown": phones.errors,
        "receipts": receipts,
        "orders": 0,
    }


def run(smoke, refresh=False):
    result, progress, campaigns = (
        (RPATH, RPROGRESS, REFRESH) if refresh else (RESULT, PROGRESS, PLAN)
    )
    require(smoke or not result.exists())
    data = (
        json.loads(progress.read_bytes())
        if progress.exists() and not smoke
        else {"smtp": PIN, "rows": []}
    )
    rows = data["rows"]
    plan = (20, 24, 30) if smoke else range(len(campaigns))
    require(
        [r["case"] for r in rows] == [list(campaigns[i]) for i in plan[: len(rows)]]
    )
    with ExitStack() as stack, lab(8) as box, commerce() as ask:
        require(data.setdefault("versions", ask("versions")) == ask("versions"))
        pid = ask(
            "seed",
            items=[{"sku": SKU, "price": PRICE}, {"sku": "OTHER", "price": 90000}],
            before_coupon=False,
        )["ids"][SKU]
        require(ask("perk", op="prepare") == {"ready": True})
        phones = Monitors(stack)
        phones.prepare()
        step = len(rows) % 8
        phones.screens = phones.screens[step:] + phones.screens[:step]
        for n in plan[len(rows) :]:
            with TemporaryDirectory() as folder:
                row = trial(n, box, ask, pid, phones, Path(folder), refresh)
            phones.screens.append(phones.screens.pop(0))
            rows.append(row)
            if not smoke:
                publish(progress, compact(data))
            print(
                n,
                row["case"][0],
                row["ready"],
                [
                    (
                        k,
                        v["chosen"],
                        row["screens"][k]["score"]["outcome"],
                    )
                    for k, v in row["read"].items()
                ],
                len(row["unknown"]),
                flush=True,
            )
    if not smoke:
        with result.open("xb") as out:
            out.write(compact(data) + b"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    m = cli.add_mutually_exclusive_group(required=True)
    m.add_argument("--smoke", action="store_true")
    m.add_argument("--measure", action="store_true")
    m.add_argument("--refresh", action="store_true")
    args = cli.parse_args()
    run(args.smoke, args.refresh)
