"""Reconcile measured public pages, local user scope, actual carts and displayed frames."""

import argparse

from . import lantern_channel as c
from . import lantern_window_race as race
from . import lantern_window_run as m
from .lantern_window_run import lab, require, sha, w

PINS = {
    "early": "32af964728eebef2d7fba373a4cde0b5b33b0e69c6183ef4bccd9b7f19962ed5",
    "late": "21b1c09a2ae923511fa86b059922a25ec6ebc70e9958b734892a870daff6fd47",
    "first": "489c9a6e2d8b7cb1e0c14a3bec453c19e99c378f6c6f98c809fabdfa51fcd83d",
    "last": "513677d9cb835a1b231477f0c92f80597c70a98f7e6fc7ab84569b28c8c07afa",
    "race": "0f74e216d62a1f83d1ed474f152185d3631b291dd2b280f4852d5007147afcab",
}


def load(group):
    f = lab.ROOT / f"results/measured/lantern-window-{group}.json"
    require(group in PINS and sha(f) == PINS[group], "Unknown store record")
    doc = lab.read(f)
    require(lab.h.lab.canonical(doc) == f.read_bytes(), "Non-canonical data")
    return doc


def page_ids(row, mode, ids, p):
    target = row["initial"]["id"]
    tagged = [i for i in ids if i != target]
    if "shift" in row:
        if p == 0:
            return ids[:100], 190
        start = row["shift"]
        latest = ids[start : start + 190]
        offsets = {"page": 100, "overlap": 99, "tail": 90}
        if mode == "reverse":
            return latest[::-1][:100], 190
        return latest[offsets[mode] :], 190
    size = row["size"]
    if mode in ("tag", "tagged"):
        found = sorted([target] + tagged[: size - 1]) if size else tagged[:9]
    elif mode == "block":
        found = [i for i in ids if i in w.numbers(target)]
    elif mode == "one":
        found = [target]
    elif mode == "search":
        found = []
    elif mode == "recent":
        # The tiebreak order is not inferred from second-resolution timestamps.
        return None, len(ids)
    else:
        found = ids
    return found[100 * p : 100 * (p + 1)], len(found)


def verify_read(row, mode, ids, log, p):
    initial = row["initial"]
    pid = initial["id"]
    observed = log["ids"]
    expected, n = page_ids(row, mode, ids, p)
    prior = row["registration"]["start"]
    if "shift" in row:
        addr = race.tail.path(prior, n, mode) if p else w.route("tag", prior, pid)
    else:
        addr = w.route(mode, prior, pid, p + 1)
    require(
        log["path"] == addr and log["n"] == len(observed) == min(100, n)
        if expected is None
        else log["path"] == addr and log["n"] == len(observed) and observed == expected,
        "Product page mismatch",
    )
    require(
        log["total"] == n
        and len(set(observed)) == log["n"]
        and set(observed) <= set(ids),
        "Page coverage",
    )
    item = log["target"]
    require((item is not None) == (pid in observed), "False target")
    if item:
        c.same(initial, item)
        info = m.b.parse(m.fragment(w.footer(item["short_description"])), lab.SKU)
        require(
            info.selected == row["seller"]["code"] and info.end == row["seller"]["end"],
            "Coupon binding",
        )
    return item


