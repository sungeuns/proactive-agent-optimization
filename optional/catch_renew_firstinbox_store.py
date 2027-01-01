"""Check isolated guest Store API observations and replay interrupted alert decisions."""

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "catch-renew-firstinbox-store"
RAW = ROOT / f"results/measured/{NAME}.json"
CHAIN = ROOT / f"results/measured/{NAME}-chain.json"
OUT = ROOT / f"results/{NAME}.json"
PINS = {
    "research/catch-renew-firstinbox-store-chain-plan.ko.md": "7fceddc1102d5a1fa78c3864dd0c6df2a141b4473e4e0695d96b7c1e915af814",
    "research/catch-renew-firstinbox-store-extension.ko.md": "9a8f3c1c7cb43735f2dd25147dd9a296dc96daabac29a299304caf53bda60b62",
    "research/catch-renew-firstinbox-store-plan.ko.md": "37bacb0918f74153c7e4538afab6d60149d5b99ee6b6577fed70297b28dc6ed1",
    "optional/catch_renew_firstinbox_store.php": "2719576187f2b8de25718725ad8ebbc31443042195c44cf311c6c2493d02ed9e",
    "optional/catch_renew_firstinbox_store_chain_live.py": "d7f40ac345abea9c36365d6c5e9faaafd98464f9974f6082560a03ee54b691f0",
    "optional/catch_renew_firstinbox_store_live.py": "b57f42e61265c8794b28b6faa565b941223150b4572d7e150f3357e867d390ac",
    "optional/catch_renew_firstinbox_store_chain_run.sh": "3890ac05d9d47404d9afbf8f784c47615321cb32f7c6eca15dead0f22d7643aa",
    "optional/catch_renew_firstinbox_store_run.sh": "441e6508d3244e86bd5d324db15cc16073aa47b8211f56c58b0ddfd6521853b4",
    "results/measured/catch-renew-firstinbox-store-chain.json": "e1ea3ed04a61a83208b421b8ded57356977b24adf16ffed9c9fe45cfc3a17d3a",
    "results/measured/catch-renew-firstinbox-store.json": "127ef0b83df86dbe79151883c080abddc3dec4d85b22772ac40776895f18fa8f",
}
PRICES = [94000, 94999, 95000, 95001, 96999, 97000, 97001, 98000, 99999, 100000]
SHIPPING = (
    [(97000, 4000)] * 2
    + [(95000, 4000), (95000, 5000)]
    + [(100000, 5000)] * 2
    + [(97000, 5000)] * 2
)
PHASES = [
    "start",
    "stable",
    "lower_threshold",
    "raise_fare",
    "raise_threshold",
    "expiry",
    "restore_threshold",
    "stable_after",
]
METHODS = (
    "cart_only",
    "all",
    "products",
    "settings",
    "active",
    "split",
    "schedule",
    "prior_due",
    "schedule_due",
)
ZONES = ["UTC", "Asia/Seoul"]


def need(value):
    if not value:
        raise ValueError("FirstInbox Store API observation mismatch")


def encode(value):
    return json.dumps(value, separators=(",", ":")).encode()


def marker(values):
    return hashlib.sha256(encode(values)).hexdigest()[:32]


def validate_public(read, frame, seed, expiry):
    minimum, fare = SHIPPING[frame]
    need(read["prices"] == PRICES and read["end"] == seed["end"] > read["at"])
    need(read["terms"] == [minimum, fare, 3000, expiry])
    active = read["at"] <= expiry
    need(active == (frame < 5))
    need(
        read["markers"]
        == [
            marker(read["terms"]),
            marker([*read["terms"], active]),
            marker([minimum, fare]),
            marker([3000, expiry, active]),
        ]
    )
    need(re.fullmatch("[a-f0-9]{64}", read["sha256"]) and read["bytes"] > 0)
    need(read["modified"] and type(read["sql"]) is int and read["sql"] >= 0)


def truth(frame, slot):
    subtotal = PRICES[slot % 10]
    discount = 3000 if slot >= 10 and frame < 5 else 0
    minimum, fare = SHIPPING[frame]
    shipping = 0 if subtotal - discount >= minimum else fare
    return [subtotal, discount, shipping, subtotal - discount + shipping, []]


def validate_cart(item, frame, kind, slot, before, after):
    number, start, end, codes, size, rows = item
    need(type(number) is int and number == slot and before <= start <= end <= after)
    need(size > 0 and 1 <= len(rows) <= 2)
    want = [200] if kind == "return" else [200, 200, 201]
    if kind != "return" and slot >= 10:
        want += [200] if frame < 5 else [400, 200]
    if len(rows) == 2:
        need(kind == "return" and frame >= 5 and slot >= 10)
        need(rows[0][-1] == ["woocommerce_rest_cart_coupon_error"])
        want += [200]
    need(codes == want)
    for subtotal, discount, shipping, total, errors in rows:
        need(
            all(
                type(x) is int and x >= 0 for x in (subtotal, discount, shipping, total)
            )
        )
        need(
            subtotal == PRICES[slot % 10]
            and discount in (0, 3000)
            and shipping in (0, 4000, 5000)
        )
        need(total == subtotal - discount + shipping and isinstance(errors, list))
    if kind != "return":
        need(rows == [truth(frame, slot)])
    return end


