"""Compare a measured seller-side subscription with a public snapshot at each step."""

import json
import re
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstrelay_native_fee as shipping
from . import catch_renew_firstrelay_native_live as lab
from . import catch_renew_firstrelay_native_meta as meta

ROOT = lab.ROOT
OUT = ROOT / "results/catch-renew-firstrelay-native.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "f54b7dd1e0c6f7f4d329530339fb3a1c2881488495c82e1bd6d9d91ac5e2c47f"
META_PIN = "2da07c65a7db89f88b7ae12804b24aacb33676b847878548c2a1d6df90793c60"
LOSS_PIN = "2bdc91b801853f266d9b4d6aadf2c036cfb3e0ba39b03121b7d911468671a840"
FEE_PIN = "43b37463a4cc1c5c3046cc30793cc94996ca5393843c42531cb716f20690f1a9"
FEE = RAW.with_name("catch-renew-firstrelay-native-fee.json")
META = RAW.with_name("catch-renew-firstrelay-native-meta.json")


def need(test):
    if not test:
        raise ValueError("Inconsistent native seller observation")


def same(x, y):
    def dump(a):
        return json.dumps(a, sort_keys=True, separators=(",", ":"), allow_nan=False)

    need(dump(x) == dump(y))


def check_pages(pages, start, fee, include=None):
    """Independent page/identity check. Empty selection means no GET."""
    by_id = {}
    if include is None:
        size = pages[0][3]
        need(205 <= size <= 206)
        expected = (size + 99) // 100
    else:
        need(include == sorted(set(include)))
        expected = (len(include) + 99) // 100
    need(len(pages) == expected)
    for j, (t, u, status, n, p, sql, length, gz, digest, charge, rows) in enumerate(
        pages
    ):
        need(start <= t <= u and status == 200 and charge == fee)
        need(0 <= n <= 206 and p == (n + 99) // 100)
        need(sql > 0 and min(length, gz) > 0 and re.fullmatch("[a-f0-9]{64}", digest))
        if include is None:
            need(n == size and len(rows) == min(100, n - 100 * j))
        else:
            ids = include[j * 100 : (j + 1) * 100]
            need(n == len(rows) <= len(ids) and all(r[0] in ids for r in rows))
        for i, price in rows:
            need(type(i) is int and i > 0 and i not in by_id)
            need(price is None or type(price) is int and 0 < price < 10**9)
            by_id[i] = price
        start = u
    need(list(by_id) == sorted(by_id))
    return by_id, start


def page_count(pages):
    return Counter(
        GET=len(pages),
        rows=sum(len(v[-1]) for v in pages),
        queries=sum(v[5] for v in pages),
        body=sum(v[6] for v in pages),
        gzip=sum(v[7] for v in pages),
    )


def delivered(prices, fee):
    return {k: None if v is None else v + fee for k, v in prices.items()}


def eligible(board):
    return {k for k, v in board.items() if v is not None and v <= 100000}


def arrivals(old, new):
    return eligible(new).intersection(old) - eligible(old)


def compare(truth, prior, actual, prev):
    wrong = {
        k
        for k in truth.keys() | actual.keys()
        if truth.get(k, "absent") != actual.get(k, "absent")
    }
    gold, seen = eligible(truth), eligible(actual)
    transitions, observed = arrivals(prior, truth), arrivals(prev, actual)
    return Counter(
        incorrectTicks=int(bool(wrong)),
        wrong=len(wrong),
        missing=len(gold - seen),
        extra=len(seen - gold),
        arrivals=len(transitions),
        found=len(observed & transitions),
        spurious=len(observed - transitions),
        missed=len(transitions - observed),
    )


VARIANTS = ("products", "status", "shipping", "clock", "lost", "coalesced", "check")


def expected(kind, ids, returner, prices, fee):
    if kind == "new" or kind == "publish":
        prices[returner] = 95000
    if kind in ("draft", "delete"):
        del prices[returner]
    if kind in ("up", "down"):
        prices[ids[0]] = 95001 if kind == "up" else 95000
    if kind in ("out", "back"):
        prices[ids[1]] = None if kind == "out" else 95000
    if kind in ("arm", "startDue", "endDue"):
        prices[ids[3]] = 94000 if kind == "startDue" else 120000
    if kind in ("gap", "undo"):
        prices[ids[23]] = 95001 if kind == "gap" else 95000
    if kind in ("quickUp", "quickDown"):
        prices[ids[11]] = 95001 if kind == "quickUp" else 95000
    if kind in ("blind", "repair"):
        prices[ids[20]] = 95001 if kind == "blind" else 95000
    if kind == "burst":
        for i in ids[40:141]:
            prices[i] = 95001
    if kind in ("feeUp", "feeDown"):
        return 5001 if kind == "feeUp" else 5000
    return fee


def journal_tags(e):
    kind = e["kind"]
    if kind in ("quiet", "blind", "startDue", "endDue"):
        return []
    if kind in ("feeUp", "feeDown"):
        return ["fee"]
    if kind == "new":
        return ["status", "new"]
    if kind in ("draft", "publish"):
        return ["status"]
    if kind == "delete":
        return ["delete"]
    if kind == "burst":
        return ["update"] * 101
    return ["update"]


def apply(variant, e, selected, prior, fee, refresh):
    state = prior.copy()
    if (
        variant == "lost"
        and e["kind"] == "gap"
        or variant == "coalesced"
        and e["kind"] == "quickUp"
    ):
        return state, fee
    targets = set()
    for tag, i, info in e["entries"]:
        if tag == "fee":
            if variant not in ("products", "status"):
                fee = info
        elif tag != "status" or variant != "products":
            targets.add(i)
    if variant not in ("products", "status", "shipping"):
        targets.update(e["due"])
    for i in targets:
        if i in selected:
            state[i] = selected[i]
        else:
            state.pop(i, None)
    if variant == "check" and refresh:
        state = refresh.copy()
        fee = e["refresh"][0][9]
    return state, fee


def versions(r, zone):
    v = r["version"]
    need(
        v["timezone"] == zone
        and v["wordpress"] == "7.2"
        and v["woocommerce"] == "11.4.1"
    )
    same(r["orders"], [0])


def check_store(r, zone):
    versions(r, zone)
    ids = r["seed"]["ids"]
    need(ids == sorted(set(ids)) and len(ids) == 205)
    t, fee, dates, db = r["cold"]
    need(fee == 5000 and db == 205 and t < r["seed"]["end"])
    same(dates, [[0, r["seed"]["end"]]] * 205)
    truth, t = check_pages(r["initial"], t, fee)
    same(truth, dict.fromkeys(ids, 95000))
    history = {k: (truth.copy(), fee) for k in VARIANTS}
    scores = {k: Counter() for k in VARIANTS}
    errors = {k: [] for k in VARIANTS}
    costs = {
        k: Counter()
        for k in (
            "all",
            "select",
            "refresh",
            "smallAll",
            "smallSelect",
            "burstAll",
            "burstSelect",
        )
    }
    costs["cold"] = page_count(r["initial"])
    tracking = Counter(initialMetadataSQL=db)
    seen = {i: {x for x in pair if x} for i, pair in zip(ids, dates, strict=True)}
    before = delivered(truth, fee)
    head = 0
    add_id = None
    windows = None
    quick = []
    for j, (e, kind) in enumerate(zip(r["edits"], lab.STEPS, strict=True)):
        a, b, count, amount, sql = e["write"]
        need(e["kind"] == kind and t <= a <= b <= e["poll"] and sql >= 0)
        entries = e["entries"]
        need(count == len(entries))
        same([v[0] for v in entries], journal_tags(e))
        stored = b"".join(
            json.dumps(v, separators=(",", ":")).encode() + b"\n" for v in entries
        )
        need(len(stored) == amount and e["head"] == head + amount)
        head += amount
        tracking.update(
            polls=1,
            writes=count,
            logBytes=amount,
            mutationSQL=sql,
            logAdvance=int(amount > 0),
        )
        if kind == "new":
            add_id = entries[1][1]
            need(add_id > max(ids))
        if kind == "arm":
            windows = [a + 6, a + 15]
        fee = expected(kind, ids, add_id, truth, fee)
        notified = set()
        for tag, i, value in entries:
            if tag == "fee":
                need(i == 0 and value == fee)
                continue
            notified.add(i)
            if tag in ("new", "update"):
                published, stock, price, start, end = value
                need(published == "publish" and i in truth)
                need(
                    stock == (truth[i] is not None)
                    and (stock and price == truth[i] or not stock and price == 95000)
                )
                same(
                    [start, end],
                    windows
                    if i == ids[3]
                    else [0, 0]
                    if i == add_id
                    else [0, r["seed"]["end"]],
                )
                seen[i] = {d for d in (start, end) if d > e["poll"]}
            elif tag == "status":
                need(
                    i == add_id and value == ("draft" if kind == "draft" else "publish")
                )
            else:
                need(i == add_id and value is None)
                seen.pop(i, None)
        due = sorted(i for i in seen if any(d <= e["poll"] for d in seen[i]))
        for i in due:
            seen[i] = {d for d in seen[i] if d > e["poll"]}
        same(e["due"], due)
        same(due, [ids[3]] if kind in ("startDue", "endDue") else [])
        same(e["ids"], sorted(notified.union(due)))
        all_items, t = check_pages(e["all"], e["poll"], fee)
        same(all_items, truth)
        selected, t = check_pages(e["select"], t, fee, e["ids"])
        same(selected, {i: truth[i] for i in e["ids"] if i in truth})
        if kind == "arm":
            need(t < windows[0])
        if kind in ("startDue", "startJob"):
            need(windows[0] < a <= t < windows[1])
        if kind in ("endDue", "endJob"):
            need(windows[1] < a)
        if kind in ("quickUp", "quickDown"):
            quick.append(entries[0][2][2] + fee)
        if kind in ("feeUp", "feeDown"):
            slot, c, d, codes, n, items, extensions = e["cart"]
            need(slot == 0 and t <= c <= d and n > 0 and not extensions)
            same(codes, [200, 200, 201, 200])
            same(items, [[95000, 0, fee, 95000 + fee, []]])
            t = d
        refresh = {}
        need(
            bool(e["refresh"])
            == (kind == "quiet" and j > 0 and lab.STEPS[j - 1] == "blind")
        )
        if e["refresh"]:
            refresh, t = check_pages(e["refresh"], t, fee)
            same(refresh, truth)
        now = delivered(truth, fee)
        for k, (prev, old_fee) in history.items():
            state, new_fee = apply(k, e, selected, prev, old_fee, refresh)
            score = compare(
                now, before, delivered(state, new_fee), delivered(prev, old_fee)
            )
            scores[k].update(score)
            if score["incorrectTicks"]:
                errors[k].append([j + 1, kind, score["wrong"]])
            history[k] = state, new_fee
        before = now
        for k in ("all", "select", "refresh"):
            costs[k].update(page_count(e[k]))
        for k in ("all", "select"):
            costs[("burst" if kind == "burst" else "small") + k.title()].update(
                page_count(e[k])
            )
        tracking.update(targets=len(e["ids"]), scheduledLookups=len(e["due"]))
    same(quick, [100001, 100000])
    same(errors["clock"], [[24, "blind", 1], [25, "quiet", 1]])
    same(errors["check"], [[24, "blind", 1]])
    costs["fullCold"] = costs["cold"] + costs["all"]
    costs["clockCold"] = costs["cold"] + costs["select"]
    costs["checkCold"] = costs["clockCold"] + costs["refresh"]
    return {
        "scores": scores,
        "mismatch": errors,
        "reads": costs,
        "observer": tracking,
        "quickTotals": quick,
    }


def prefix(r):
    clean = r["edits"][:23]
    count = {
        k: sum((page_count(e[k]) for e in clean), start=Counter())
        for k in ("all", "select")
    }
    count["coldFull"] = count["all"] + page_count(r["initial"])
    count["coldSelect"] = count["select"] + page_count(r["initial"])
    return {
        "polls": len(clean),
        "logged": sum(e["write"][2] for e in clean),
        "bytes": sum(e["write"][3] for e in clean),
        "costs": count,
    }


def metadata(record, zone):
    versions(record, zone)
    start, end = record["base"], record["end"]
    need(0 < start < end)
    expected = []
    table = {}
    for width in meta.WIDTHS:
        values = []
        for j in range(width):
            if j % 7 == 0:
                values.append([start + j, start + 600 + j])
            else:
                values.append([0, end if j % 11 else 0])
        for mode in meta.MODES:
            expected.append((width, mode, values))
    for row, (width, mode, values) in zip(record["checks"], expected, strict=True):
        need((row["n"], row["mode"]) == (width, mode))
        same(values, row["dates"])
        need(row["cached"] == (0 if mode == "dates" else width))
        need(row["queries"] == (width if mode == "row" else 1))
        if mode == "dates":
            need(row["touched"] == sum(int(t > 0) for dates in values for t in dates))
        else:
            need(row["touched"] >= width)
            if mode == "cache":
                need(row["touched"] == table[str(width)]["row"]["touched"])
        table.setdefault(str(width), {})[mode] = {
            k: row[k] for k in ("touched", "queries", "cached")
        }
    return table


def flat(pages):
    return dict(item for p in pages for item in p[-1])


def lose(store, lost_tick, period, policy=False):
    initial = store["initial"]
    state = flat(initial)
    until = store["seed"]["end"]
    future = {i: {until} for i in state}
    fee = initial[0][9]
    correct = delivered(state, fee)
    tally = Counter()
    for j, e in enumerate(store["edits"][:23], 1):
        previous = delivered(state, fee)
        keys = set()
        for tag, i, value in [] if j == lost_tick else e["entries"]:
            if tag == "fee":
                fee = value
                continue
            keys.add(i)
            if tag in ("new", "update"):
                future[i] = {d for d in value[-2:] if d > e["poll"]}
            elif tag in ("trash", "delete"):
                future.pop(i, None)
        for i, scheduled in future.items():
            if any(d <= e["poll"] for d in scheduled):
                keys.add(i)
                future[i] = {d for d in scheduled if d > e["poll"]}
        old_gold, correct = correct, delivered(flat(e["all"]), e["all"][0][9])
        if policy or period and j % period == 0:
            fee = e["all"][0][9]
            tally["policyReads"] += 1
        if period and j % period == 0:
            state, fee = flat(e["all"]), e["all"][0][9]
            tally["full"] += 1
            tally["GET"] += len(e["all"])
        elif keys:
            need(keys <= set(e["ids"]))
            readings = flat(e["select"])
            for i in keys:
                if i in readings:
                    state[i] = readings[i]
                else:
                    state.pop(i, None)
            tally["GET"] += 1
        tally.update(compare(correct, old_gold, delivered(state, fee), previous))
    return tally


def losses(store, policy=False):
    events = [
        (j, e["kind"]) for j, e in enumerate(store["edits"][:23], 1) if e["entries"]
    ]
    reference = lose(store, None, 0)
    need(reference["wrong"] == reference["missed"] == reference["spurious"] == 0)
    modes = {}
    for period in (0, 8, 4, 2, 1):
        totals = Counter()
        lost = {}
        for j, kind in events:
            count = lose(store, j, period, policy)
            totals.update(count)
            if count["missed"]:
                lost[kind] = count["missed"]
        modes[str(period)] = {"total": totals, "lossByEdit": lost}
    return {"reference": reference, "scenarios": len(events), "periods": modes}


def policy_checks(r, zone):
    versions(r, zone)
    counts = []
    for j, ((a, b, writes, amount, sql), (observed, base, extra)) in enumerate(
        r["checks"]
    ):
        need(a <= b and base > 0 and extra >= 0 and sql >= 0)
        need(writes == int(bool(j)) and amount == 15 * int(bool(j)))
        counts.append([observed, base, extra])
    same([c[0] for c in counts], [5000, 5001, 5000])
    return counts


def frozen():
    def read(p, pin):
        raw = p.read_bytes()
        need(sha256(raw).hexdigest() == pin)
        return json.loads(raw)

    return read(RAW, PIN), read(META, META_PIN), read(FEE, FEE_PIN)


def summarize(data, timing, charges):
    plan = ROOT / "research/catch-renew-firstrelay-native-loss-plan.ko.md"
    need(sha256(plan.read_bytes()).hexdigest() == LOSS_PIN)
    same(data["sources"], lab.pins())
    same(timing["sources"], meta.pins())
    same(charges["sources"], shipping.pins())
    result = []
    policies = {}
    for record, setup, fee, zone in zip(
        data["stores"],
        timing["stores"],
        charges["stores"],
        ("UTC", "Asia/Seoul"),
        strict=True,
    ):
        policies[zone] = policy_checks(fee, zone)
        checks = check_store(record, zone)
        checks.update(
            initialPrefix=prefix(record),
            retime=metadata(setup, zone),
            lossStudy=losses(record),
            policyStudy=losses(record, True),
        )
        result.append(checks)
    same(*result)
    return {
        "scope": "Per shop. Two matching event runs, two metadata and two policy controls. No HTTP transport or human receipts.",
        "orders": 0,
        "perShop": result[0],
        "policyControls": policies,
    }


def check():
    result = summarize(*frozen())
    same(result, json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    entry = check()["perShop"]
    print(
        json.dumps(
            {
                "scores": entry["scores"]["clock"],
                "initialPrefix": entry["initialPrefix"],
                "metadata": entry["retime"]["205"],
            }
        )
    )