def check_case(row, ids, case, group, j, size, early):
    boundary = group == "race"
    seller = row["seller"]
    pid = row["initial"]["id"]
    reg = row["registration"]
    changes = row["edits"]
    end = seller["end"] * 1000
    c.public(seller, case, c.ZONES["seoul"])
    c.same(row["initial"], row["initial"])
    c.request(reg)
    require(
        row["case"] == case["id"]
        and row["initial"]["short_description"] == ""
        and reg["n"] == 1
        and reg["finish"] <= min(changes["start"], seller["issued"])
        and changes["start"] <= changes["finish"]
        and changes["updated"] == len(ids) - 1,
        "Registration or publication",
    )
    if boundary:
        require(
            row["shift"] == race.SHIFTS[j]
            and changes["tagged"] == 189
            and changes["finish"] <= seller["issued"],
            "Tag turnover",
        )
        policies = race.tail.POLICIES
    else:
        require(
            row["size"] == size
            and row["early"] is early
            and row["reset"]["listed"] is bool(size)
            and changes["tagged"] == (size - 1 if size else 9),
            "Membership",
        )
        require(
            seller["saved"] <= changes["start"]
            if early
            else changes["finish"] <= seller["issued"],
            "Update order",
        )
        policies = w.MODES
    c.base.bill(row["truth"], lab.TARGET, max(changes["finish"], seller["saved"]), end)
    previous = row["truth"]["finish"]
    logs = row["reads"]
    require(len({q["path"] for q in logs}) == len(logs), "Unexpected repetition")
    for q in logs:
        c.request(q)
        require(q["start"] >= previous, "Out of order")
        previous = q["finish"]
    if boundary:
        require(
            logs[0]["finish"] <= row["swapped"] <= logs[1]["start"] and len(logs) == 5,
            "Swap position",
        )
    quote = row["quote"]
    if quote:
        require(quote["code"] == seller["code"], "Unexpected quote code")
        c.base.bill(quote, lab.TARGET, previous, end)
    used = set()
    require(set(row["lanes"]) == set(policies), "Missing arm")
    any_choice = False
    for name, lane in row["lanes"].items():
        indexes = lane["reads"]
        limit = 2 if boundary else 5 if name in ("pages", "tagged") else 1
        require(0 < len(indexes) <= limit, "Read budget exceeded")
        target = None
        for p, i in enumerate(indexes):
            require(type(i) is int and 0 <= i < len(logs) and not target, "Extra read")
            used.add(i)
            record = logs[i]
            target = verify_read(row, name, ids, record, p)
            require(lane["at"] >= record["finish"], "Premature decision")
        expected_state = (
            "found"
            if target
            else (
                "partial"
                if not boundary and record["total"] > len(indexes) * 100
                else "unseen"
            )
        )
        require(
            lane["state"] == expected_state
            and (expected_state != "partial" or len(indexes) == limit),
            "Wrong miss classification",
        )
        choice = (
            {"code": seller["code"], "end": seller["end"]}
            if target and lane["at"] < end
            else None
        )
        require(lane["choice"] == choice, "Code drift")
        any_choice |= bool(choice)
        if lane["send"] is not None:
            require(
                choice
                and quote
                and quote["start"] >= lane["at"]
                and quote["finish"] <= lane["send"],
                "No cart before display",
            )
        c.screen(lane, end)
    require(
        used == set(range(len(logs))) and (not quote or any_choice) and pid in ids,
        "Unbound requests",
    )
    return 3 + len(logs) + 2 * int(bool(quote))


def check(group, doc):
    c.base.versions(doc)
    boundary = group == "race"
    setup = doc["setup"]
    ids = setup["ids"]
    require(
        doc["group"] == group
        and doc["sources"] == (race if boundary else m).sources()
        and doc["versions"]["timezone"] == "Asia/Seoul",
        "Source drift",
    )
    require(
        len(ids) == (201 if boundary else 442)
        and ids == sorted(set(ids))
        and setup["pid"] == ids[(101 if boundary else m.RANK[group]) - 1],
        "Target rank",
    )
    rows = doc["rows"]
    require(len({r["seller"]["code"] for r in rows}) == len(rows) == 6, "Repeated code")
    count = 2
    for j, (row, (case, size, early)) in enumerate(
        zip(rows, m.events("early" if boundary else group), strict=True)
    ):
        require(row["initial"]["id"] == setup["pid"], "Unexpected target")
        count += check_case(row, ids, case, group, j, size, early)
    require(doc["requests"] == count, "Missing HTTP")
    return totals(rows)


def totals(rows):
    out = {}
    for key in rows[0]["lanes"]:
        reads = [r["reads"][i] for r in rows for i in r["lanes"][key]["reads"]]
        out[key] = {
            "success": sum(r["lanes"][key]["ms"] >= 500 for r in rows),
            "unknown": sum(r["lanes"][key]["different"] for r in rows),
            "reads": len(reads),
            "rows": sum(q["n"] for q in reads),
            "bytes": sum(q["wire"] for q in reads),
        }
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rerun", choices=PINS)
    key = p.parse_args().rerun
    if key:
        print(check(key, race.measure() if key == "race" else m.measure(key)))
        return
    rows = []
    for k in m.RANK:
        measurements = load(k)
        check(k, measurements)
        rows.extend(measurements["rows"])
    print("442 products", totals(rows))
    print("page movement", check("race", load("race")))


if __name__ == "__main__":
    main()
