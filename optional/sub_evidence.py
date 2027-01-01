"""Check per-action HTTP timing, independently quoted cart prices and desktop pixels."""

import json
from statistics import median

from pao.core import require
from tools import sub_page
from tools.basket_choice import verify_quote

from . import sub_panel as p
from .perk_evidence import REJECTED, audit_decision
from .variant_panel import utc

SAMPLE = p.ROOT / "examples/subscription/measured.json"


def expected_http(row, n, k, tail=False):
    cases = p.TAIL if tail else p.CASES
    kind, _when = cases[n]
    push = k in p.PUSH
    rescue = k in p.RESCUE
    fresh = n % 2 == 0
    first = 1 if fresh else 3
    release = row["released"]
    log = row["events"][k]
    read = row["read"][k]
    until = row["deadline"]
    initial = (p.GROUP, first, p.offer_doc(until))
    changed = (p.GROUP, first + 1, p.offer_doc(until, True))
    mode = (
        "typed"
        if k == "typed"
        else "embedded"
        if k == "embedded"
        else "header"
        if push
        else "plain"
    )
    size = len(sub_page.render(initial, typed=k == "typed"))
    updated = len(sub_page.render(changed, typed=k == "typed"))
    start, opened, finished, status, sent, received = log[0]
    require(start == ("discover_" + mode if fresh else "refresh"))
    require(
        row["baseline"][1] <= opened <= finished <= row["ready"]
        and status == 200
        and sent == 0
    )
    require(
        received == size
        if not (fresh and k == "embedded")
        else size + 140 <= received <= size + 155
    )
    verify = []
    pushes = []
    refresh = []
    for action, t, u, status, a, b in log[1:]:
        require(opened <= t <= u and min(a, b) >= 0)
        if action == "refresh":
            require(
                status in (200, 304)
                and a == 0
                and b == (updated if status == 200 else 0)
            )
            if status == 200:
                require(u >= release and kind != "unchanged")
            else:
                require(kind == "unchanged" or t <= release)
            refresh.append((t, u, status))
        elif action == "push":
            require(
                push
                and t >= release
                and u < p.WINDOW
                and a in (size, updated)
                and b == 0
            )
            pushes.append((status, t, u, a))
        else:
            require(push)
            if action in ("subscribe", "unsubscribe"):
                require(status == 202 and 250 <= a <= 300 and b == 0)
            else:
                require(
                    action
                    in ("verify_subscribe", "verify_unsubscribe", "verify_denied")
                )
                require(
                    a == 0
                    and (status, b)
                    == ((204, 0) if action == "verify_denied" else (200, 27))
                )
            verify.append((action, t, u))

    if push:
        expected = []
        join = fresh or cases[n - 1][0] == "denied"
        if join:
            expected += [
                "subscribe",
                "verify_denied" if kind == "denied" else "verify_subscribe",
            ]
        if kind == "short" and rescue:
            expected += ["subscribe", "verify_subscribe"]
        if not fresh and (kind != "expired" or rescue):
            expected += ["unsubscribe", "verify_unsubscribe"]
        require(expected == [v[0] for v in verify])
        for a, b in zip(verify[::2], verify[1::2], strict=True):
            require(a[2] <= b[1])
        if kind == "gap":
            require(
                verify[0][2] < 0 and verify[1][1] >= 1450 and release <= verify[1][1]
            )
        if kind == "short" and rescue:
            require(1950 <= verify[2][1] < row["initial_lease"][k])
        if kind == "expired":
            require((row["initial_lease"][k] > p.WINDOW) == rescue)
        if kind == "revoked":
            require(verify[-1][2] < 0)
        no_delivery = kind in ("gap", "lost", "denied", "unchanged", "revoked") or (
            kind == "expired" and not rescue
        )
        wanted = (
            []
            if no_delivery
            else [503, 204]
            if kind == "retry"
            else [204] * 3
            if kind == "duplicate"
            else [204]
        )
        require([e[0] for e in pushes] == wanted)
        require(
            [e[3] for e in pushes]
            == (
                [updated, updated, size]
                if kind == "duplicate"
                else [updated] * len(wanted)
            )
        )
        if kind == "retry":
            require(pushes[1][1] >= pushes[0][2] + 600)
        if rescue and join and kind != "denied":
            t, u, status = refresh.pop(0)
            require(t >= verify[1][2] and status == (200 if kind == "gap" else 304))
        if tail and rescue:
            seen = read["seen"]
            # For a late publication the old policy stops after the backup GET.
            # The replacement waits on the existing callback without a second GET.
            require(1 <= len(seen) <= 3)
            got = next((t for status, t, _, _ in pushes if status == 204), None)
            if refresh:
                require(len(refresh) == 1)
                t, u, status = refresh[0]
                require(
                    t >= 2898
                    and seen[0][1] == first
                    and seen[0][0] <= t
                    and u <= seen[1][0]
                )
                require(len(seen) == (3 if k == "sync" and seen[1][1] == first else 2))
                if status == 200:
                    require(seen[1][1] == first + 1)
            else:
                require(len(seen) == 1 and got is not None and seen[0][1] == first + 1)
            if seen[-1][1] == first + 1:
                require(seen[-1][0] >= release)
                require(
                    (got is not None and seen[-1][0] >= got)
                    or (refresh and refresh[-1][2] == 200)
                )
            else:
                require(
                    seen[-1][1] == first
                    and seen[-1][0] >= (2898 if k == "guard" else p.WINDOW - 242)
                )
                require(
                    got is None
                    or seen[-1][0]
                    <= next(u for status, t, u, _ in pushes if status == 204)
                )
            return totals(log, verify, pushes)
        success = bool(pushes) or (rescue and kind == "gap")
        if k == "guard" and not success and kind != "revoked":
            t, u, status = refresh.pop(0)
            require(t >= 2898 and status == (304 if kind == "unchanged" else 200))
            success = status == 200
        require(not refresh)
        if kind != "revoked":
            seen = read["seen"]
            require(
                len(seen) == (2 if k == "guard" and not pushes and kind != "gap" else 1)
            )
            require(seen[-1][1] == first + int(success))
            if success:
                require(seen[-1][0] >= release)
                if pushes:
                    require(seen[-1][0] >= next(t for s, t, u, a in pushes if s == 204))
            else:
                require(seen[-1][0] >= (2898 if k == "guard" else p.WINDOW - 242))
    elif kind != "revoked":
        require(1 <= len(refresh) <= len(p.POLL[k]))
        require(len(read["seen"]) == len(refresh))
        for i, ((t, u, status), (at, v)) in enumerate(
            zip(refresh, read["seen"], strict=True)
        ):
            require(t >= p.POLL[k][i] and u <= at and v == first + (status == 200))
            if i + 1 < len(refresh):
                require(status == 304)
        require(len(refresh) == len(p.POLL[k]) or refresh[-1][-1] == 200)
    if kind == "revoked":
        require(not read["seen"] and not pushes and not refresh)
    return totals(log, verify, pushes)


