"""Check the guest estimate against the later WooCommerce cart, without a server."""

from . import lantern_desk_run as exp
from . import lantern_pledge as p
from .lantern_wave import base, exact, fields, number, ordered, require, scale, v

NAME = "results/measured/lantern-desk.json"
PIN = "782e3b56424be8ec3295d8bbd039016f3e2b5cb7f256ccf6990e54d66c4b6778"
MODES = ("only", "pair", "fresh")
CASES = (
    "stable",
    "cap",
    "rise",
    "fall",
    "one",
    "none",
    "race",
    "expired",
    "protected",
    "withdrawn",
)
COUNTS = {
    "orders": 0,
    "drafts": 0,
    "hpos_active": False,
    "hpos": None,
    "legacy": 0,
    "reserved": 0,
}


def load():
    return p.w.evidence(NAME, PIN)


def quantity(kind):
    return {"none": 0, "one": 1}.get(kind, 2)


def unit(kind):
    return {"rise": 104201, "fall": 104199}.get(kind, 104200)


def inventory(log, items, last, change, kind):
    fields(log, "start finish change stock counts")
    exact(log["change"], change)
    exact(log["counts"], COUNTS)
    n = quantity(kind)
    exact(
        log["stock"],
        [
            [items[0][0], "TEA-51", unit(kind), n, n > 0, 0],
            [items[1][0], "TEA-52", 104300, 1, True, 0],
        ],
    )
    return ordered(log, last)


def snapshot(
    rec, items, last, code, kind, route, ref=None, *, before=False, cached=False
):
    fields(
        rec,
        "start finish route bill audit proof preview totals lines codes errors shipping checked",
    )
    finish = ordered(rec, last)
    exact(rec["route"], route)
    checkout = route == "checkout"
    exact(rec["preview"], [0, "checkout-draft", "", "0", None] if checkout else None)
    bill, audit = rec["bill"], rec["audit"]
    fields(bill, "http wire us cpu calls sessions keys replayed")
    require(
        all(number(bill[k]) > 0 for k in ("wire", "us", "cpu", "calls")), "Measurement"
    )
    for key, n in (("http", 200), ("sessions", 0), ("keys", 0), ("replayed", False)):
        exact(bill[key], n)
    fields(audit, "counts route stamp calculations")
    exact(audit["route"], "/wc/store/v1/" + route)
    exact(audit["counts"], COUNTS)
    stamp = number(audit["stamp"])
    require(rec["start"] <= stamp <= finish, "Server response time")
    exact(
        rec["proof"],
        {"mode": "guest-total-v1", "request": ref, "stamp": stamp} if ref else None,
    )
    shrink = kind == "one"
    # A first visit can also recalculate when the server reduces the quantity.
    count = int(not checkout or bool(ref)) + int(checkout and shrink and not cached)
    exact(audit["calculations"], count)
    delivery = bool(count)
    exact(rec["shipping"], [True, 1, "0"] if delivery else [False, 0, None])
    stale = checkout and not delivery and not cached
    cap = kind in ("cap", "expired", "race") and not (
        stale or before or (kind == "race" and cached)
    )
    price = unit(kind)
    n = 1 if shrink else 2
    off = 10000 if shrink or cap else 15000
    subtotal = (104200 if stale else price) * n
    total = subtotal + 104300 - off
    exact(
        rec["lines"],
        [
            [
                items[0][0],
                "TEA-51",
                n,
                quantity(kind) or 9999,
                price,
                subtotal,
                subtotal - off + 5000,
            ],
            [items[1][0], "TEA-52", 1, 1, 104300, 104300, 99300],
        ],
    )
    exact(rec["totals"], [subtotal + 104300, off, 0 if delivery else None, total])
    exact(
        rec["errors"],
        ["woocommerce_rest_product_out_of_stock"] if kind == "none" else [],
    )
    exact(rec["codes"], [code.lower()])
    exact(rec["checked"], total if delivery and kind not in ("one", "none") else None)
    return finish


