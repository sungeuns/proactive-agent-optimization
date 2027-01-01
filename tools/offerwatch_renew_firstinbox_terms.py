"""One KRW item, a single fixed coupon and one delivery zone. Ranks checks only."""

import argparse
import json
import re
import sys

FIELDS = ("freeFrom", "delivery", "coupon", "through")
PLAIN = (
    "<p>쿠폰 적용 후 {freeFrom}원 이상 무료배송, 미만은 {delivery}원입니다. "
    "해당 공개 쿠폰은 {coupon}원 할인되며 UTC 기준 유닉스 시각 {through}초까지 유효합니다.</p>"
)


def valid(d):
    if (
        type(d) is not dict
        or set(d) != set(FIELDS)
        or not all(type(d[k]) is int and 0 <= d[k] < 10**10 for k in FIELDS)
    ):
        raise ValueError("Invalid conditions")
    return d


def render(d, kind):
    valid(d)
    if kind == "html":
        return PLAIN.format(**d)
    if kind == "json":
        return json.dumps(d, separators=(",", ":"))
    raise ValueError("Unknown format")


def unique(items):
    out = dict(items)
    if len(out) != len(items):
        raise ValueError("Duplicate field")
    return out


def read(text, kind):
    if type(text) is not str or len(text) > 4096:
        raise ValueError("Invalid terms")
    if kind == "json":
        return valid(json.loads(text, object_pairs_hook=unique))
    pattern = PLAIN.format(**{k: r"(0|[1-9][0-9]{0,9})" for k in FIELDS})
    m = re.fullmatch(pattern, text.strip())
    if kind != "html" or not m:
        raise ValueError("Unknown template")
    return valid(dict(zip(FIELDS, map(int, m.groups()), strict=True)))


def shortlist(terms, now, watches, *, fallback=False):
    """Return indexes, never notification permission, total, or a purchase action."""
    valid(terms)
    if (
        type(now) is not int
        or now <= 0
        or type(watches) is not list
        or len(watches) > 10000
    ):
        raise ValueError("Invalid clock or watch list")
    first = []
    later = []
    for i, r in enumerate(watches):
        if (
            type(r) is not dict
            or set(r) != {"price", "prior", "limit", "coupon"}
            or type(r["coupon"]) is not bool
            or not all(
                type(r[k]) is int and 0 <= r[k] < 10**10
                for k in ("price", "prior", "limit")
            )
        ):
            raise ValueError("Invalid watch")
        if r["prior"] <= r["limit"]:
            continue
        eligible = r["coupon"] and now <= terms["through"]
        subtotal = max(0, r["price"] - (terms["coupon"] if eligible else 0))
        cost = 0 if subtotal >= terms["freeFrom"] else terms["delivery"]
        if subtotal + cost <= r["limit"]:
            first.append(i)
        elif fallback:
            later.append(i)
    return first + later


def demo():
    t = 1900000000
    d = {"freeFrom": 100000, "delivery": 5000, "coupon": 3000, "through": t}
    watches = [{"price": 100000, "prior": 102000, "limit": 100000, "coupon": True}]
    return {
        kind: [
            shortlist(read(render(d, kind), kind), now, watches) for now in (t, t + 1)
        ]
        for kind in ("html", "json")
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("demo", "html", "json", "rank"))
    p.add_argument("--fallback", action="store_true")
    a = p.parse_args()
    if a.mode == "demo":
        print(json.dumps(demo()))
    else:
        try:
            raw = sys.stdin.buffer.read(1000001)
            if len(raw) > 1000000:
                raise ValueError
            doc = json.loads(raw, object_pairs_hook=unique)
            if a.mode == "rank":
                print(
                    json.dumps(
                        shortlist(
                            doc["terms"],
                            doc["now"],
                            doc["watches"],
                            fallback=a.fallback,
                        )
                    )
                )
            else:
                print(render(doc, a.mode))
        except (KeyError, TypeError, ValueError, RecursionError):
            raise SystemExit("Hold. Invalid conditions or private selection.")
