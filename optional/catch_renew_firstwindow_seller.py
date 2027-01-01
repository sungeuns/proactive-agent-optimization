"""Verify the WooCommerce seller's extrema against the complete unpruned log."""

import json
from hashlib import sha256
from pathlib import Path

from .catch_renew_firstwindow_seller_cases import FEES, FIRST_FEE, cases

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/catch-renew-firstwindow-seller.json"
RAW = OUT.parent / "measured" / OUT.name
SHA = "7ae42409f200a30772bdd8698590174a9239022a3ceaabfa877286e24d81ae01"
FILES = (
    "research/catch-renew-firstwindow-seller-plan.ko.md",
    "research/catch-renew-firstwindow-seller-edge-plan.ko.md",
    "woocommerce/offerwatch-firstwindow/offerwatch-firstwindow.php",
    "optional/woo/bootstrap.php",
    "optional/woo/runtime.py",
    "optional/catch_renew_firstinbox_store.php",
    *(
        f"optional/catch_renew_firstwindow_seller_{n}"
        for n in ("live.py", "trial.py", "lab.php", "run.sh", "cases.py")
    ),
)


def sources():
    return {k: sha256((ROOT / k).read_bytes()).hexdigest() for k in FILES}


def need(test):
    if not test:
        raise ValueError("Inconsistent FirstWindow seller observation")


def raw():
    content = RAW.read_bytes()
    need(sha256(content).hexdigest() == SHA)
    return json.loads(content)


def encoded(obj):
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def total(row):
    return row[2] + row[3]


def expected(rows, after):
    """Direct full scan, independent of the SQL table and of agent-side code."""
    if after is None:
        return []
    need(type(after) is int and 0 <= after <= len(rows))
    peak = []
    if 0 < after < len(rows):
        amount, seq = max((total(r), r[0]) for r in rows[after:])
        peak = [seq, amount]
    return {
        "sku": "INBOX-0",
        "currency": "KRW",
        "now": rows[-1],
        "after": after,
        "peak": peak,
    }


def add(rows, row, fee):
    need(len(row) == 5 and all(type(x) is int for x in row))
    seq, at, price, cost, end = row
    need(seq == len(rows) + 1 and (not rows or at >= rows[-1][1]))
    need(0 < at < end <= at + 900 and price == 95000 and cost == fee)
    rows.append(row)


def cart(r, fee, *, slot=0, fresh=False, price=95000, rows=(), after=None, late=False):
    idx, at, stop, codes, size, lines, ext = r
    need(idx == slot and size > 0 and 0 < at <= stop)
    discount = 3000 if slot == 10 else 0
    need(codes == ([200, 200, 201] + ([200] if discount else []) if fresh else [200]))
    need(lines == [[price, discount, fee, price + fee - discount, []]])
    need(encoded(ext) == encoded(expected(rows, after)))
    if rows:
        need(rows[-1][1] <= at and rows[-1][2:4] == [price, fee])
        need(at >= rows[-1][4] if late else stop < rows[-1][4])


def headers(samples, rows):
    need(len(samples) == len(cases()))
    for actual, (_, _, after) in zip(samples, cases(), strict=True):
        want = [
            200,
            total(rows[-1]),
            expected(rows, after),
            "private, no-store",
            "OfferWatch-After, Cart-Token, Cookie",
            0,
        ]
        need(encoded(actual) == encoded(want))
    return {
        "cartGET": len(samples),
        "suppressed": sum(a is None for _, _, a in cases()),
        "noHeader": sum(a == 0 for _, _, a in cases()),
    }


def panel(rows, p, fees):
    need(len(fees) == len(p["rows"]))
    for row, fee in zip(p["rows"], fees, strict=True):
        add(rows, row, fee)
    answers = [expected(rows, i)["peak"] for i in range(len(rows) + 1)]
    need(encoded(p["peaks"]) == encoded(answers))
    # Cursor zero deliberately sends no history. Include the first point too
    # if it beats the entire subsequent history, as the database can retain it.
    retained = sorted({tuple(a) for a in answers if a})
    if total(rows[0]) > max(total(r) for r in rows[1:]):
        retained.insert(0, (1, total(rows[0])))
    need(encoded(p["stored"]) == encoded(retained))
    need(p["queries"] == len(answers))
    need(all(type(p[k]) is int and p[k] > 0 for k in ("query_us", "write_us")))
    cart(p["return"], fees[-1], rows=rows, after=1)
    reply = p["return"][-1]
    unpruned = {"sku": "INBOX-0", "currency": "KRW", "rows": rows[1:]}
    return {
        "confirmed": len(rows),
        "stored": len(retained),
        "checkedCursors": len(answers),
        "sqlQueries": p["queries"],
        "meanLookupUs": round(p["query_us"] / len(answers), 1),
        "meanShippingEditAndPublishUs": round(p["write_us"] / len(fees), 1),
        "cartBodyBytes": p["return"][4],
        "extensionBytes": len(encoded(reply)),
        "replayedAllAfterOneBytes": len(encoded(unpruned)),
    }


