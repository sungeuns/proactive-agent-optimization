"""Reconcile paired coupon publications, public reads, carts and screen intervals.

Guest receipts and recognized screen intervals are summaries produced by the
pinned runner. This replay checks those summaries without retaining customer
addresses, cart bodies, display frames or credentials.
"""

import argparse
import hashlib

from tools import lantern_board as board

from . import lantern_board_run as m
from . import lantern_channel as c
from .lantern_board_shop import lab, require, s

PINS = {
    "woo": "3d8ccc6244fec3a132d749ccdaa43ca152986d9e398213703692b64a59ec8d30",
    "post": "aab12834309aea620c24042f30b4554905d0d49e2c9b5a631f4f7f7e66949ba7",
}
canonical = lab.h.lab.canonical


def load(writer):
    require(writer in PINS, "Unknown publisher")
    file = lab.ROOT / f"results/measured/lantern-board-{writer}.json"
    require(m.sha(file) == PINS[writer], "Changed store record")
    doc = lab.read(file)
    require(canonical(doc) == file.read_bytes(), "Noncanonical evidence")
    return doc


def _numbers(*values):
    require(all(type(i) is int and i > 0 for i in values), "Invalid measurement")


def _read(log, key, page, item, previous):
    c.request(log)
    _numbers(*(log[k] for k in ("n", "start", "finish", "wire", "us", "cpu")))
    path = page.path() if key == "page" else s.path([item["id"]])
    require(
        log["path"] == path
        and log["n"] == 1
        and previous <= log["start"]
        and log["us"] <= (log["finish"] - log["start"] + 1) * 1000,
        "Read order, route or elapsed time",
    )
    html = m.content(key, page, item, log)
    if key == "item":
        c.same(item, log["data"])
    return html, log["finish"]


def _write(edit, count, previous, when):
    ready, start, commits = edit["ready"], edit["start"], edit["commits"]
    _numbers(ready, start, edit["sql"], edit["us"], *commits)
    require(
        previous <= ready <= start
        and when - ready <= 2000
        and start >= when
        and len(commits) == count
        and commits == sorted(commits)
        and start <= commits[0]
        and abs((commits[-1] - start) * 1000 - edit["us"]) <= 2000,
        "Publisher schedule, save count or elapsed time",
    )
    return commits[-1]


def _boards(issue, ids, case):
    pid = ids[220]
    targets = sorted([x for x in ids if x != pid][: case["n"] - 1] + [pid])
    require(issue["targets"] == targets, "Coupon applicability")
    catalog = {
        x: lab.SKU if x == pid else f"TEA-{j}" for j, x in enumerate(ids, start=1)
    }
    members = tuple(
        (x, catalog[x]) for x in targets if x != pid or case["kind"] != "omit"
    )
    return {
        key: {
            marked: board.Board(issue["code"], issue["end"], items, marked).render(
                public=True
            )
            + ("\n" if key == "page" else "")
            for marked in (False, True)
        }
        for key, items in (("page", members), ("item", ((pid, lab.SKU),)))
    }


def _look(row, watch, source, item, expected):
    case, issued = row["case"], row["issue"]
    lanes, reads = row["lanes"], row["reads"]
    allowed = case["kind"] != "revoked"
    order = ("item", "page") if case["first"] == "item" else ("page", "item")
    require(set(lanes) == set(m.LANES), "Missing decision")
    require(set(reads) == (set(order) if allowed else set()), "Lookup budget")
    last = row["when"] + case["delay"]
    for key in order:
        html = ""
        if allowed:
            log = reads[key]
            html, last = _read(log, key, source, item, last)
            edit = row["edits"]["items" if key == "item" else "page"]
            pos = case["pos"] if key == "item" else 0
            # The database write can be visible before save() returns.
            earliest = edit["commits"][pos - 1] if pos else edit["start"]
            if html:
                require(
                    last >= earliest
                    and m.forms(html) == expected[key]
                    and html == expected[key][case["marked"]],
                    "Unrelated or premature announcement",
                )
            else:
                require(log["start"] <= edit["commits"][pos], "Lost completed save")
        for marked, raw in m.forms(html).items():
            lane = lanes[key + ("-marked" if marked else "-plain")]
            at = lane["at"]
            _numbers(at)
            require(at >= last, "Read order or premature choice")
            match = bool(html) and (key == "item" or case["kind"] != "omit")
            choice = None
            if match and at + 600 <= min(watch.until, issued["end"] * 1000):
                choice = {"code": issued["code"], "end": issued["end"]}
            actual = board.find(watch, raw, at, marked=marked, permitted=allowed)
            require(lane["choice"] == actual == choice, "Code, scope or expiry drift")
            last = at
    return last, [lanes[k + suffix] for k in order for suffix in ("-plain", "-marked")]


