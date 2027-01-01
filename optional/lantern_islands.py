"""Recheck local campaign isolation, return-time choices, guest totals and displays."""

import argparse
from statistics import median

from . import lantern_islands_run as exp
from . import lantern_return as v
from .lantern_board_digest import c, coupons, ordered
from .lantern_islands_run import agent, d, e, lab, r, require

NAME = "results/measured/lantern-islands.json"
PIN = "940ef0ff7bb9d246514c623c7b0eddfc22edac9e72049b6077febedee488ff41"


def load():
    file = lab.ROOT / NAME
    require(e.sha(file) == PIN, "Unexpected campaign evidence")
    doc = lab.read(file)
    require(lab.h.lab.canonical(doc) == file.read_bytes(), "Noncanonical evidence")
    return doc


def public(log, page, expected, last, *, dynamic=True):
    v.request(log)
    require(
        log["n"] == 1
        and page.body("local", log["path"], True, log["data"]) == expected,
        "Page drift",
    )
    if dynamic:
        require(log["cache"] == "private, no-store, max-age=0", "Cache policy changed")
    return ordered(log, last)


def action(log, what, last, *, n=0):
    require(log["action"] == what, "Wrong operation")
    if what == "build":
        require(
            type(log["bytes"]) is int
            and 0 < log["bytes"] < 65536
            and type(log["rows"]) is int
            and log["rows"] == 442 + n,
            "Index scope",
        )
    return ordered(log, last)


def gate(row, ids, bg, paths, n, kind, last, seen):
    static, old, new = paths
    initial = row["initial"]
    item = initial["data"]
    v.request(initial)
    c.same(item, item)
    require(
        item["id"] == ids[220]
        and initial["n"] == 1
        and item["short_description"] == ""
        and initial["path"] == e.shop.s.path([ids[220]]),
        "Lost binding",
    )
    last = ordered(initial, last)
    watch = e.base.watch_for(item, initial["start"], {"kind": kind})
    pair = exp.pair(ids, kind)
    previous = row["previous"]
    prior = previous["rows"][0]
    end = 1000 * prior["end"]
    last = coupons(previous, [pair if kind == "existing" else pair[:1]], last, seen)
    last = v.approval(row["approved"], n, old, last)
    last = action(row["build"], "build", last, n=n)
    before = e.body(ids, exp.fixture_rows(bg, n, previous), None, 1)
    last = public(row["baseline"], new, before, last)
    require(len(d.parse(before).offers) == n, "Incomplete baseline")
    last = v.invoice(row["reference"], kind == "existing", last, end)
    last = coupons(row["current"], [pair], last, seen, prior)
    if kind == "overlap":
        last = coupons(row["overlap"], [[ids[220]]], last, seen, bg["rows"][0])
    else:
        require(row["overlap"] is None, "Changed background")
    if kind in exp.FAULTS:
        require(row["fault"]["case"] == exp.FAULTS[kind][0], "Missing fault")
        last = ordered(row["fault"], last)
    else:
        require(row["fault"] is None, "Extra edit")
    last = v.invoice(row["truth"], kind != "denied", last, end)
    require(row["saved"]["page"] == static.page, "Wrong static page")
    last = action(row["saved"], "static", last)
    expected = exp.oracle(ids, bg, n, kind, row["current"])
    if kind == "unknown":
        require(expected == "", "Unbounded failure")
    else:
        partial = kind in (*exp.FAULTS, "denied")
        require(
            expected.startswith(agent.WARNING) == partial,
            "Missing or wrong scope marker",
        )
        digest = d.parse(expected.removeprefix(agent.WARNING))
        withheld = {"bridge": 9, "overlap": 3, "denied": 2}.get(
            kind, 8 if partial else 0
        )
        require(len(digest.offers) == n - withheld, "Component drift")
        if partial:
            try:
                d.parse(expected)
            except ValueError:
                pass
            else:
                raise RuntimeError("Partial response accepted by legacy reader")
    return watch, before, expected, last


