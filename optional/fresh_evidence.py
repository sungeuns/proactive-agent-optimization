"""Offline reconstruction of public group synchronization, quotes, receipts and screens."""

import itertools
import json
from statistics import median

from pao.core import require
from tools import option_updates, variants

from .fresh_panel import KEYS, PLAN, RESULT, ROOT, SIZES, data, mail, publications, sku
from .inbox_lab import PIN
from .variant_evidence import quote, score
from .variant_markup import products
from .woo.rule_mail import wire
from .woo.screen import decode, encode, inspect

SAMPLE = ROOT / "examples/option-updates/measured.json"
EARLY = ROOT / "results/fresh-initial.json"


def possible(doc, active):
    return [
        v["sku"]
        for v in doc["items"]
        if v["sku"] in active
        and v["stock"]
        and (
            v["price"] <= 95000
            or (100000 if doc["terms"]["before_coupon"] else 110000)
            <= v["price"]
            <= 110000
        )
    ]


def expected(k, case, snapshots, active):
    mode, steps, _ = case
    last = snapshots[steps]
    if k == "cached":
        return ("empty" if mode == "cold" else "cached"), [], False
    if k == "all":
        return "direct", active, False
    if k == "last":
        prev = snapshots[steps - 1]
        diff = [
            x["sku"]
            for x, y in zip(last["items"], prev["items"], strict=True)
            if x != y or last["terms"] != prev["terms"]
        ]
        return "direct", [s for s in active if s in diff], False
    if k in ("html", "linked"):
        return "full", possible(last, active), False
    if k == "fetch":
        return "fetched", possible(snapshots[-1], active), True
    width = 1 if k == "one" else 3
    if steps > width or mode == "cold":
        return "recovered", possible(snapshots[-1], active), True
    return "merged", possible(last, active), False


def check_change(body, shots, width):
    event = option_updates.decode(body)
    base = shots[-(width + 1) :]
    touched = {}
    for a, b in itertools.pairwise(base):
        for before, after in zip(a["items"], b["items"], strict=True):
            if before != after:
                touched[after["sku"]] = after
    require(
        event["from"] == base[0]["revision"]
        and event["edits"] == list(touched.values())
    )
    for ref in base[:-1]:
        require(option_updates.resolve(ref, event) == ("merged", shots[-1]))