def _bill(record, target, start, end):
    _numbers(record["start"], record["finish"])
    c.base.bill(record, target, start, end)
    return record["finish"]


def _screens(row, target, last, ordered, end):
    quote = row["quote"]
    after = row["after"]["item"]["start"]
    active = any(lane["choice"] is not None for lane in ordered)
    if quote is not None:
        require(
            active
            and quote["code"] == row["issue"]["code"]
            and quote["start"] + 600 <= end,
            "Unbound or late guest quote",
        )
        last = _bill(quote, target, last, end)
    else:
        require(not active or after + 600 > end, "Missing guest quote")
    eligible = quote is not None and target == lab.TARGET
    for lane in ordered:
        c.screen(lane, end)
        if lane["send"] is not None:
            _numbers(lane["send"])
            require(
                eligible and lane["choice"] is not None and last <= lane["send"],
                "Display without an eligible coupon and checked cart",
            )
            last = lane["send"]
        elif eligible and lane["choice"] is not None:
            # Sends are attempted in lane order until the shared deadline.
            require(after + 600 > end, "Unexplained missing send")
            eligible = False
    for lane in ordered:
        if lane["first"] is not None:
            _numbers(lane["first"], lane["ms"])
            require(
                last <= lane["first"] and lane["first"] + lane["ms"] <= after,
                "Screen interval outside observation",
            )
    return last


def _trial(row, case, ids, page, previous):
    require(canonical(row["case"]) == canonical(case), "Assignment drift")
    origin, after, edits = row["initial"], row["after"], row["edits"]
    require(
        set(origin) == set(after) == {"page", "item"}
        and set(edits) == {"page", "items"}
        and board.Page(**row["source"]) == page,
        "Unpaired store or publication",
    )
    item = origin["item"]["data"]
    require(
        item["id"] == ids[220]
        and item["permalink"] == "http://offerwatch.invalid/?product=item-221",
        "Registration target",
    )
    for key in ("item", "page"):
        html, previous = _read(origin[key], key, page, item, previous)
        require(html == "", "Nonempty baseline")
    watch = m.watch_for(item, origin["item"]["start"], case)
    kind = case["kind"]
    require(
        watch.country == ("JP" if kind == "shipping" else "KR")
        and watch.ceiling == 94200,
        "Destination or ceiling drift",
    )
    issue = row["issue"]
    end = issue["end"] * 1000
    _numbers(issue["start"], issue["issued"], issue["end"], row["when"])
    require(
        previous <= issue["start"] <= issue["issued"] < end < watch.until
        and issue["end"] == issue["start"] // 1000 + case["life"],
        "Coupon issued before registration or expiry mismatch",
    )
    expected = _boards(issue, ids, case)
    target = {"shipping": 109200, "denied": None}.get(kind, 94200)
    reference = _bill(row["truth"], target, issue["issued"], end)
    when = row["when"]
    require(when >= reference + 500, "Insufficient publisher lead time")
    item_done = _write(edits["items"], case["n"], reference, when)
    page_done = _write(edits["page"], 1, reference, when)
    last, ordered = _look(row, watch, page, item, expected)
    displayed = _screens(row, target, last, ordered, end)
    previous = max(displayed, item_done, page_done)
    for key in ("item", "page"):
        html, previous = _read(after[key], key, page, item, previous)
        require(html == expected[key][case["marked"]], "Saved body or target drift")
    saved = _write(row["alternate"], 1, previous, 0)
    alternate, finish = _read(row["opposite"], "page", page, item, saved)
    require(
        alternate == expected["page"][not case["marked"]]
        and m.forms(alternate) == expected["page"],
        "Alternate save changed the visible coupon or membership",
    )
    # Initial pair, reference cart (GET + batch), public lookups, optional
    # shared guest cart (GET + batch), post-save pair and alternate page.
    count = 2 + 2 + len(row["reads"]) + 2 * int(row["quote"] is not None) + 2 + 1
    return finish, count