def trial(row, index, pages, items, last, seen):
    fields(
        row,
        "kind stock before permit start earlier baseline after arms lanes closed restore changed opened control check reset revoke drop",
    )
    kind = CASES[index]
    exact(row["kind"], kind)
    shift = index % 3
    order = MODES[shift:] + MODES[:shift]
    last = inventory(row["stock"], items, last, "base", "base")
    before, after = row["before"], row["after"]
    code = before["code"]
    last = base.coupon(before, items, (p.w.CATALOG, 2), last, seen=seen)
    last = p.approval(row["permit"], code, True, last)
    require(last <= number(row["start"]), "Not registered")
    last, old = scale.invoice(row["earlier"], before, p.w.PAIR, row["start"])
    require(old == 302700, "Prior total")
    held = kind in ("expired", "protected")
    for key in ("baseline", "arms", "opened", "lanes"):
        fields(row[key], " ".join(MODES))
    for key, source in (("baseline", before), ("arms", after)):
        if key == "arms":
            last = base.coupon(after, items, (p.w.CATALOG, 0), last, original=before)
        for mode in order:
            last = p.phase(
                row[key][mode],
                "json_hold" if held else "json",
                pages,
                source,
                last,
                key == "baseline",
                MODES.index(mode),
                separate=True,
            )
    closed = number(row["closed"])
    end = before["end"] * 1000
    cutoff = end
    for mode in MODES:
        state = row["arms"][mode]
        lane = row["lanes"][mode]
        if held:
            cutoff = min(cutoff, state["receipt"]["until"])
        panel = v.display(lane, last, cutoff, closed, state["candidate"], True)
        require(
            panel["success"] and panel["ms"] >= 500 and closed < cutoff,
            "Alert missing",
        )
        ambiguous = [ms for ms, tag in lane["samples"] if tag == "other"]
        # Keep the solitary unclassified startup sample in the strict count.
        exact(panel["different"], (kind, mode) == ("rise", "pair"))
        if ambiguous:
            require(
                len(ambiguous) == 1 and ambiguous[0] < lane["first"], "Pixel anomaly"
            )
        last = lane["send"]
    last = closed
    if kind == "race":
        last = snapshot(
            row["opened"]["pair"]["records"][0],
            items,
            last,
            code,
            kind,
            "cart",
            before=True,
        )
    if kind in ("cap", "race", "expired", "protected"):
        last = base.coupon(
            row["restore"], items, (p.w.CATALOG, 2), last, original=before
        )
    else:
        exact(row["restore"], None)
    last = inventory(
        row["changed"],
        items,
        last,
        kind if kind in ("rise", "fall", "one", "none") else "read",
        kind,
    )
    if kind == "expired":
        require(
            row["changed"]["start"]
            >= max(log["receipt"]["until"] for log in row["arms"].values()),
            "Unexpired",
        )
    allowed = kind != "withdrawn"
    result = {}
    extra = 0
    for mode in order:
        entry = row["opened"][mode]
        fields(entry, "records now result")
        seq = entry["records"]
        expected = (
            2 if mode == "pair" else 10 if mode == "only" and kind == "cap" else 1
        )
        require(
            type(seq) is list and len(seq) == (expected if allowed else 0), "Read count"
        )
        extra += len(seq)
        for i, rec in enumerate(seq):
            prior = mode == "pair" and i == 0
            if prior and kind == "race":
                continue
            last = snapshot(
                rec,
                items,
                last,
                code,
                kind,
                "cart" if prior else "checkout",
                f"R{index + 1:05}" if mode == "fresh" else None,
                cached=mode == "pair" and not prior,
            )
        now = number(entry["now"])
        require(
            last <= now
            and now + 600 <= end
            and (not seq or now <= seq[0]["start"] + 2000),
            "Return time",
        )
        last = now
        amount = seq[-1]["checked"] if mode == "fresh" and allowed else None
        status = (
            "withdrawn"
            if not allowed
            else "recheck"
            if amount is None
            else "within"
            if amount <= 297700
            else "over"
        )
        exact(entry["result"], [status, amount])
        result[mode] = {
            "total": seq[-1]["totals"][-1] if seq else None,
            "amount": amount,
            "reads": len(seq),
            "wire": sum(r["bill"]["wire"] for r in seq),
            "us": sum(r["bill"]["us"] for r in seq),
        }
    require(
        type(row["control"]) is list and len(row["control"]) == (3 if allowed else 0),
        "Control count",
    )
    for mode, rec in zip(order if allowed else (), row["control"], strict=True):
        last = snapshot(rec, items, last, code, kind, "cart", cached=kind == "one")
        extra += 1
        result[mode]["control"] = rec["checked"]
        if mode == "fresh":
            exact(result[mode]["amount"], rec["checked"])
    if kind == "protected":
        require(last < cutoff, "Reservation window")
    last = inventory(row["check"], items, last, "read", kind)
    last = inventory(row["reset"], items, last, "base", "base")
    last = p.approval(row["revoke"], code, False, last)
    last = scale.control(row["drop"], "drop", last)
    require(last < end, "Late trial")
    return last, result, extra


def check(doc):
    try:
        pages, items, last = p.w.setup(doc, "desk", exp.sources())
        require(exp.CASES == CASES and exp.MODES == MODES, "Case list")
        seen, rows = set(), {}
        count = 3
        for i, (kind, row) in enumerate(zip(CASES, doc["rows"], strict=True)):
            last, rows[kind], extra = trial(row, i, pages, items, last, seen)
            count += 17 + extra
        exact(doc["requests"], count)
        exact(doc["guests"], len(rows) * 4)
        return rows
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        OverflowError,
    ) as exc:
        raise RuntimeError("Malformed checkout evidence") from exc


if __name__ == "__main__":
    data = load()
    table = check(data)
    for key, values in table.items():
        print(key, *(values[k]["total"] for k in MODES), values["fresh"]["amount"])
    print({k: data[k] for k in ("guests", "requests", "orders")})
