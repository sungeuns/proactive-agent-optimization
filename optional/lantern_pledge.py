"""Replay the format × private coupon experiment including actual cart reopens."""

from . import lantern_pledge_run as exp
from . import lantern_wave as w
from .lantern_wave import base, exact, fields, number, ordered, require, scale, v

NAME = "results/measured/lantern-pledge.json"
PIN = "7048323ed3f9a9a58db4efc6c200454df2f9268111f37f08aa127e1b6deb05db"
MODES = ("html", "json", "html_hold", "json_hold")
CASES = ("stable", "cut1", "cut2", "expired", "denied", "changed", "withdrawn")


def load():
    return w.evidence(NAME, PIN)


def approval(entry, code, expected, last):
    fields(entry, "start finish code allow")
    require(entry["code"] == code and entry["allow"] is expected, "Approval")
    return ordered(entry, last)


def phase(log, mode, pages, offer, last, register, idx, *, separate=False):
    fields(
        log,
        "start finish status candidate reads checks"
        + (
            ""
            if register
            else " cart receipt repeat"
            + ("" if separate else " decision now elapsed approved same")
        ),
    )
    finish = ordered(log, last)
    times = [number(t) for t in log["checks"]]
    require(
        times == sorted(times)
        and len(times) == (4 if register else 10)
        and log["start"] <= times[0] <= times[-1] <= finish
        and finish - log["start"] <= 5000,
        "Permission timeline",
    )
    require(len(log["reads"]) == (1 if register else 2), "Wrong read count")
    fmt = mode.split("_")[0]
    page = pages[1 if fmt == "html" else 2]
    last = base.read(log["reads"][0], page, fmt, offer, times[0])
    require(last <= times[1], "First page order")
    exact(log["status"], "enrolled" if register else "ready")
    exact(log["candidate"], None if register else w.outcome(offer))
    if register:
        return finish
    exact(log["repeat"], "spent")
    bill = log["cart"]
    last, net = scale.invoice(bill, offer, w.PAIR, times[4])
    require(net == 297700 and last <= times[5], "Initial quote")
    last = base.read(log["reads"][1], page, fmt, offer, times[6])
    require(last <= times[7], "Last page order")
    receipt = log["receipt"]
    if mode.endswith("_hold") and CASES[idx] != "denied":
        stamp = number(receipt["issued"])
        require(
            bill["start"] <= stamp <= bill["finish"]
            and stamp + 5000 <= offer["end"] * 1000,
            "Issuance time",
        )
        exact(
            receipt,
            {
                "policy": "cart-cap-v1",
                "request": f"P{idx * 10 + MODES.index(mode):05}",
                "code": offer["code"],
                "issued": stamp,
                "until": stamp + 5000,
                "basket": [["TEA-51", 2], ["TEA-52", 1]],
                "currency": "KRW",
                "country": "KR",
                "price": 297700,
            },
        )
    else:
        exact(receipt, None)
    return finish


def basket(entry, items, last, kind, receipt, key):
    fields(entry, "start finish result wire op" + (" return" if key == "later" else ""))
    finish = ordered(entry, last)
    require(number(entry["wire"]) > 0 and finish > entry["start"], "Unmeasured visit")
    exact(entry["op"], "add" if key == "additions" else "read")
    changed = kind == "changed"
    if receipt:
        if key == "later" or kind == "expired":
            require(entry["start"] >= receipt["until"], "Before expiration")
        else:
            require(finish < receipt["until"], "After expiration")
    limited = (
        changed
        or kind == "expired"
        or (kind in ("cut1", "cut2") and (not receipt or key == "later"))
    )
    compare(entry, items, changed, limited)
    if key == "later":
        exact(entry["return"], "over")
    return finish


def compare(entry, items, changed, limited):
    units = 3 if changed else 2
    a, b = items[0][0], items[1][0]
    gross = 104200 * units + 104300
    discount = 10000 if limited else 15000
    amount = gross - discount
    exact(
        entry["result"],
        {
            "lines": [
                [
                    a,
                    "TEA-51",
                    units,
                    104200,
                    units * 104200,
                    units * 104200 - discount + 5000,
                ],
                [b, "TEA-52", 1, 104300, 104300, 99300],
            ],
            "totals": [gross, discount, 0, amount],
        },
    )


