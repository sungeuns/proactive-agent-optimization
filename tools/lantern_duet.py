"""One approved basket among exact alternatives. No scheduler or notification sink.

Only the host supplies merchant bindings, user consent and fresh, paired Store API
responses. The two partial publication modes exist for controlled comparisons.
Keep one private SQLite file per one-shot request. Nothing here authorizes a
purchase, increasing quantity, making substitutions or recovering a spent grant.
"""

import json
import re
from dataclasses import dataclass
from itertools import product

from . import lantern_flock as ranked
from .lantern_board import stamp, valid_id
from .lantern_bulletin import CODE, SKU
from .lantern_cart import INVALID, integer, need
from .lantern_duet_cart import pair

MODES = ("brief", "scope", "html", "json")
HEAD = "<h2>공개 쿠폰 안내</h2>\n"
PROFILE = "fixed-product-krw-v1"


@dataclass(frozen=True)
class Basket:
    counts: tuple
    ceiling: int

    def lines(self, plan):
        return tuple(
            (w.item, w.sku, n)
            for w, n in zip(plan.watches, self.counts, strict=True)
            if n
        )


@dataclass(frozen=True)
class Request:
    plan: ranked.Plan
    mode: str
    choices: tuple

    def validate(self):
        p = self.plan
        need(type(p) is ranked.Plan and self.mode in MODES)
        p.validate()
        need(p.carts == 1 and len(p.watches) == 2 and p.marked is (self.mode == "json"))
        a, b = p.watches
        need(a.item < b.item and a.country == "KR")
        need(type(self.choices) is tuple and 1 <= len(self.choices) <= 5)
        seen = set()
        total = None
        for choice in self.choices:
            need(type(choice) is Basket)
            counts = choice.counts
            need(
                type(counts) is tuple
                and len(counts) == 2
                and all(integer(n) for n in counts)
            )
            need(
                counts not in seen
                and 1 <= sum(counts) <= 4
                and total in (None, sum(counts))
            )
            need(
                integer(choice.ceiling)
                and all(
                    choice.ceiling <= w.ceiling
                    for w, n in zip(p.watches, counts, strict=True)
                    if n
                )
            )
            total = sum(counts)
            seen.add(counts)


def terms(audit, mode):
    items = audit["items"]
    members = audit["members"]
    need(
        type(members) is list
        and all(valid_id(i) for i in members)
        and members == [i for i, _, _ in items if i in members]
    )
    obj = {
        "profile": PROFILE,
        "code": audit["code"],
        "end": audit["end"],
        "discount": audit["discount"],
        "minimum": 2,
        "country": "KR",
        "shipping": 0,
        "items": [[i, s, p, i in members] for i, s, p in items],
    }
    if mode != "brief":
        obj["scope"] = audit["scope"]
    if mode in ("html", "json"):
        obj["limit"] = audit["limit"]
    _validate(obj, mode)
    return obj


def _validate(obj, mode):
    keys = {
        "profile",
        "code",
        "end",
        "discount",
        "items",
        "minimum",
        "country",
        "shipping",
    }
    if mode != "brief":
        keys.add("scope")
    if mode in ("html", "json"):
        keys.add("limit")
    need(type(obj) is dict and set(obj) == keys and mode in MODES)
    need(obj["profile"] == PROFILE and obj["country"] == "KR")
    need(integer(obj["shipping"]) and obj["shipping"] == 0)
    need(integer(obj["minimum"]) and obj["minimum"] == 2)
    need(CODE.fullmatch(obj["code"]) and stamp(obj["end"]))
    need(integer(obj["discount"]) and obj["discount"] > 0)
    need(obj.get("scope", "same") in ("same", "pool"))
    need(integer(obj.get("limit", 0)) and obj.get("limit", 0) in (0, 2))
    rows = obj["items"]
    need(type(rows) is list and 2 <= len(rows) <= 100)
    seen = set()
    last = 0
    for row in rows:
        need(type(row) is list and len(row) == 4)
        i, s, p, member = row
        need(valid_id(i) and i > last and SKU.fullmatch(s) and s not in seen)
        need(integer(p) and obj["discount"] <= p < 100_000_000 and type(member) is bool)
        last = i
        seen.add(s)
    need(any(r[-1] for r in rows))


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
        f"<p>코드 {obj['code']} · 개당 {obj['discount']}원 할인 · 종료 {obj['end']}초 (Unix)</p>"
    ]
    lines.append("<p>최소 2개 · 한국 무료배송</p>")
    if "scope" in obj:
        lines.append(
            "<p>대상끼리 혼합 가능</p>"
            if obj["scope"] == "pool"
            else "<p>한 종류만 허용</p>"
        )
    if "limit" in obj:
        lines.append(
            "<p>할인 적용은 최대 2개</p>" if obj["limit"] else "<p>대상 전부 할인</p>"
        )
    lines.append("<ul>")
    for i, s, p, m in obj["items"]:
        lines.append(f"<li>{i} {s} {p}원 {'대상' if m else '제외'}</li>")
    lines.append("</ul>")
    return HEAD + "\n".join(lines)


