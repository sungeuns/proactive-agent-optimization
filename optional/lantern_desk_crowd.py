"""Replay anonymous previews from 100 independent guest carts and one stock set."""

import argparse
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from tools import lantern_desk as desk
from tools.lantern_duet_cart import inspect_cart

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/measured/lantern-desk-crowd.json"
PLAN = ROOT / "research/lantern-desk-crowd-plan.ko.md"
PIN = "f7b4e9d3da6c12d244f4a01659d91e803546b989f82eff8df2c06ab8b67453e1"
N = 100
END = 120000
PRICE = 297700
BASKET = [["TEA-51", 2, 104200, 208400, 198400], ["TEA-52", 1, 104300, 104300, 99300]]
TOTAL = [312700, 15000, 0, PRICE]
STOCK = [["TEA-51", 104200, 2, True, 0], ["TEA-52", 104300, 1, True, 0]]


def check(condition, message):
    if not condition:
        raise ValueError(message)


def canonical(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sources():
    # Normalize the evidence pin so the runner can be checked without a cycle.
    own = Path(__file__).read_bytes().replace(PIN.encode(), b"<evidence>", 1)
    dependencies = (
        "optional/lantern_desk.php",
        "optional/lantern_desk_shop.py",
        "optional/lantern_pledge.php",
        "optional/lantern_pledge_shop.py",
        "optional/lantern_duet_shop.py",
        "optional/lantern_duet_run.py",
        "optional/lantern_blend.php",
        "optional/lantern_blend_shop.py",
        "optional/lantern_cart_http.py",
        "optional/lantern_wave_run.py",
        "tools/lantern_cart.py",
        "tools/lantern_desk.py",
        "tools/lantern_duet_cart.py",
    )
    return {
        "plan": digest(PLAN.read_bytes()),
        "runner": digest(own),
        "dependencies": digest(b"".join((ROOT / p).read_bytes() for p in dependencies)),
    }


def guest(client, owner, lines, coupon, seen, origin, ordinal):
    from . import lantern_desk_shop as t

    box = t.p.Basket(client, owner, lines, coupon)
    sessions = []
    send = client.send

    def count(*args, **kwargs):
        data, headers, bill = send(*args, **kwargs)
        sessions.append(bill["sessions"])
        return data, headers, bill

    request = f"R{ordinal:05}"
    with patch.object(client, "send", count):
        _, batch, receipt = box.initial(seen, None)
        check(receipt is None and box.headers["Cart-Token"] in seen, "Unexpected guest")
        cart, log = t.read(box, "checkout", request)
    policy = box.policy
    check(policy.end * 1000 == END + origin and policy.ceiling == PRICE, "Wrong terms")
    now = t.millis()
    state, amount = desk.decide(
        policy,
        lines,
        cart,
        preview=log["preview"],
        proof=log["proof"],
        request=request,
        earlier=None,
        start=log["start"],
        finish=log["finish"],
        now=now,
        permitted=True,
        same_guest=True,
    )
    audit = log["audit"]
    proof = log["proof"]
    check(
        proof
        == {"mode": "guest-total-v1", "request": request, "stamp": audit["stamp"]},
        "Unbound calculation",
    )
    parsed = inspect_cart(policy, lines, cart, applied=True)
    check(parsed == batch["after"], "Cart changed between reads")
    return {
        "number": len(seen),
        "times": [
            v - origin
            for v in (
                batch["start"],
                batch["finish"],
                log["start"],
                audit["stamp"],
                log["finish"],
                now,
            )
        ],
        "sessions": sessions,
        "status": batch["http"] + [log["bill"]["http"]],
        "lines": [row[1:] for row in parsed["lines"]],
        "totals": parsed["totals"],
        "limits": [
            [item["quantity_limits"][k] for k in ("minimum", "maximum", "multiple_of")]
            + [item.get("low_stock_remaining")]
            for item in sorted(cart["items"], key=lambda v: v["id"])
        ],
        "preview": log["preview"],
        "calculations": audit["calculations"],
        "counts": audit["counts"],
        "decision": [state, amount],
    }


def measure():
    from . import lantern_desk_shop as t
    from . import lantern_wave_run as r

    hashes = sources()
    s, shop = r.s, r.shop
    with (
        patch.object(shop, "router", t.router),
        shop.shop() as (ask, versions, client, setup),
    ):
        ids = setup["ids"]
        pages = r.x.pages(ask, client)
        s.control(ask, client, "vary")
        r.scale.catalog(client, ids)
        first = t.control(ask, client, "base")
        before = s.control(
            ask, client, "create", limit=2, members=s.CATALOG, seconds=120
        )
        code = before["code"]
        t.p.permit(ask, client, code, True)
        start = r.millis()
        coupon = s.control(ask, client, "edit", limit=0, members=s.CATALOG, code=code)
        check(
            coupon["end"] == before["end"]
            and coupon["code"] == code
            and coupon["limit"] == 0
            and coupon["discount"] == 5000,
            "Changed coupon",
        )
        origin = coupon["end"] * 1000 - END
        seen = set()
        initial = client.count
        rows = []
        for i in range(N):
            owner = r.buyer(ids, pages[2], start, i, 100)
            rows.append(
                guest(client, owner, s.lines(ids, 51, 52), coupon, seen, origin, i + 1)
            )
        final = t.control(ask, client, "read")
        t.p.permit(ask, client, code, False)
        s.control(ask, client, "drop")
        check(hashes == sources(), "Changed protocol")
        return {
            "sources": hashes,
            "versions": versions,
            "times": [
                v - origin
                for v in (
                    first["finish"],
                    before["start"],
                    before["finish"],
                    coupon["start"],
                    coupon["finish"],
                    final["start"],
                    final["finish"],
                )
            ],
            "stock": [[row[1:] for row in audit["stock"]] for audit in (first, final)],
            "counts": [first["counts"], final["counts"]],
            "orders": ask("orders")["count"],
            "requests": client.count - initial,
            "guests": len(seen),
            "rows": rows,
        }


def exact(value, expected):
    check(canonical(value) == canonical(expected), "Changed observation")


def fields(obj, keys):
    check(type(obj) is dict and set(obj) == set(keys.split()), "Unexpected record")


def clock(values, length):
    check(
        type(values) is list
        and len(values) == length
        and all(type(t) is int for t in values)
        and values == sorted(values),
        "Bad clock",
    )


def peak(intervals):
    """Highest number of inclusive integer-millisecond intervals sharing one tick."""
    changes = {}
    for lo, hi in intervals:
        check(lo <= hi, "Empty interval")
        changes[lo] = changes.get(lo, 0) + 1
        changes[hi + 1] = changes.get(hi + 1, 0) - 1
    active = maximum = 0
    for t in sorted(changes):
        active += changes[t]
        maximum = max(maximum, active)
    return maximum


def verify(doc):
    fields(doc, "sources versions times stock counts orders requests guests rows")
    exact(doc["sources"], sources())
    exact(
        doc["versions"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    exact(doc["stock"], [STOCK, STOCK])
    # This isolated fixture has only the legacy order store. A missing
    # HPOS table is represented as null, distinct from an empty table.
    counts = {
        "orders": 0,
        "drafts": 0,
        "hpos_active": False,
        "hpos": None,
        "legacy": 0,
        "reserved": 0,
    }
    exact(doc["counts"], [counts, counts])
    exact([doc["orders"], doc["requests"], doc["guests"]], [0, N * 3, N])
    clock(doc["times"], 7)
    _, created, issued, _, last, final, finish = doc["times"]
    check(created < 1000 and issued >= 0 and finish < END, "Coupon bounds")
    rows = doc["rows"]
    check(type(rows) is list and len(rows) == N, "Incomplete run")
    intervals = []
    for i, row in enumerate(rows, 1):
        fields(
            row,
            "number times sessions status lines totals limits preview calculations counts decision",
        )
        exact(row["number"], i)
        clock(row["times"], 6)
        opened, applied, start, _, received, now = row["times"]
        check(
            last <= opened < applied and start < received and now <= final,
            "Out of order",
        )
        last = now
        check(
            row["sessions"] in ([1, 0, 0], [0, 1, 0])
            and all(type(n) is int for n in row["sessions"]),
            "Shared cart",
        )
        exact(row["status"], [200, 201, 201, 200, 200])
        exact(row["lines"], BASKET)
        exact(row["totals"], TOTAL)
        check(type(row["limits"]) is list and len(row["limits"]) == 2, "Missing limits")
        for entry, n in zip(row["limits"], (2, 1), strict=True):
            check(type(entry) is list and len(entry) == 4, "Bad limits")
            lo, hi, step, left = entry
            check(
                all(type(v) is int for v in (lo, hi, step))
                and 0 < lo <= n <= hi
                and step > 0
                and n % step == 0
                and (left is None or type(left) is int and left >= n),
                "Unavailable quantity",
            )
        exact(row["preview"], [0, "checkout-draft", "", "0", None])
        check(
            type(row["calculations"]) is int and row["calculations"] > 0,
            "No recalculation",
        )
        exact(row["counts"], counts)
        until = min(start + 2000, END - 600)
        if now <= until:
            intervals.append((now, until))
            exact(row["decision"], ["within", PRICE])
        else:
            exact(row["decision"], ["recheck", None])
    return {
        "guests": N,
        "within": len(intervals),
        "peak": peak(intervals),
        "elapsed_ms": last - rows[0]["times"][0],
        "remaining_ms": END - last,
        "orders": counts["orders"],
        "drafts": counts["drafts"],
        "reserved": counts["reserved"],
    }


def load():
    data = REPORT.read_bytes()
    check(digest(data) == PIN, "Unrecognized evidence")
    doc = json.loads(data)
    check(canonical(doc) == data, "Non-canonical evidence")
    return doc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--live", action="store_true", help="run a new disposable local shop"
    )
    args = parser.parse_args()
    doc = measure() if args.live else load()
    result = verify(doc)
    if args.live and not REPORT.exists():
        with REPORT.open("xb") as f:
            f.write(canonical(doc))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
