"""Publish a local delivery calendar or compute private cart check times. No push."""

import argparse
import calendar
import json
import re
import sys
from datetime import datetime, timezone
from html.parser import HTMLParser

if __package__:
    from . import offerwatch_renew_firstinbox_terms as terms
elif __file__.endswith("offerwatch_renew_firstplan.py"):
    import offerwatch_renew_firstinbox_terms as terms
else:
    import Terms as terms

LIMIT = 131072
DATE = "%Y-%m-%dT%H:%M:%SZ"
STORE = r"[A-Za-z0-9_-]{1,48}"
TIME = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"
WON = r"(?:0|[1-9][0-9]{0,2}(?:,[0-9]{3}){0,3})"


def need(test):
    if not test:
        raise ValueError("Missing or inconsistent offer calendar")


def valid(plan):
    need(type(plan) is dict and set(plan) == {"store", "asof", "until", "steps"})
    need(type(plan["store"]) is str and re.fullmatch(STORE, plan["store"]))
    start, end, rows = plan["asof"], plan["until"], plan["steps"]
    need(type(start) is int and type(end) is int and 0 < start < end < 10**10)
    need(type(rows) is list and 1 <= len(rows) <= 32)
    prior = start - 1
    for i, r in enumerate(rows):
        need(type(r) is dict and set(r) == {"from", *terms.FIELDS})
        need(
            type(r["from"]) is int
            and prior < r["from"] < end
            and (i or r["from"] == start)
        )
        terms.valid({k: r[k] for k in terms.FIELDS})
        need(bool(r["coupon"]) == bool(r["through"]))
        prior = r["from"]
    return plan


def stamp(at):
    return datetime.fromtimestamp(at, timezone.utc).strftime(DATE)


def second(text):
    d = datetime.strptime(text, DATE).replace(tzinfo=timezone.utc)
    need(text == d.strftime(DATE))
    return calendar.timegm(d.timetuple())


def render(plan, kind):
    valid(plan)
    if kind == "json":
        return json.dumps(plan, ensure_ascii=False, separators=(",", ":"))
    need(kind == "html")
    lines = [
        '<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        "<title>배송비와 쿠폰 일정</title><main><h1>배송비와 쿠폰 일정</h1>",
        f"<p>매장 {plan['store']} · 기준 {stamp(plan['asof'])} · 종료 {stamp(plan['until'])} 직전까지</p>",
    ]
    for r in plan["steps"]:
        finish = stamp(r["through"]) + "까지" if r["coupon"] else "없음"
        lines.append(
            f"<p>{stamp(r['from'])}부터 · 무료배송 {r['freeFrom']:,}원 이상 · 배송비 {r['delivery']:,}원 · 쿠폰 {r['coupon']:,}원 · {finish}</p>"
        )
    lines.append(
        "<small>세계 표준시 · 단품 한 개 · 쿠폰을 적용한 뒤 무료배송 여부를 정합니다. 장바구니에서 실제 합계를 확인하세요.</small></main></html>"
    )
    return "\n".join(lines)