def audit(r, n, initial=False):
    case = PLAN[n]
    mode, steps, i = case
    require(r["n"] == n and list(case) == r["case"] and not r["orders"])
    require(r["records"] == data(case))
    require(
        0 <= r["began"] <= r["released"] <= r["ready"] < 4760 and r["reset"] >= 5000
    )
    snapshots = publications(r["records"], r["deadline"])
    current = snapshots[-1]
    docs = snapshots[: steps + 1]
    universe = list(map(sku, SIZES))
    target = sku(i)
    active = [s for s in universe if mode != "revoked" or s != target]
    require(not possible(snapshots[0], universe))
    catalog = {v["sku"]: v for v in current["items"]}
    control = r["control"]
    require(max(r["released"], 1500) <= control["start"] <= control["end"] < 5000)
    require(r["after"]["start"] >= r["reset"])
    amount = quote(control, target, catalog[target], True)
    require(quote(r["after"], target, {"stock": True, "price": 150000}, True) == 140000)
    truth = {target: amount} if target in active and amount <= 100000 else {}
    require(list(truth) == possible(current, active))
    require(all(k in KEYS for k, *_ in r["unknown"]))
    entry = {"case": r["case"], "eligible": bool(truth), "by": {}}
    for field in ("read", "receipts", "screens", "sent", "labels"):
        require(set(r[field]) == set(KEYS))
    concurrent = []
    for j, k in enumerate(KEYS):
        x = r["read"][k]
        body = x["body"]
        require(mail(k, docs) == body)
        if k == "linked":
            require(
                products(body) == {t: docs[-1][t] for t in ("items", "until", "group")}
            )
        if k in ("one", "three"):
            check_change(body, docs, 1 if k == "one" else 3)
        began, made, posted, ack, length = r["sent"][k]
        require(r["ready"] <= began <= made <= posted <= ack)
        require(x["ready"] < 0 and posted <= x["arrival"] <= x["at"])
        require(len(wire((n + j) % 8, body)) == length == x["inbox"] - 129)
        state, targets, get = expected(k, case, snapshots, active)
        require(
            state == x["status"]
            and targets == x["targets"]
            and len(targets) == len(x["calls"])
        )
        require(len(x["downloads"]) == int(get))
        extra = 0
        if get:
            ((start, end, extra),) = x["downloads"]
            require(
                x["arrival"] <= start <= end <= x["at"]
                and extra == len(variants.render(current))
            )
        chosen = None
        commit = None
        count = 0
        for name, call in zip(targets, x["calls"], strict=True):
            if call is None:
                continue
            count += 1
            require(
                name in active
                and x["at"] <= call.get("queued", call["start"]) <= call["start"] < 4760
            )
            concurrent.extend([(call["start"], 1), (call["end"], -1)])
            value = quote(call, name, catalog[name], True)
            require(call["end"] <= call["commit"])
            if call["status"] == "slow":
                require(call["commit"] >= 4760 and call["repeat"] is None)
            elif name in truth:
                require(
                    chosen is None
                    and call["status"] == "recorded"
                    and call["repeat"] == "inactive"
                )
                chosen = {"sku": name, "total": value}
                commit = call["commit"]
            else:
                require(
                    value > 100000
                    and call["status"] == "ineligible"
                    and call["repeat"] == "duplicate"
                )
        require(chosen == r["receipts"][k])
        screen = r["screens"][k]
        if screen["requested_ms"] is not None:
            require(commit is not None and commit <= screen["requested_ms"] < 4760)
        result = score(r, k, chosen, truth, end=5000)
        slow = {
            idx
            for lane, idx, delay, state in r["unknown"]
            if lane == k and delay > 2 and state != "unknown"
        }
        samples = [
            v for idx, v in enumerate(decode(screen["samples"])) if idx not in slow
        ]
        secondary = inspect(
            encode(samples), start=r["released"], end=5000, eligible=bool(truth)
        )
        warm = (
            len(variants.render(snapshots[0]))
            if k in ("one", "three", "cached") and mode != "cold"
            else 0
        )
        entry["by"][k] = {
            "checks": count,
            "planned": len(targets),
            "saved": int(chosen is not None),
            "confirmed": int(result["confirmed"]),
            "sensitivity": int(secondary["confirmed"]),
            "unknown": int(not result["coverage"] or "ambiguous" in result["flags"]),
            "bad": int(
                bool(
                    set(result["flags"])
                    & {
                        "incorrect",
                        "duplicate",
                        "early",
                        "late",
                        "unauthorized",
                        "visible_at_or_after_end",
                    }
                )
            ),
            "mail": length,
            "body": len(body),
            "snapshot": extra,
            "initial": warm,
            "gets": int(get),
            "delay": result["brackets"][0]["by"] - r["released"]
            if result["confirmed"]
            else None,
        }
    level = 0
    for _, delta in sorted(concurrent):
        level += delta
        if not initial:
            require(0 <= level <= 7)
    return entry


def load(file=RESULT, initial=False):
    data = json.loads(file.read_bytes())
    require(
        data["smtp"] == PIN
        and data["versions"]
        == {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "UTC",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        }
    )
    require(len(data["rows"]) == (2 if initial else len(PLAN)))
    return [audit(r, n, initial) for n, r in enumerate(data["rows"])]


def summary(rows):
    for part in (rows[:24], rows[24:]):
        if not part:
            continue
        print(len(part), "opportunities", sum(r["eligible"] for r in part))
        print(
            "checks planned saved confirmed secondary uncertain bad GET mail body HTTP_body initial_body median_delay"
        )
        for k in KEYS:
            by = [r["by"][k] for r in part]
            delays = [r["delay"] for r in by if r["delay"] is not None]
            print(
                k,
                *(
                    sum(r[name] for r in by)
                    for name in (
                        "checks",
                        "planned",
                        "saved",
                        "confirmed",
                        "sensitivity",
                        "unknown",
                        "bad",
                        "gets",
                        "mail",
                        "body",
                        "snapshot",
                        "initial",
                    )
                ),
                median(delays) if delays else "-",
            )


if __name__ == "__main__":
    summary(load())