def selection(lane, watch, prior, old, after, key, last, visible):
    at = lane["at"]
    require(type(at) is int and at >= last, "Decision order")
    require(
        lane["choice"] is None or type(lane["choice"]["end"]) is int, "Choice expiry"
    )
    new = visible and at + 600 <= min(prior["end"] * 1000, watch.until)
    expected = {"code": prior["code"], "end": prior["end"]} if new else None
    require(
        lane["choice"] == exp.offer(watch, old, after, key, at) == expected,
        "Wrong selection",
    )
    return at


def confirm(row, modes, watch, last):
    bill = row["quote"]
    prior = row["previous"]["rows"][0]
    end = prior["end"] * 1000
    chosen = any(lane["choice"] for lane in modes)
    if bill:
        require(
            chosen and bill["code"] == prior["code"] and bill["start"] + 600 <= end,
            "Unbound verification",
        )
        last = v.invoice(bill, True, last, end)
    else:
        require(bill is None and (not chosen or last + 600 > end), "Missing cart")
    for lane in modes:
        c.screen(lane, end)
        require(
            all(lane[k] is None or type(lane[k]) is int for k in ("send", "first")),
            "Screen timestamp",
        )
        if lane["send"] is not None:
            require(
                bill
                and lane["choice"]
                and last <= lane["send"]
                and lane["send"] + 600 <= watch.until,
                "Unverified display",
            )
            last = lane["send"]
    times = [last]
    for lane in modes:
        if lane["first"] is not None:
            require(last <= lane["first"], "Unobserved display")
            times.append(lane["first"] + lane["ms"])
    return max(times), 2 if bill else 0


def trial(row, case, ids, bg, paths, last, seen):
    n, kind, reverse = case
    require(
        type(row["n"]) is int
        and row["n"] == n
        and row["kind"] == kind
        and row["reverse"] is reverse,
        "Wrong series",
    )
    watch, before, expected, last = gate(row, ids, bg, paths, n, kind, last, seen)
    logs = row["observed"]
    static, old, new = paths
    require(
        set(logs) == set(exp.ROUTES) and set(row["lanes"]) == set(exp.LANES),
        "Missing arm",
    )
    for key in reversed(exp.ROUTES) if reverse else exp.ROUTES:
        if key == "static":
            last = public(
                logs[key],
                static,
                expected + "\n" if expected else "",
                last,
                dynamic=False,
            )
        elif key == "old":
            last = public(
                logs[key],
                old,
                expected if kind in ("clean", "existing") else r.MARKER,
                last,
            )
        else:
            last = public(logs[key], new, expected or r.MARKER, last)
    lanes = row["lanes"]
    for name in exp.LANES:
        after = r.content(logs["bulk" if name == "plain" else name])
        if name == "static":
            after = after.removesuffix("\n")
        possible = kind in exp.VISIBLE and (name != "old" or kind == "clean")
        last = selection(
            lanes[name],
            watch,
            row["previous"]["rows"][0],
            before,
            after,
            name,
            last,
            possible,
        )
    if kind in ("bridge", "overlap"):
        single = exp.oracle(ids, bg, n, kind, row["current"], skip_only=True)
        require(
            exp.offer(watch, before, single, "bulk", last) is not None,
            "Missing overlap control",
        )
    last, cost = confirm(row, [lanes[k] for k in exp.LANES], watch, last)
    count = 10 + cost
    if kind in exp.FAULTS:
        require(row["repair"]["case"] == exp.FAULTS[kind][1], "Unrepaired store")
        last = ordered(row["repair"], last)
        if kind == "overlap":
            last = coupons(row["reset"], [[ids[0]]], last, seen, bg["rows"][0])
        last = public(
            row["restored"], new, exp.oracle(ids, bg, n, "clean", row["current"]), last
        )
        count += 1
    else:
        require(row["repair"] is None and row["restored"] is None, "Unexpected repair")
    require(kind == "overlap" or row["reset"] is None, "Untracked background reset")
    require(last < row["approved"]["until"] * 1000, "Grant overrun")
    return last, count


def sprint(row, name, ids, bg, paths, last, seen):
    require(name == row["mode"], "Unpaired sprint")
    watch, before, expected, last = gate(row, ids, bg, paths, 151, "clean", last, seen)
    prior = row["previous"]["rows"][0]
    log = row["log"]
    page = paths[exp.ROUTES.index(name)]
    require(1000 <= prior["end"] * 1000 - log["start"] <= 1100, "Missed trial window")
    last = public(
        log,
        page,
        expected + ("\n" if name == "static" else ""),
        last,
        dynamic=name != "static",
    )
    last = selection(row["lane"], watch, prior, before, expected, name, last, True)
    last, cost = confirm(row, [row["lane"]], watch, last)
    require(last < row["approved"]["until"] * 1000, "Grant overrun")
    return last, 7 + cost