def validate(writer, doc):
    """Recompute the study constraints, including for a new local rerun."""
    c.base.versions(doc)
    require(
        writer in m.WRITERS
        and doc["writer"] == writer
        and doc["sources"] == m.sources()
        and doc["versions"]["timezone"] == "Asia/Seoul"
        and doc["versions"]["db_schema"] == "11.4.1",
        "Unexpected writer, software or source",
    )
    setup, rows = doc["setup"], doc["rows"]
    ids = setup["ids"]
    _numbers(setup["start"], setup["finish"], doc["requests"])
    require(
        setup["start"] <= setup["finish"]
        and len(ids) == 442
        and all(map(board.valid_id, ids))
        and ids == sorted(set(ids))
        and setup["pid"] == ids[220],
        "Changed catalog",
    )
    require(
        len({r["issue"]["code"] for r in rows})
        == len(rows)
        == (19 if writer == "woo" else 15),
        "Reused coupon or unexpected row count",
    )
    page = board.Page(**rows[0]["source"])
    require(
        page.page > ids[-1]
        and page.merchant == "local"
        and page.slug == "ow-public"
        and page.link == f"http://offerwatch.invalid/?page_id={page.page}",
        "Unexpected page",
    )
    count = 2  # Independent warm-up guest GET and batch.
    previous = setup["finish"]
    for row, case in zip(rows, m.cases(writer), strict=True):
        previous, spent = _trial(row, case, ids, page, previous)
        count += spent
    require(doc["requests"] == count, "HTTP count mismatch")
    return totals(rows)


def check(writer, doc):
    """Also enforce the exact stored evidence, including unprojected counters."""
    summary = validate(writer, doc)
    require(
        hashlib.sha256(canonical(doc)).hexdigest() == PINS[writer], "Changed evidence"
    )
    return summary


def totals(rows):
    """Per-lane projections. The actual shared HTTP cost is doc['requests']."""
    rows = tuple(rows)
    out = {}
    for name in m.LANES:
        key = name.split("-")[0]
        lanes = [row["lanes"][name] for row in rows]
        logs = [row["reads"][key] for row in rows if key in row["reads"]]
        edits = [row["edits"]["items" if key == "item" else "page"] for row in rows]
        carts = [r["quote"] for r in rows if r["quote"] and r["lanes"][name]["choice"]]
        out[name] = {
            "trials": len(lanes),
            "success": sum(lane["ms"] >= 500 for lane in lanes),
            "unknown": sum(lane["different"] for lane in lanes),
            "choices": sum(lane["choice"] is not None for lane in lanes),
            "sends": sum(lane["send"] is not None for lane in lanes),
            "reads": len(logs),
            "bytes": sum(log["wire"] for log in logs),
            "carts": len(carts),
            "cartBytes": sum(cart["wire"] for cart in carts),
            "saves": sum(len(e["commits"]) for e in edits),
            "sql": sum(e["sql"] for e in edits),
            "writeUs": sum(e["us"] for e in edits),
        }
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rerun", choices=m.WRITERS)
    selected = parser.parse_args().rerun
    for writer in (selected,) if selected else m.WRITERS:
        doc = m.measure(writer) if selected else load(writer)
        (validate if selected else check)(writer, doc)
        print(writer, "HTTP", doc["requests"], "orders", doc["orders"])
        for group in (4, 12, "omit", "denied", "shipping", "revoked"):
            rows = [
                r
                for r in doc["rows"]
                if (
                    r["case"]["life"]
                    if r["case"]["kind"] == "sale"
                    else r["case"]["kind"]
                )
                == group
            ]
            if rows:
                print(writer, group, totals(rows))


if __name__ == "__main__":
    main()