def trial(row, index, pages, items, last, seen):
    fields(
        row,
        "kind before permit start earlier baseline after arms restore event actual additions pre lanes closed post later revoke drop",
    )
    kind = CASES[index]
    exact(row["kind"], kind)
    order = MODES[index % 4 :] + MODES[: index % 4]
    before, after = row["before"], row["after"]
    code = before["code"]
    last = base.coupon(before, items, (w.CATALOG, 2), last, seen=seen)
    last = approval(row["permit"], code, kind != "denied", last)
    require(number(row["start"]) >= last, "Not registered")
    last, old = scale.invoice(row["earlier"], before, w.PAIR, row["start"])
    require(old == 302700, "Prior price")
    for key in ("baseline", "arms"):
        fields(row[key], " ".join(MODES))
        if key == "arms":
            last = base.coupon(after, items, (w.CATALOG, 0), last, original=before)
        for mode in order:
            last = phase(
                row[key][mode],
                mode,
                pages,
                before if key == "baseline" else after,
                last,
                key == "baseline",
                index,
            )
    restored = kind in ("cut1", "cut2", "changed", "expired")
    if restored:
        last = base.coupon(row["restore"], items, (w.CATALOG, 2), last, original=before)
    else:
        exact(row["restore"], None)
    require(last <= number(row["event"]), "Intervention before verification")
    last, public = scale.invoice(
        row["actual"], row["restore"] or after, w.PAIR, row["event"]
    )
    require(public == (302700 if restored else 297700), "Outside price")
    approved = kind != "withdrawn"
    same = kind != "changed"
    deadline = before["end"] * 1000
    extra = 0

    def checks(key, do, stamp):
        nonlocal extra
        fields(row[key], " ".join(MODES) if do else "")
        if do:
            for k in order:
                stamp = basket(
                    row[key][k], items, stamp, kind, row["arms"][k]["receipt"], key
                )
                extra += 1
        return stamp

    last = checks("additions", not same, last)
    last = checks("pre", approved, last)
    for k in order:
        log = row["arms"][k]
        now = number(log["now"])
        require(
            last <= now <= deadline - 600
            and log["approved"] is approved
            and log["same"] is same,
            "Consent or clock",
        )
        elapsed = number(log["elapsed"])
        require(abs(now - log["cart"]["start"] - elapsed) <= 10, "Clock disagreement")
        if k.endswith("_hold"):
            result = exp.guard.decide(
                log["receipt"],
                request=exp.ref(index, k),
                candidate=log["candidate"],
                cap=297700,
                start=log["cart"]["start"],
                finish=log["cart"]["finish"],
                now=now,
                elapsed=elapsed,
                permitted=approved,
                unchanged=same,
            )
            exact(log["decision"], result)
        decision = "withdrawn" if not approved else "recheck" if not same else "show"
        if k.endswith("_hold") and kind in ("expired", "denied"):
            decision = "expired" if kind == "expired" else "unverified"
        exact(log["decision"], decision)
        last = now
    closed = number(row["closed"])
    require(last < closed < deadline, "Invalid screen interval")
    fields(row["lanes"], " ".join(MODES))
    results = {}
    for k in MODES:
        state = row["arms"][k]
        shown = state["decision"] == "show"
        valid = approved and same and row["pre"][k]["result"]["totals"][3] <= 297700
        cutoff = state["receipt"]["until"] if state["receipt"] else deadline
        lane = row["lanes"][k]
        panel = v.display(
            lane, last, cutoff, closed, state["candidate"] if shown else None, valid
        )
        if shown:
            require(
                closed < cutoff and panel["ms"] >= 500 and not panel["different"],
                "Invalid display",
            )
            last = lane["send"]
        results[k] = {
            "eligible": int(valid),
            "timely": int(panel["success"]),
            "wrong": int(panel["stale"]),
            "miss": int(valid and not panel["success"]),
            "http": 5,
            "wire": state["cart"]["wire"]
            + sum(
                v["wire"]
                for stage in ("baseline", "arms")
                for v in row[stage][k]["reads"]
            ),
        }
    last = checks("post", approved, closed)
    last = checks("later", kind in ("cut1", "cut2"), last)
    last = approval(row["revoke"], code, False, last)
    last = scale.control(row["drop"], "drop", last)
    require(last < deadline, "Late trial")
    return last, results, extra


def check(doc):
    try:
        pages, items, last = w.setup(doc, "pledge", exp.sources())
        require(exp.MODES == MODES and exp.CASES == CASES, "Case list")
        seen, rows = set(), {}
        requests = 3
        for i, (kind, row) in enumerate(zip(CASES, doc["rows"], strict=True)):
            last, rows[kind], extra = trial(row, i, pages, items, last, seen)
            requests += 4 + sum(cost["http"] for cost in rows[kind].values()) + extra
        require(
            number(doc["requests"]) == requests
            and number(doc["guests"]) == len(rows) * 6,
            "Guest totals",
        )
        return rows
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        OverflowError,
    ) as error:
        raise RuntimeError("Malformed pledge evidence") from error


def main():
    doc = load()
    table = check(doc)
    for mode in MODES:
        print(
            mode,
            {
                k: sum(row[mode][k] for row in table.values())
                for k in table["stable"][mode]
            },
        )
    print({k: doc[k] for k in ("requests", "guests", "orders")})


if __name__ == "__main__":
    main()