def parse(html, mode):
    need(type(html) is str and len(html) <= 32768 and html.startswith(HEAD))
    body = html[len(HEAD) :]
    if mode == "json":
        obj = json.loads(body.removeprefix("<pre>").removesuffix("</pre>"))
    else:
        rows = body.split("\n")
        m = re.fullmatch(
            r"<p>코드 (\S+) · 개당 ([0-9]+)원 할인 · 종료 ([0-9]+)초 \(Unix\)</p>",
            rows[0],
        )
        need(m)
        code, discount, end = m.groups()
        start = rows.index("<ul>")
        items = []
        members = []
        for line in rows[start + 1 : -1]:
            m = re.fullmatch(r"<li>([0-9]+) (\S+) ([0-9]+)원 (대상|제외)</li>", line)
            need(m)
            i, s, p, flag = m.groups()
            items.append([int(i), s, int(p)])
            if flag == "대상":
                members.append(int(i))
        obj = terms(
            {
                "code": code,
                "end": int(end),
                "discount": int(discount),
                "items": items,
                "members": members,
                "scope": "pool" if "<p>대상끼리 혼합 가능</p>" in rows else "same",
                "limit": 2 if "<p>할인 적용은 최대 2개</p>" in rows else 0,
            },
            mode,
        )
    need(render(obj, mode, public=True) == html)
    return obj


def caption(lines):
    return " + ".join(f"{sku}×{n}" for _, sku, n in lines)


def estimates(obj, lines):
    prices = {pid: p for pid, _, p, m in obj["items"] if m}
    units = sum(n for _, _, n in lines)
    if units < obj["minimum"] or not all(i in prices for i, _, _ in lines):
        return set()
    base = sum(prices[i] * n for i, _, n in lines)
    scopes = (obj["scope"],) if "scope" in obj else ("pool", "same")
    limits = (obj["limit"],) if "limit" in obj else (0, 2)
    return {
        (base, base - obj["discount"] * min(units, limit or units))
        for scope, limit in product(scopes, limits)
        if len(lines) == 1 or scope == "pool"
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
    codes = [
        obj["code"] if all(indexed[i][-1] for i, _, _ in c.lines(plan)) else None
        for c in request.choices
    ]
    check.tick()
    return obj, codes


def _verify(obj, lines, policy, before, after):
    a, b = pair(policy, lines, before, after)
    prices = {pid: p for pid, _, p, _ in obj["items"]}
    for pid, _, n, unit, subtotal, total in b["lines"]:
        cut = subtotal - total
        need(
            prices[pid] == unit
            and cut % obj["discount"] == 0
            and cut // obj["discount"] <= n
        )
    totals = a["totals"][3], b["totals"][3]
    need(totals in estimates(obj, lines) and totals[1] < totals[0])
    return totals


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

    status = "no_candidate"
    try:
        obj, codes = _read(request, check, fetch)
        for choice, old, code in zip(
            request.choices, json.loads(baseline), codes, strict=True
        ):
            if not code or code == old:
                continue
            lines = choice.lines(plan)
            if not any(b <= choice.ceiling for _, b in estimates(obj, lines)):
                continue
            watch = next(w for w in plan.watches if w.item == lines[0][0])
            policy = watch.watch(code, obj["end"])
            check.tick()
            save("busy", 1)
            check.tick()
            merchant, fresh, before, after = read_cart(lines, code.lower())
            check.tick()
            need(merchant == watch.merchant and fresh is True)
            if after is None:
                status = "unverified"
                break
            original, total = _verify(obj, lines, policy, before, after)
            check.tick()
            if total > choice.ceiling:
                status = "over_budget"
                break
            if _read(request, check, fetch)[0] != obj:
                status = "changed"
                break
            check.tick()
            save("spent", 1)
            return "ready", {
                "sku": caption(lines),
                "coupon": code,
                "krw": total,
                "without": original,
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