def controls(log, ids, bg, paths, last, seen):
    _, old, new = paths
    extra = log["extra"]
    last = coupons(extra, [[ids[0]]], last, seen)
    last = v.approval(log["cfg"], 151, old, last)
    last = public(log["unprepared"], new, r.MARKER, last)
    last = action(log["prepared"], "build", last, n=151)
    last = public(log["full"], new, e.body(ids, bg, extra, 151), last)
    last = action(log["large"], "oversize", last)
    last = public(log["rejected"], new, r.MARKER, last)
    last = action(log["restored"], "restore", last)
    require(
        last < extra["rows"][0]["end"] * 1000 <= log["retired"]["start"],
        "Missing retirement",
    )
    last = public(log["retired"], new, e.body(ids, bg, None, 1), last)
    last = public(log["prior"], old, r.MARKER, last)
    require(log["revoke"]["case"] == "withdraw", "No policy withdrawal")
    last = ordered(log["revoke"], last)
    last = public(log["withdrawn"], new, r.MARKER, last)
    last = action(log["clear"], "clear", last)
    last = v.approval(log["renewed"], 150, old, last)
    return public(log["lost"], new, r.MARKER, last)


def success(lane):
    return not lane["different"] and lane["ms"] >= 500


def check(doc):
    c.base.versions(doc)
    require(
        doc["writer"] == "islands"
        and doc["sources"] == exp.sources()
        and doc["versions"]["timezone"] == "Asia/Seoul",
        "Source drift",
    )
    setup = doc["setup"]
    ids = setup["ids"]
    require(
        len(ids) == 442 and ids == sorted(set(ids)) and ids[220] == setup["pid"],
        "Catalog drift",
    )
    paths = [d.b.Page(**k) for k in doc["pages"]]
    require(ids[-1] < paths[0].page < paths[1].page < paths[2].page, "Unbound pages")
    for page, slug in zip(paths, ("ow-public", "ow-return", "ow-copy"), strict=True):
        require(
            page
            == d.b.Page(
                "local",
                page.page,
                slug,
                f"http://offerwatch.invalid/?page_id={page.page}",
            ),
            "Page origin",
        )
    last = public(doc["off"], paths[2], r.MARKER, setup["finish"], dynamic=False)
    seen = set()
    bg = doc["background"]
    last = coupons(bg, e.allocation(ids, e.sizes()), last, seen)
    count = 3
    for row, case in zip(doc["rows"], exp.cases(), strict=True):
        last, n = trial(row, case, ids, bg, paths, last, seen)
        count += n
    for row, mode in zip(doc["sprints"], exp.SPRINT, strict=True):
        last, n = sprint(row, mode, ids, bg, paths, last, seen)
        count += n
    last = controls(doc["controls"], ids, bg, paths, last, seen)
    require(
        all(t["end"] * 1000 > last for t in bg["rows"])
        and len(seen) == 175
        and type(doc["requests"]) is int
        and doc["requests"] == count + 7,
        "Changed trace",
    )
    return {k: sum(success(row["lanes"][k]) for row in doc["rows"]) for k in exp.LANES}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rerun", action="store_true")
    doc = exp.measure() if parser.parse_args().rerun else load()
    print("verified displays", check(doc))
    for n in (1, 10, 100, 151):
        rows = [row for row in doc["rows"] if row["n"] == n and row["kind"] == "clean"]
        print(
            n,
            "index ms",
            median(r["build"]["finish"] - r["build"]["start"] for r in rows),
            "read us",
            {k: median(r["observed"][k]["us"] for r in rows) for k in exp.ROUTES},
        )
    for row in doc["sprints"]:
        print(row["mode"], row["log"]["us"], row["lane"]["ms"])
    print(doc["requests"], "HTTP", doc["orders"], "orders")


if __name__ == "__main__":
    main()