def totals(log, verify, pushes):
    return {
        "requests": len(log),
        "gets": sum(e[0].startswith(("refresh", "discover")) for e in log),
        "pushes": len(pushes),
        "bytes": sum(e[4] + e[5] for e in log),
        "management": len(verify),
    }


def audit(row, n, tail=False):
    kind, when = (p.TAIL if tail else p.CASES)[n]
    require(row["n"] == n and row["case"] == [kind, when] and row["orders"] == 0)
    require(row["baseline"][0] <= row["baseline"][1] <= row["ready"] < -350)
    require(
        row["approval"]
        == {
            "synthetic_approved": True,
            "allowed": [p.CODE],
            "sku": p.SKU,
            "expires": utc(row["deadline"] + 200),
            "ceiling": 100000,
        }
    )
    start = row["released"]
    if kind == "unchanged":
        require(row["write"] is None and start == 0)
    else:
        require(when <= row["write"][0] <= row["write"][1] <= start)
    control = row["control"]
    require(
        control["code"] == p.CODE
        and start <= control["start"] <= control["end"] < p.WINDOW
    )
    require(p.WINDOW <= row["reset"] <= row["after"]["start"] <= row["after"]["end"])
    require(row["after"]["code"] == p.CODE and row["after"]["quote"] == REJECTED)
    q = control["quote"]
    if kind == "spent":
        require(q == REJECTED)
    else:
        amount = 110000 if kind == "unchanged" else 95000
        require(verify_quote(q, p.SKU, 110000, 15000, "required") == ("use", amount))
    codes = [] if kind == "revoked" else [p.CODE]
    truth = (
        {p.CODE: q["total"]} if codes and q != REJECTED and q["total"] <= 100000 else {}
    )
    require(bool(truth) == p.eligible(kind))
    for name in ("events", "read", "screens", "labels", "receipts", "initial_lease"):
        require(set(row[name]) == set(p.KEYS))
    require(all(x[0] in p.KEYS for x in row["unknown"]))
    by = {}
    parallel = []
    for k in p.KEYS:
        read = row["read"][k]
        http = expected_http(row, n, k, tail)
        require(0 <= read["start"] <= read["at"] < p.WINDOW)
        if read["seen"]:
            require(read["seen"][-1][0] == read["at"])
        targets = (
            [p.CODE]
            if read["seen"]
            and read["seen"][-1][1] % 2 == 0
            and read["at"] < p.WINDOW - 240
            else []
        )
        require(len(read["calls"]) == len(targets))
        scored = audit_decision(
            row, k, targets, {p.CODE: q}, codes, truth, parallel, 0, p.WINDOW
        )
        by[k] = http | {
            name: scored[name]
            for name in (
                "checks",
                "bad",
                "unknown",
                "confirmed",
                "saved",
                "delay",
                "sensitivity",
            )
        }
    level = 0
    for _, delta in sorted(parallel):
        level += delta
        require(0 <= level <= 7)
    return {
        "timeline": {
            k: {
                "requests": [
                    [a, start, u, status]
                    for a, start, u, status, *_ in log
                    if start >= 0 and start < p.WINDOW
                ],
                "seen": row["read"][k]["seen"],
                "quote": [[c["start"], c["end"]] for c in row["read"][k]["calls"]],
            }
            for k, log in row["events"].items()
        },
        "kind": kind,
        "when": when,
        "release": start,
        "eligible": bool(truth),
        "by": by,
    }


def load(tail=False):
    data = json.loads((p.TRESULT if tail else p.RESULT).read_bytes())
    require(
        data["versions"]
        == {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "UTC",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        }
    )
    require(len(data["rows"]) == len(p.TAIL if tail else p.CASES))
    return [audit(r, n, tail) for n, r in enumerate(data["rows"])]


def summary(rows):
    result = {}
    for k in p.KEYS:
        v = [r["by"][k] for r in rows]
        delay = [e["delay"] for e in v if e["confirmed"]]
        result[k] = {key: sum(e[key] for e in v) for key in v[0] if key != "delay"}
        result[k]["median"] = median(delay) if delay else None
    return result


def sample():
    return {
        k: {"cases": rows, "summary": summary(rows)}
        for k, rows in [("initial", load()), ("late", load(True))]
    }


if __name__ == "__main__":
    for name, block in sample().items():
        print(name, sum(r["eligible"] for r in block["cases"]), "eligible")
        for k, v in block["summary"].items():
            print(k, v)