def validate(store, zone, *, selective=False):
    need(store["versions"]["timezone"] == zone and store["orders"] == 0)
    need(
        store["versions"]["wordpress"] == "7.2"
        and store["versions"]["woocommerce"] == "11.4.1"
    )
    ids = store["seed"]["ids"]
    need(len(ids) == 10 and ids == sorted(set(ids)))
    frames = store["frames"]
    need(len(frames) == 8)
    early, late = [frames[n]["public"]["terms"][-1] for n in (0, 4)]
    need(early > store["seed"]["end"] > late)
    order = list(range(20))
    if zone == ZONES[1]:
        order.reverse()
    previous = 0
    for i, frame in enumerate(frames):
        before, after = frame["public"], frame["after"]
        for read in (before, after):
            validate_public(read, i, store["seed"], early if i < 4 else late)
            need(
                all(
                    read[k] == frames[0]["public"][k]
                    for k in ("sha256", "modified", "bytes")
                )
            )
        need(previous <= before["at"] <= after["at"])
        current = before["at"]
        for kind in ("return", "fresh") if i else ("prime",):
            need(len(frame[kind]) == 20)
            for slot, cart in zip(order, frame[kind], strict=True):
                if selective and kind == "return" and cart is None:
                    continue
                current = validate_cart(cart, i, kind, slot, current, after["at"])
        previous = after["at"]


def applied(public, slot):
    minimum, cost, amount, until = public["terms"]
    price = public["prices"][slot % 10]
    discount = amount if slot >= 10 and public["at"] <= until else 0
    return discount, cost if price - discount < minimum else 0


def changed(previous, current, slot, method):
    if method in ("cart_only", "all"):
        return True
    if (
        previous["sha256"] != current["sha256"]
        or previous["modified"] != current["modified"]
    ):
        return True
    if method == "products":
        return False
    if method in ("settings", "active"):
        index = int(method == "active")
        return previous["markers"][index] != current["markers"][index]
    if method == "split":
        return previous["markers"][2] != current["markers"][2] or (
            slot >= 10 and previous["markers"][3] != current["markers"][3]
        )
    if method != "schedule":
        raise ValueError("Unsupported selection method")

    return applied(previous, slot) != applied(current, slot)


def extra(public, method):
    if method in ("cart_only", "all", "products", "prior_due"):
        return 0
    if method in ("schedule", "schedule_due"):
        return len(encode(public["terms"]))
    if method == "split":
        return len(encode(public["markers"][2:]))
    return len(encode(public["markers"][int(method == "active")]))


def quote(cart):
    row = cart[-1][-1]
    return None if row[-1] else row[3]


def evaluate(store, step, method, kind="return", cap=None, offset=0):
    old, now = store["frames"][step - 1 : step + 1]
    previous, current = old["public"], now["public"]
    prior = {cart[0]: quote(cart) for cart in old["fresh" if step > 1 else "prime"]}
    fresh = {cart[0]: quote(cart) for cart in now["fresh"]}
    public = int(method not in ("cart_only", "prior_due"))
    result = Counter(
        public=public,
        requests=public,
        quotes=0,
        cart_calls=0,
        opportunities=0,
        correct=0,
        wrong_amount=0,
        over_budget=0,
        missed=0,
        withheld=0,
        changed_totals=0,
        stale_reused=0,
        selected=0,
    )
    if cap is None:
        result.update(
            payload_bytes=public * current["bytes"], marker_bytes=extra(current, method)
        )
    for cart in now[kind]:
        slot = cart[0]
        expected = fresh[slot]
        limit = current["prices"][slot % 10] + offset
        eligible = expected <= limit
        result["opportunities"] += int(eligible)
        result["changed_totals"] += int(prior[slot] != expected)
        newly = eligible and prior[slot] > limit
        result["newly_eligible"] += int(newly)
        check = changed(
            previous,
            current,
            slot,
            {"prior_due": "cart_only", "schedule_due": "schedule"}.get(method, method),
        )
        skip = method == "prior_due" and prior[slot] > limit
        if method == "schedule_due" and check:
            discount, shipping = applied(current, slot)
            skip = current["prices"][slot % 10] - discount + shipping > limit
        if skip:
            value = None
            result["filtered"] += 1
        elif check:
            result["selected"] += 1
            calls = len(cart[3])
            count = calls if cap is None else min(calls, cap - result["cart_calls"])
            result["quotes"] += int(count > 0)
            result["cart_calls"] += count
            result["requests"] += count
            if cap is None:
                result["payload_bytes"] += cart[4]
            value = quote(cart) if count == calls else None
        else:
            value = prior[slot]
            result["stale_reused"] += int(value != expected)
        shown = value is not None and value <= limit
        success = shown and value == expected
        result["correct"] += int(success)
        result["new_correct"] += int(success and newly)
        result["wrong_amount"] += int(shown and value != expected)
        result["over_budget"] += int(shown and not eligible)
        result["missed"] += int(eligible and not success)
        result["withheld"] += int(value is None)
    return result