class Reader(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lines = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        need(
            self.current is None
            and tag not in ("script", "iframe", "object", "template", "noscript")
        )
        if tag == "p":
            self.current = ""

    def handle_data(self, data):
        if self.current is not None:
            self.current += data

    def handle_endtag(self, tag):
        if tag == "p":
            need(self.current is not None)
            self.lines.append(self.current.strip())
            self.current = None
        else:
            need(self.current is None)


def read(text, kind):
    need(type(text) is str and 0 < len(text.encode()) <= LIMIT)
    if kind == "json":
        return valid(json.loads(text, object_pairs_hook=terms.unique))
    need(kind == "html")
    p = Reader()
    p.feed(text)
    p.close()
    need(p.current is None and 2 <= len(p.lines) <= 33)
    head = re.fullmatch(
        f"매장 ({STORE}) · 기준 ({TIME}) · 종료 ({TIME}) 직전까지", p.lines[0]
    )
    need(head)
    rows = []
    for line in p.lines[1:]:
        m = re.fullmatch(
            f"({TIME})부터 · 무료배송 ({WON})원 이상 · 배송비 ({WON})원 · 쿠폰 ({WON})원 · (?:({TIME})까지|없음)",
            line,
        )
        need(m)
        at, minimum, fee, coupon, through = m.groups()
        rows.append(
            {
                "from": second(at),
                "freeFrom": int(minimum.replace(",", "")),
                "delivery": int(fee.replace(",", "")),
                "coupon": int(coupon.replace(",", "")),
                "through": second(through) if through else 0,
            }
        )
    return valid(
        {
            "store": head[1],
            "asof": second(head[2]),
            "until": second(head[3]),
            "steps": rows,
        }
    )


def current(plan, store, now):
    valid(plan)
    need(
        plan["store"] == store
        and type(now) is int
        and plan["asof"] <= now < plan["until"]
    )
    row = next(r for r in reversed(plan["steps"]) if r["from"] <= now)
    return {k: row[k] for k in terms.FIELDS}


def replace(previous, new, now):
    """Reject rollback or equal-time changes, including fallback to an expired edition."""
    valid(new)
    if previous is not None:
        valid(previous)
        need(
            new["store"] == previous["store"]
            and (new == previous or new["asof"] > previous["asof"])
        )
    current(new, new["store"], now)
    return new


def boundaries(plan):
    valid(plan)
    edges = [s["from"] for s in plan["steps"]] + [plan["until"]]
    return sorted(
        set(edges)
        | {
            s["through"] + 1
            for i, s in enumerate(plan["steps"])
            if edges[i] <= s["through"] < edges[i + 1]
        }
    )


def checks(plan, store, now, watches, *, fallback=False):
    """An index identifies a private watch. No estimated price is a receipt."""
    offer = current(plan, store, now)
    order = terms.shortlist(offer, now, watches, fallback=fallback)
    edges = [now] + [t for t in boundaries(plan) if t > now]
    transitions = []
    before = set(terms.shortlist(offer, now, watches))
    for edge in edges[1:-1]:
        after = set(terms.shortlist(current(plan, store, edge), edge, watches))
        if after - before:
            transitions.append({"at": edge, "check": sorted(after - before)})
        before = after
    return {"check": order, "recheckBy": edges[1], "later": transitions}


def demo():
    t = 1900000000
    row = {
        "from": t,
        "freeFrom": 100000,
        "delivery": 5000,
        "coupon": 3000,
        "through": t + 59,
    }
    plan = {
        "store": "sample",
        "asof": t,
        "until": t + 180,
        "steps": [row, row | {"from": t + 120, "freeFrom": 110000}],
    }
    watches = [{"price": 100000, "prior": 102000, "coupon": True, "limit": 100000}]
    need(all(read(render(plan, kind), kind) == plan for kind in ("html", "json")))
    return [checks(plan, "sample", t + i, watches) for i in (0, 60, 120)]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    for op in ("read", "publish"):
        sub.add_parser(op).add_argument("kind", choices=("html", "json"))
    sub.add_parser("demo")
    sub.add_parser("check").add_argument("--fallback", action="store_true")
    a = p.parse_args()
    try:
        if a.action == "demo":
            out = demo()
        else:
            data = sys.stdin.buffer.read(LIMIT + 1)
            need(len(data) <= LIMIT)
            text = data.decode("utf-8-sig")
            if a.action == "read":
                out = read(text, a.kind)
            elif a.action == "publish":
                print(render(read(text, "json"), a.kind))
                return
            else:
                doc = json.loads(text, object_pairs_hook=terms.unique)
                need(set(doc) == {"plan", "store", "now", "watches"})
                out = checks(**doc, fallback=a.fallback)
        print(json.dumps(out, ensure_ascii=False))
    except (
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        OverflowError,
        RecursionError,
        OSError,
    ):
        raise SystemExit("Hold. Check the calendar, current time and private inputs.")


if __name__ == "__main__":
    main()
