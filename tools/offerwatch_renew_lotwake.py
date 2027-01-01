"""Local two-SKU research feed with bounded public change history. No push or orders."""

from contextlib import closing
from copy import deepcopy

from . import offerwatch_renew_lotkeep as keep

FORMAT = "OfferWatch-LotWake-1"
WINDOW = 16
check, fields, number = keep.check, keep.fields, keep.number
lot = keep.sync.lot


def blocked(cart, pair, skus, subtotal):
    """Opt in only to a complete, independently identified quantity rejection."""
    if cart is None:
        return False
    fields(
        cart, {"qty", "actual", "errors", "steps", "valid", "cart", "total", "shipping"}
    )
    for key in ("qty", "actual"):
        nums = cart[key]
        check(type(nums) is list and len(nums) == 2)
        for n in nums:
            number(n, 0, 2)
    check(cart["qty"] == list(map(int, pair)) and type(cart["valid"]) is bool)
    steps = cart["steps"]
    check(type(steps) is list and len(steps) in (1, 2))
    for step in steps:
        fields(step, {"error", "sku", "status"})
        check(step["sku"] in skus)
        number(step["status"], 100, 599)
    number(cart["shipping"], 0, lot.base.MAX)
    number(cart["total"], 0, lot.base.MAX * 5)
    return (
        cart["total"] == subtotal + cart["shipping"]
        and cart["valid"] is False
        and cart["cart"] is None
        and cart["actual"] == cart["qty"]
        and len(steps) == 2
        and {s["sku"] for s in steps} == set(skus)
        and all(s["status"] == 201 for s in steps)
        and steps[0]["error"] in (None, steps[-1]["error"])
        and steps[-1]["error"] in ("lotbell_foreign", "lotbell_quantity")
        and cart["errors"] == [steps[-1]["error"]]
    )


def values(menu):
    q, s = menu["units"]
    if menu["allowed"] is None:
        return [None] * 4
    return [
        q * int(p[0]) + s * int(p[1]) if p in menu["allowed"] else 0 for p in keep.PAIRS
    ]


def validate(packet, scope):
    fields(packet, {"format", "head", "recent"})
    check(packet["format"] == FORMAT)
    head = packet["head"]
    keep.validate(head, scope)
    frame = head["current"]
    trail = packet["recent"]
    check(type(trail) is list and 1 <= len(trail) <= WINDOW)
    previous = -1
    prior = 0
    last = None
    for item in trail:
        check(type(item) is list and len(item) == 3)
        seen, seq, prices = item
        number(seen, previous + 1, frame["observed"])
        number(seq, max(1, prior), prior + 1 if prior else frame["seq"])
        check(type(prices) is list and len(prices) == 4)
        for price in prices:
            if price is not None:
                number(price, 0, lot.base.MAX * 4)
        if any(x is None for x in prices):
            check(all(x in (None, 0) for x in prices))
        if prior == seq:
            # Only receipt of new evidence for an unknown menu can change a
            # public projection while the sequence number is unchanged.
            check(prices != last and all(x in (None, 0) for x in last + prices))
        if any(x is not None and x > 0 for x in prices):
            for i, x in enumerate(prices):
                if x == 0:
                    check(head["lastShort"][i] >= seq)
                else:
                    check(head["lastShort"][i] != seq)
        last = prices
        previous, prior = seen, seq
    check(prior == frame["seq"])
    if len(trail) < WINDOW:
        check(trail[0][1] == 1)
    current = frame["menu"]
    if current["allowed"] is not None:
        check(trail[-1][2] == values(current))
    else:
        check(all(x in (None, 0) for x in trail[-1][2]))


def consistent(old, new):
    if old is None:
        return True
    past = old["head"]["current"]["observed"]
    if new["head"]["current"]["observed"] < past or not keep.follows(
        old["head"], new["head"]
    ):
        return False
    pending = [point for point in new["recent"] if point[0] > past]
    previous = old["head"]["current"]
    if (
        pending
        and previous["menu"]["allowed"] is not None
        and pending[0][1] <= previous["seq"]
    ):
        return False
    return new["recent"] == (old["recent"] + pending)[-WINDOW:]


