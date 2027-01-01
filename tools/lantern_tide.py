"""One approved return to a single public Woo coupon. Offline experiment only.

The trusted host binds the exact merchant, complete published terms, page and
one fresh batch to the same guest. A private SQLite file represents one grant
and one opportunity to wake. Never treat list order as the user's preference.
"""

import json
import re
from dataclasses import dataclass

from . import lantern_flock as ranked
from .lantern_board import stamp, valid_id
from .lantern_bulletin import CODE, SKU
from .lantern_cart import INVALID, integer, need
from .lantern_tide_pair import pair

MODES = ("price", "html", "json")
HEAD = "<h2>공개 쿠폰 안내</h2>\n"
PROFILE = "single-fixed-krw-v1"
COUNTRIES = ("KR", "JP")


@dataclass(frozen=True)
class Request:
    plan: ranked.Plan
    mode: str
    intent: str

    def validate(self):
        need(type(self.plan) is ranked.Plan and self.mode in MODES)
        self.plan.validate()
        need(self.plan.carts == 1 and 2 <= len(self.plan.watches) <= 4)
        need(
            self.plan.marked is (self.mode == "json")
            and self.intent in ("save", "coupon")
        )


def terms(audit, mode):
    """Whitelist only public seller data from a complete, verified source."""
    members = audit["members"]
    items = audit["items"]
    need(type(members) is list and all(valid_id(i) for i in members))
    need(members == [i for i, _, _ in items if i in members])
    obj = {
        "profile": PROFILE,
        "code": audit["code"],
        "end": audit["end"],
        "discount": audit["discount"],
        "items": [[i, s, p, i in members] for i, s, p in items],
        "zones": {},
    }
    need(set(audit["zones"]) == set(COUNTRIES))
    for c in COUNTRIES:
        z = audit["zones"][c]
        obj["zones"][c] = [z["minimum"], z["fee"]] + (
            [] if mode == "price" else [z["before_coupon"]]
        )
    _validate(obj, mode)
    return obj


def _money(v):
    return integer(v) and 0 < v < 100_000_000


def _validate(obj, mode):
    need(
        mode in MODES
        and type(obj) is dict
        and set(obj) == {"profile", "code", "end", "discount", "items", "zones"}
    )
    need(
        obj["profile"] == PROFILE and CODE.fullmatch(obj["code"]) and stamp(obj["end"])
    )
    need(_money(obj["discount"]))
    items = obj["items"]
    need(type(items) is list and 1 <= len(items) <= 100)
    last, seen = 0, set()
    for row in items:
        need(type(row) is list)
        i, s, p, member = row
        need(valid_id(i) and i > last and SKU.fullmatch(s) and s not in seen)
        need(_money(p) and obj["discount"] <= p and type(member) is bool)
        last = i
        seen.add(s)
    need(any(row[3] for row in items))
    zones = obj["zones"]
    need(type(zones) is dict and set(zones) == set(COUNTRIES))
    for z in zones.values():
        need(type(z) is list and len(z) == (2 if mode == "price" else 3))
        need(_money(z[0]) and _money(z[1]) and (len(z) == 2 or type(z[2]) is bool))


def render(obj, mode, *, public):
    need(public is True)
    _validate(obj, mode)
    if mode == "json":
        return (
            HEAD
            + "<pre>"
            + json.dumps(obj, sort_keys=True, separators=(",", ":"))
            + "</pre>"
        )
    lines = [
        f"<p>코드 {obj['code']} · 정액 할인 {obj['discount']}원 · 종료 {obj['end']}초 (Unix)</p>",
        "<ul>",
    ]
    for i, s, p, m in obj["items"]:
        lines.append(f"<li>{i} {s} {p}원 {'대상' if m else '제외'}</li>")
    lines.append("</ul>")
    for c in COUNTRIES:
        z = obj["zones"][c]
        basis = (
            "" if len(z) == 2 else (" · 쿠폰 적용 전" if z[2] else " · 쿠폰 적용 후")
        )
        lines.append(f"<p>{c} {z[0]}원 이상 무료배송 · 미달 {z[1]}원{basis}</p>")
    return HEAD + "\n".join(lines)