def combined(stores, method, **kwargs):
    result = Counter()
    for store in stores:
        for i in range(1, 8):
            result.update(evaluate(store, i, method, **kwargs))
    return dict(result)


def summary(stores):
    need(len(stores) == 2)
    counts = Counter()
    phase = {}
    for store, zone in zip(stores, ZONES, strict=True):
        validate(store, zone)
        frames = store["frames"]
        for step, frame in enumerate(frames):
            counts["products_get"] += 2
            counts["marker_sql"] += frame["public"]["sql"] + frame["after"]["sql"]
            for kind in ("return", "fresh") if step else ("prime",):
                for item in frame[kind]:
                    counts[kind] += 1
                    counts["cart_calls"] += len(item[3])
                    counts["first_errors"] += int(bool(item[5][0][-1]))
                    counts["coupon_rejected"] += int(400 in item[3])
                    counts["final_errors"] += int(bool(item[5][-1][-1]))
                    counts["total_mismatch"] += int(
                        item[5][-1][3] != truth(step, item[0])[3]
                    )
            if not step:
                continue
            phase.setdefault(PHASES[step], Counter())
            pending = phase[PHASES[step]]
            pending.update(evaluate(store, step, "products"))
            pending["clock_get"] += evaluate(store, step, "active")["cart_calls"]
            pending["split_get"] += evaluate(store, step, "split")["cart_calls"]
            pending["schedule_get"] += evaluate(store, step, "schedule")["cart_calls"]
    return {
        "scope": "Internal guest REST reads in two disposable stores. Replay of independent returns before any display.",
        "observed": dict(counts),
        "native_by_step": phase,
        "existing": {method: combined(stores, method) for method in METHODS},
        "rebuilt": {
            method: combined(stores, method, kind="fresh") for method in METHODS
        },
        "five_gets": {method: combined(stores, method, cap=5) for method in METHODS},
        "six_total_requests": {
            method: combined(
                stores, method, cap=6 if method in ("cart_only", "prior_due") else 5
            )
            for method in METHODS
        },
        "budget_sensitivity": {
            str(offset): {
                method: [
                    result[key]
                    for key in (
                        "opportunities",
                        "correct",
                        "wrong_amount",
                        "over_budget",
                    )
                ]
                for method in ("products", "settings", "schedule")
                if (result := combined(stores, method, offset=offset))
            }
            for offset in (-1, 2000, 4000, 5000)
        },
    }


def chain(stores):
    """Replay actual selective reads. A skipped cart may still hold an expired coupon."""
    count = Counter()
    phases = Counter()
    for store, zone in zip(stores, ZONES, strict=True):
        validate(store, zone, selective=True)
        frames = store["frames"]
        remembered = {row[0]: quote(row) for row in frames[0]["prime"]}
        count["prime_calls"] += sum(len(row[3]) for row in frames[0]["prime"])
        dirty = set()
        for i, frame in enumerate(frames[1:], 1):
            public = frame["public"]
            count["public"] += 1
            count["marker_bytes"] += extra(public, "schedule")
            count["payload_bytes"] += public["bytes"]
            for cart, control in zip(frame["return"], frame["fresh"], strict=True):
                index = control[0]
                count["controls"] += 1
                count["control_calls"] += len(control[3])
                if changed(frames[i - 1]["public"], public, index, "schedule"):
                    dirty.add(index)
                discount, shipping = applied(public, index)
                budget = public["prices"][index % 10]
                need((cart is not None) == (index in dirty and shipping <= discount))
                if cart is not None:
                    count["opened"] += 1
                    count["cart_calls"] += len(cart[3])
                    count["payload_bytes"] += cart[4]
                    count["retries"] += len(cart[3]) - 1
                    phases[PHASES[i]] += len(cart[3])
                    if quote(cart) is not None:
                        remembered[index] = quote(cart)
                        dirty.remove(index)
                expected = quote(control)
                value = remembered[index]
                shown = index not in dirty and value <= budget
                count["opportunities"] += int(expected <= budget)
                count["correct"] += int(shown and expected == value)
                count["wrong_amount"] += int(shown and expected != value)
                count["over_budget"] += int(shown and expected > budget)
    count["requests"] = count["cart_calls"] + count["public"]
    return {"observed": dict(count), "cart_gets_by_step": dict(phases)}


def replay():
    for path, digest in PINS.items():
        need(hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest)
    original = json.loads(RAW.read_bytes())
    selective = json.loads(CHAIN.read_bytes())
    need(
        original[-1]["frames"][-1]["after"]["at"]
        < selective[0]["frames"][0]["public"]["at"]
    )
    return {"pins": PINS, **summary(original), "chain": chain(selective)}


def frozen():
    report = replay()
    need(report == json.loads(OUT.read_bytes()))
    return report


if __name__ == "__main__":
    print(json.dumps(frozen(), indent=2))
