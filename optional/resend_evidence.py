"""Verify post-send campaign edits, reordering, HTTP, permissions and screens offline."""

import json
from statistics import median

from pao.core import require
from tools import resend
from tools.basket_choice import verify_quote

from . import resend_lag as lag
from .inbox_lab import PIN
from .perk_evidence import REJECTED, audit_decision, off, total
from .perk_panel import CEILING, PRICE, SKU
from .resend_panel import (
    KEYS,
    PLAN,
    RESULT,
    SECONDS,
    campaign,
    channel,
    grant,
    mail,
    notice,
)
from .woo.rule_mail import wire


def audit(r, n, delayed=False, *, mapping=None, paired=False):
    keys = lag.LANES if delayed else KEYS
    case = (lag.GRID if delayed else PLAN)[n]
    if mapping:
        require(not delayed)
        keys, case = mapping.KEYS, mapping.CASES[n]
    kind = case[0]
    deadline = r["deadline"]
    docs = lag.make(case, deadline) if delayed or mapping else notice(case, deadline)
    local = grant(
        n, ("add", "ok") if delayed and kind != "revoked" else case, deadline - SECONDS
    )
    require(
        r["n"] == n and r["case"] == list(case) and r["orders"] == r["released"] == 0
    )
    require(r["docs"] == docs and r["local"] == local)
    require(r["first"][0] <= r["first"][1] <= r["ready"] < 0)
    require((r["change"] is None) == (len(docs) == 1))
    if len(docs) > 1:
        require(r["first"][1] <= r["change"][0] <= r["change"][1] <= r["ready"])
    codes = local["approval"]["allowed"]
    if local["revoked"]:
        codes = []
        require(r["change"][1] <= r["revoked"] <= r["ready"])
    else:
        require(r["revoked"] is None)
    window = SECONDS * 1000
    require(window <= r["reset"] <= r["after"]["start"] <= r["after"]["end"])
    require(r["after"]["code"] == "perk01" and r["after"]["quote"] == REJECTED)
    truth = {}
    controls = {}
    for c, v in zip(docs[-1]["coupons"], r["control"], strict=True):
        code = c["code"]
        require(v["code"] == code and 0 <= v["start"] <= v["end"] < window)
        q = controls[code] = v["quote"]
        value = total(c, kind)
        if value is None:
            require(q == REJECTED)
        else:
            require(verify_quote(q, SKU, PRICE, off(c), "required") == ("use", value))
            if code in codes and value <= CEILING:
                truth[code] = value
    result = {
        "case": r["case"],
        "eligible": bool(truth),
        "winner": min(truth, key=truth.get, default=None),
        "by": {},
    }
    require(all(k in keys for k, *_ in r["unknown"]))
    for name in ("sent", "read", "labels", "screens", "receipts"):
        require(set(r[name]) == set(keys))
    retired, replica = ([], 1) if delayed or mapping else channel(case)
    if delayed:
        change = r["replica"]
        if case[2]:
            require(case[2] <= change[0] <= change[1] < window)
        else:
            require(change is None)
    parallel = []
    for i, key in enumerate(keys):
        event = r["read"][key]
        require(0 <= event["start"] <= event["at"] < window)
        versions = [1] + ([] if key in ("first", "page", "all") else retired)
        if mapping and (paired or key in mapping.FOLLOW) and len(docs) > 1:
            versions.append(2)
        seen = []
        size = 0
        floor = r["first"][1]
        for j, (rev, delivery) in enumerate(zip(versions, r["sent"][key], strict=True)):
            v, start, end, length = delivery
            require(rev == v and floor <= start <= end <= r["ready"])
            if j:
                require(r["change"][1] <= start)
            elif r["change"]:
                require(end <= r["change"][0])
            floor = end
            body = mail(n, key, docs, v)
            expected = docs[v - 1]
            masked = paired and key not in mapping.FOLLOW and v == 2
            if masked:
                body = body.replace(
                    "Free delivery no</p>", "Free delivery ?</p>"
                ).replace("Free delivery yes</p>", "Free delivery ?</p>")
                expected = expected | {
                    "coupons": [c | {"free": None} for c in expected["coupons"]]
                }
            require(len(wire((n + i) % 8, body)) == length)
            size += length
            if codes:
                observed = (
                    mapping.decode(key, body, paired)
                    if mapping
                    else resend.parse(body, key == "typed")
                )
                require(observed == (campaign(n), v, expected))
                seen.append(body)
        require(event["mail"] == seen)
        require(
            event["sizes"] == ([x[3] + 129 for x in r["sent"][key]] if codes else [])
        )
        version = (
            (versions[-1] if key in ("last", "typed") else max(versions))
            if codes
            else None
        )
        req = event["http"]
        status = extra = 0
        if codes and key in lag.TIMES:
            schedule = lag.TIMES[key]
            require(1 <= len(req) <= len(schedule))
            previous = event["start"]
            for attempt in req:
                require(previous <= attempt["start"] <= attempt["end"] <= event["at"])
                previous = attempt["end"]
            for j, attempt in enumerate(req):
                require(attempt["start"] >= schedule[j] and version == 1)
                status = attempt["status"]
                require(attempt["sent"] == f'"{campaign(n)}:1"')
                if status == 304:
                    require(not change or attempt["start"] <= change[1])
                    require(not attempt["body"])
                else:
                    require(change and attempt["end"] >= change[0] and status == 200)
                    require(attempt["body"] == mail(n, key, docs, 2))
                    extra = len(attempt["body"])
                    version = 2
                require(attempt["received"] == f'"{campaign(n)}:{version}"')
            require(len(req) == len(schedule) or version == 2)
        elif codes and key in ("page", "merge", "retry"):
            require(event["start"] <= req["start"] <= req["end"] <= event["at"])
            status = 503 if not replica else 304 if replica == version else 200
            tag = lambda v: f'"{campaign(n)}:{v}"' if v else None
            require(
                req["status"] == status
                and req["sent"] == tag(version)
                and req["received"] == tag(replica)
            )
            require(
                req["body"] == (mail(n, key, docs, replica) if status == 200 else "")
            )
            extra = len(req["body"])
            version = max(version, replica)
        else:
            require(req is None)
        require(event["revision"] == version)
        targets = []
        if key == "all":
            targets = codes
        elif key == "two" and not mapping:
            targets = codes[:2]
        elif key in ("largest", "two", "face"):
            targets = [
                v["code"]
                for v in sorted(docs[0]["coupons"], key=off, reverse=True)
                if v["code"] in codes
            ][: {"face": 1, "two": 2}.get(key)]
        elif codes and not (paired and key == "first"):
            candidates = [
                c
                for c in docs[version - 1]["coupons"]
                if c["code"] in codes and c["free"]
            ]
            targets = [
                x["code"]
                for x in sorted(candidates, key=off, reverse=True)[
                    : 2 if key == "retry" else 1
                ]
            ]
        decision = audit_decision(
            r, key, targets, controls, codes, truth, parallel, size, window
        )
        result["by"][key] = decision | {
            **({"requests": len(req or [])} if delayed else {}),
            "http": status,
            "body": extra,
            "messages": len(versions),
            "revision": version,
            "best_saved": int(truth and event["chosen"] == result["winner"] or 0),
        }
    level = 0
    for _, delta in sorted(parallel):
        level += delta
        require(0 <= level <= 7)
    return result