def parse(html, mode):
    need(type(html) is str and 0 < len(html) <= 32768 and html.startswith(HEAD))
    body = html[len(HEAD) :]
    if mode == "json":
        obj = json.loads(body.removeprefix("<pre>").removesuffix("</pre>"))
    else:
        header, _, *rows, close, kr, jp = body.split("\n")
        m = re.fullmatch(
            r"<p>코드 (\S+) · 정액 할인 ([0-9]+)원 · 종료 ([0-9]+)초 \(Unix\)</p>",
            header,
        )
        need(m and close == "</ul>")
        code, discount, end = m.groups()
        items = []
        for line in rows:
            m = re.fullmatch(r"<li>([0-9]+) (\S+) ([0-9]+)원 (대상|제외)</li>", line)
            need(m)
            pid, sku, p, member = m.groups()
            items.append([int(pid), sku, int(p), member == "대상"])
        zones = {}
        for c, line in zip(COUNTRIES, (kr, jp), strict=True):
            m = re.fullmatch(
                r"<p>"
                + c
                + r" ([0-9]+)원 이상 무료배송 · 미달 ([0-9]+)원(?: · 쿠폰 적용 (전|후))?</p>",
                line,
            )
            need(m)
            limit, fee, basis = m.groups()
            zones[c] = [int(limit), int(fee)] + (
                [] if basis is None else [basis == "전"]
            )
        obj = {
            "profile": PROFILE,
            "code": code,
            "discount": int(discount),
            "end": int(end),
            "items": items,
            "zones": zones,
        }
    need(render(obj, mode, public=True) == html)
    return obj


def estimates(obj, w):
    """Return possible (regular total, coupon total) pairs inclusive of shipping."""
    price = next(row[2] for row in obj["items"] if row[:2] == [w.item, w.sku])
    off = obj["discount"]
    minimum, fee, *bases = obj["zones"][w.country]
    before = price + (fee if price < minimum else 0)
    return {
        (
            before,
            price - off + (fee if (price if early else price - off) < minimum else 0),
        )
        for early in (bases or [True, False])
    }


def _read(request, check, fetch):
    plan = request.plan
    check.tick()
    response = fetch(plan.page.path())
    check.tick()
    obj = parse(plan.page.body(*response), request.mode)
    check.until = min(check.until, obj["end"] * 1000)
    indexed = {row[0]: row[1:] for row in obj["items"]}
    for w in plan.watches:
        need(indexed[w.item][0] == w.sku)
    check.tick()
    return obj, [obj["code"] if indexed[w.item][-1] else None for w in plan.watches]


def _guard(db, request):
    need(type(request) is Request)
    request.validate()
    ranked._validate(db, request.plan)


def enroll(db, request, *, clock, permitted, fetch):
    _guard(db, request)
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE ranked(pin BLOB,baseline TEXT,used INTEGER,last INTEGER,state TEXT)"
        )
        check = ranked._Check(
            request.plan,
            clock,
            lambda _: permitted(request),
            request.plan.watches[0].start,
        )
        _, codes = _read(request, check, fetch)
        db.execute(
            "INSERT INTO ranked VALUES(?,?,?,?,?)",
            ranked._record(request, json.dumps(codes), 0, check.tick(), "active"),
        )


def wake(db, request, *, clock, permitted, fetch, read_cart):
    """Consume this one return before I/O, including any crash or inconclusive result."""
    _guard(db, request)
    with db:
        db.execute("BEGIN IMMEDIATE")
        baseline, used, last, state = ranked._read(db, request)
        if state != "active":
            need(state in ("closed", "revoked", "spent", "busy"))
            return state, None
        need(used == 0 and integer(last))
        db.execute(
            "UPDATE ranked SET pin=?,baseline=?,used=?,last=?,state=?",
            ranked._record(request, None, 0, last, "busy"),
        )
    plan = request.plan
    check = ranked._Check(plan, clock, lambda _: permitted(request), last)

    def save(state, n):
        nonlocal used, last
        with db:
            db.execute("BEGIN IMMEDIATE")
            need(ranked._read(db, request) == (None, used, last, "busy"))
            used, last = n, check.last
            db.execute(
                "UPDATE ranked SET pin=?,baseline=?,used=?,last=?,state=?",
                ranked._record(request, None, used, last, state),
            )

    def eligible(w, a, b):
        return b <= w.ceiling and (request.intent == "coupon" or b < a)

    status = "no_candidate"
    try:
        obj, codes = _read(request, check, fetch)
        for w, old, code in zip(plan.watches, json.loads(baseline), codes, strict=True):
            if not code or code == old:
                continue
            possible = estimates(obj, w)
            if not any(eligible(w, a, b) for a, b in possible):
                continue
            check.tick()
            save("busy", 1)
            check.tick()
            merchant, fresh, before, after = read_cart(w, code.lower())
            check.tick()
            need(merchant == w.merchant and fresh is True)
            a, b = pair(w.watch(code, obj["end"]), before, after)
            need(b[0] == next(row[2] for row in obj["items"] if row[0] == w.item))
            need(b[1] == obj["discount"] and (a[3], b[3]) in possible)
            check.tick()
            if not eligible(w, a[3], b[3]):
                status = "rejected"
                break
            if _read(request, check, fetch)[0] != obj:
                status = "changed"
                break
            check.tick()
            save("spent", 1)
            return "ready", {
                "sku": w.sku,
                "coupon": code,
                "krw": b[3],
                "without": a[3],
                "until": check.until,
            }
        check.tick()
    except ranked._Denied:
        save("revoked", used)
        return "revoked", None
    except (*INVALID, OSError, OverflowError, RecursionError):
        status = "unverified"
    save("closed", used)
    return status, None