def current(state):
    if state["head"] is None:
        return None
    packet = {"format": FORMAT, "head": state["head"], "recent": state["recent"]}
    validate(packet, state["scope"])
    return packet


def _publish(state, row):
    fields(row, {"observed", "local", "probes"})
    old = current(state)
    at = row["observed"]
    head = keep.publish(state, {"observed": at, "local": row["local"]})
    frame = head["current"]
    menu = frame["menu"]
    prices = values(menu)
    probes = row["probes"]
    if probes is not None:
        check(menu["allowed"] is None)
        fields(probes, {"scope", "observed", "carts"})
        check(probes["scope"] == state["scope"])
        number(probes["observed"], at, at)
        fields(probes["carts"], set(keep.PAIRS))
        q, s = (v["unit"] for v in row["local"]["stock"]["items"])
        check(q is not None and s is not None)
        for i, code in enumerate(keep.PAIRS):
            carts = probes["carts"][code]
            check(type(carts) is list and len(carts) == 2)
            subtotal = int(code[0]) * q + int(code[1]) * s
            if (
                all(blocked(c, code, menu["skus"], subtotal) for c in carts)
                and carts[0]["steps"][0]["sku"] != carts[1]["steps"][0]["sku"]
                and carts[0]["errors"] == carts[1]["errors"]
            ):
                prices[i] = 0
    suffix = [frame["seq"], prices]
    trail = state.get("recent", [])
    if not trail or trail[-1][1:] != suffix:
        trail = (trail + [[at, *suffix]])[-WINDOW:]
    packet = {"format": FORMAT, "head": head, "recent": trail}
    validate(packet, state["scope"])
    check(consistent(old, packet))
    state["recent"] = trail
    return packet


def _accept(state, row):
    fields(row, {"now", "packet", "cancel"})
    packet = row["packet"]
    if packet is None:
        return keep.accept(state, row)
    old = current(state)
    validate(packet, state["scope"])
    result = keep.accept(state, {**row, "packet": packet["head"]})
    if result["result"] != "current":
        return result
    check(consistent(old, packet))
    frame = packet["head"]["current"]
    state["recent"] = deepcopy(packet["recent"])
    previous = old["head"]["current"]["observed"] if old else None
    for name, user in keep.active(state).items():
        a, b, fee, cap = user["params"]
        idx = keep.PAIRS.index(f"{a}{b}")

        def failed(price, fee=fee, cap=cap):
            return price is not None and (price == 0 or price + fee > cap)

        if previous is None:
            # An initial rejection is a baseline, never a reason to alert immediately.
            if packet["recent"][-1][2][idx] == 0:
                user["known"] = "short"
            continue
        if not any(
            when > previous and failed(costs[idx])
            for when, _, costs in packet["recent"]
        ):
            continue
        decision = keep.choose(frame, user["params"])
        if decision["verdict"] == "review":
            user["known"] = "short"
        elif decision["verdict"] == "possible" and name not in result["changed"]:
            user["entry"] = frame["seq"]
            result["changed"].append(name)
            result["inbox"][name] = {
                "entry": frame["seq"],
                "total": decision["total"],
                "until": frame["observed"] + keep.sync.MAX_AGE,
            }
    return result


def transition(state, row, role, fn):
    check(state["role"] == role)
    working = deepcopy(state)
    result = fn(working, deepcopy(row))
    state.update(working)
    return deepcopy(result)


def publish(state, row):
    return transition(state, row, "seller", _publish)


def accept(state, row):
    return transition(state, row, "reader", _accept)


def due(now, ends):
    """Planned deadline and caller clock in the same integer milliseconds."""
    number(now, 0, keep.sync.LIMIT)
    number(ends, 0, keep.sync.LIMIT)
    closes = max(0, ends - 40)
    return {"show": now + 540 <= closes, "close": closes}


def apply(db, role, row):
    check(role in ("seller", "reader"))
    with closing(keep.connect(db)) as c:
        c.execute("BEGIN IMMEDIATE")
        state = keep.read(c, role)
        result = (publish if role == "seller" else accept)(state, row)
        keep.store(c, state)
        c.commit()
        return result


def latest(db):
    with closing(keep.connect(db)) as c:
        packet = current(keep.read(c, "seller"))
        check(packet is not None)
        return packet