def verify(s):
    v = s["version"]
    need(
        (v["wordpress"], v["woocommerce"], v["timezone"])
        == ("7.2", "11.4.1", "Asia/Seoul")
    )
    need(s["end"] == [0] and len(set(s["seed"]["ids"])) == 2)
    need(s["change"] == s["profile"] == [95000] and s["edit"] == [97000])
    for key in ("invalid_expiry", "invalid_profile", "other_sku"):
        need(s[key][1] == [[]])
    cart(s["unpublished"], FIRST_FEE, fresh=True)
    rows = []
    until, batch = s["one"]
    need(len(batch) == 1 and batch[0][-1] == until)
    add(rows, batch[0], FIRST_FEE)
    cart(s["prime"], FIRST_FEE, rows=rows, after=0, fresh=True)
    cart(s["different"], FIRST_FEE, slot=1, fresh=True)
    cart(s["coupon"], FIRST_FEE, slot=10, fresh=True)
    need(set(s["panels"]) == set(FEES))
    panels = {}
    for k, fees in FEES.items():
        panels[k] = panel(rows, s["panels"][k], fees)
        if k == "descending":
            head = headers(s["headers"], rows)
            cart(s["other_return"], fees[-1], slot=1)
            cart(s["coupon_return"], fees[-1], slot=10)
    cart(s["edited_cart"], rows[-1][3], fresh=True, price=97000)
    cart(s["profile_cart"], rows[-1][3], fresh=True)
    return {
        "panels": panels,
        "checkedCursors": sum(p["checkedCursors"] for p in panels.values()),
        "headers": head,
        "unsupportedOrUnpublishedCarts": 7,
        "rejectedConfirmations": 3,
        "orders": s["end"][0],
    }


def edge(s):
    v = s["version"]
    need((v["wordpress"], v["woocommerce"], v["timezone"]) == ("7.2", "11.4.1", "UTC"))
    need(s["change"] == [95000] and len(s["seed"]["ids"]) == 1 and s["end"] == [0])
    rows = []
    end, batch = s["one"]
    need(len(batch) == 1 and batch[0][-1] == end)
    add(rows, batch[0], 5000)
    cart(s["prime"], 5000, rows=rows, after=0, fresh=True)
    outcomes = []
    version = None
    for label, fee in (("up", 5001), ("down", 5000)):
        p = s[label]
        before, after, row = p["edit"]
        prior_fee = rows[-1][3]
        add(rows, row, fee)
        a, b, issued = p["refresh"]
        need(
            (version is None or version == before)
            and before == after == a != b
            and issued == []
        )
        version = b
        cart(p["old"], prior_fee)
        cart(p["new"], fee, rows=rows, after=0, fresh=True)
        cart(p["renewed"], fee, rows=rows, after=row[0] - 1)
        cart(p["independent"], fee, rows=rows, after=0, fresh=True)
        need(row[1] <= p["old"][1] <= p["old"][2] <= p["new"][1])
        need(p["new"][2] <= p["renewed"][1] <= p["renewed"][2] <= p["independent"][1])
        outcomes.append(
            {
                "seq": row[0],
                "staleCartWithoutExtension": p["old"][5][0][3],
                "freshGuest": p["new"][5][0][3],
                "afterCacheRefresh": p["renewed"][5][0][3],
            }
        )
    end, batch = s["short"]
    need(len(batch) == 1 and batch[0][-1] == end)
    add(rows, batch[0], 5000)
    cart(s["late"], 5000, rows=rows, after=2, late=True)
    return {
        "shipping": outcomes,
        "expiredExtensionStillPresent": bool(s["late"][-1]),
        "secondsPastDeadline": s["late"][1] - end,
        "orders": s["end"][0],
    }


def summarize(data):
    need(data["sources"] == sources())
    return {"sha256": SHA, **verify(data["lab"]), "edge": edge(data["edge"])}


def check():
    result = summarize(raw())
    need(encoded(result) == encoded(json.loads(OUT.read_bytes())))
    return result


if __name__ == "__main__":
    print(json.dumps(check(), indent=2))