def load(file=RESULT, delayed=False):
    data = json.loads(file.read_bytes())
    require(
        data["smtp"] == PIN
        and data["versions"]
        == {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "UTC",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        }
    )
    require(len(data["rows"]) == len(lag.GRID if delayed else PLAN))
    return [audit(r, n, delayed) for n, r in enumerate(data["rows"])]


def summary(rows, delayed=False):
    keys = lag.LANES if delayed else KEYS
    split = 12 if delayed else 20
    for group in (rows[:split], rows[split:]):
        if not group:
            continue
        print(len(group), "opportunities", sum(r["eligible"] for r in group))
        fields = [
            "checks",
            "saved",
            "best_saved",
            "confirmed",
            "lowest",
            "unknown",
            "bad",
            "messages",
            "mail",
            "body",
        ]
        print(*fields, "GET HTTP304 median_ms")
        for k in keys:
            by = [x["by"][k] for x in group]
            delay = [x["delay"] for x in by if x["delay"] is not None]
            print(
                k,
                *(sum(x[field] for x in by) for field in fields),
                sum(x.get("requests", int(bool(x["http"]))) for x in by),
                sum(
                    x.get("requests", int(bool(x["http"])))
                    - int(x["http"] in (200, 503))
                    for x in by
                ),
                median(delay) if delay else "-",
            )


if __name__ == "__main__":
    summary(load())
    summary(load(lag.OUT, True), True)
