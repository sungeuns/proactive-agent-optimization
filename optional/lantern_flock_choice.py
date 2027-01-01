"""Offline evidence replay for a single requested alternative in a private shop.

The archive contains measured display intervals, not raw pixels. The pinned
runner did the pixel calibration and checked independent guest tokens in memory.
"""

from . import lantern_flock as base
from . import lantern_flock_choice_run as exp
from .lantern_flock import e, fields, guest, lab, number, ordered, require

NAME = "results/measured/lantern-flock-choice.json"
PIN = "118c30f8481ebc42a1db08de294879aa35f470a5e74b709134ef800cd42d1f98"


def load():
    path = lab.ROOT / NAME
    require(e.sha(path) == PIN, "Unexpected ranked-choice evidence")
    data = lab.read(path)
    require(lab.h.lab.canonical(data) == path.read_bytes(), "Noncanonical evidence")
    return data


def setup(doc):
    fields(
        doc, "writer versions setup pages catalog sources requests guests orders rows"
    )
    base.c.base.versions(doc)
    require(
        doc["writer"] == "flock-choice"
        and doc["sources"] == exp.sources()
        and number(doc["orders"]) == 0
        and doc["versions"]
        == {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
        "Shop or source mismatch",
    )
    setup = doc["setup"]
    fields(setup, "ids pid tag start finish")
    last = ordered(setup, 1)
    ids = setup["ids"]
    require(
        len(ids) == 442
        and all(e.d.b.valid_id(i) for i in ids)
        and ids == sorted(set(ids))
        and ids[220] == number(setup["pid"])
        and number(setup["tag"]) > 0,
        "Catalog mismatch",
    )
    pages = [e.d.b.Page(**p) for p in doc["pages"]]
    highest = ids[-1]
    for page, slug in zip(pages, ("ow-public", "ow-return", "ow-copy"), strict=True):
        require(
            e.d.b.valid_id(page.page)
            and highest < page.page
            and page
            == e.d.b.Page(
                "local",
                page.page,
                slug,
                f"http://offerwatch.invalid/?page_id={page.page}",
            ),
            "Unexpected page binding",
        )
        highest = page.page
    catalog = doc["catalog"]
    fields(catalog, "start finish n wire us cpu pairs")
    base.request(catalog)
    pairs = [[ids[i], f"TEA-{i + 1}"] for i in range(50, 150)]
    require(
        catalog["n"] == 100
        and catalog["pairs"] == pairs
        and all(type(pid) is int for pid, _ in catalog["pairs"])
        and catalog["us"] < (catalog["finish"] - catalog["start"] + 1) * 1000,
        "Invalid product projection",
    )
    return ids, pairs, pages, ordered(catalog, last)


def read(log, page, ids, snapshot, mode, last):
    # Reconstruct the exact expected content, including WordPress's final
    # newline only on the two static pages. No normalization of unrelated HTML.
    marked = e.body(ids, snapshot, None, 1)
    html = marked.replace(" data-ow-code", "") if mode == "plain" else marked
    if mode == "live":
        return base.page_read(log, page, html, last)
    fields(log, "cache cpu data finish n path start us wire")
    fields(log["data"], "id slug link status content")
    fields(log["data"]["content"], "protected rendered")
    finish = base.public(log, page, html + "\n", last, dynamic=False)
    require(
        log["cache"] is None and log["us"] < (finish - log["start"] + 1) * 1000,
        "Unexpected static response",
    )
    return finish


def save(log, page, mode, last):
    if mode == "live":
        require(log is None, "Unexpected dynamic publication")
        return last
    fields(log, "action page start finish")
    require(number(log["page"]) == page.page, "Wrong static destination")
    return base.action(log, "static", last)


def decision(kind, pairs, before, after):
    """Derive the first qualifying change independently of the reported winner.

    Retain a qualifying product outside the cart budget as a missed opportunity.
    Exclude withdrawn grants from the denominator even if a guest cart qualifies.
    """
    order = pairs if kind == "reverse" else pairs[::-1]
    new = set(after) - set(before)
    low = {"cap": 1, "skip": 2}.get(kind, 0)
    budget = 3 if kind == "skip" else 1
    latest = [
        (pair, 94199 if rank < low else 94200)
        for rank, pair in enumerate(order)
        if pair[0] in new
    ]
    winner = next((pair for pair, ceiling in latest if 94200 <= ceiling), None)
    if kind == "withdraw":
        return None, [], "revoked", "revoked"
    if kind == "during":
        return None, [latest[0][0]], "revoked", "revoked"
    attempts = []
    for pair, ceiling in latest[:budget]:
        attempts.append(pair)
        if 94200 <= ceiling:
            return winner, attempts, "ready", "spent"
    if len(attempts) == budget:
        return winner, attempts, "exhausted", "exhausted"
    return winner, attempts, "no_candidate", "active"


def arm(log, mode, kind, page, ids, current, plan, last):
    fields(
        log, "candidate carts closed finish reads repeat save start state status used"
    )
    winner, attempts, status, state = plan
    offer = current["rows"][0]
    end = offer["end"] * 1000
    last = save(log["save"], page, mode, last)
    finish = ordered(log, last)
    last = log["start"]
    reads = log["reads"]
    require(
        type(reads) is list
        and type(log["carts"]) is list
        and len(reads) == int(kind != "withdraw"),
        "Invalid request history",
    )
    if reads:
        last = read(reads[0], page, ids, current, mode, last)
    for bill, pair in zip(log["carts"], attempts, strict=True):
        last = guest(bill, pair, offer, last)
    candidate = log["candidate"]
    if status == "ready":
        require(
            attempts[-1] == winner
            and candidate
            == {
                "sku": winner[1],
                "coupon": offer["code"],
                "krw": 94200,
                "until": end,
            }
            and type(candidate["krw"]) is int
            and type(candidate["until"]) is int,
            "Unverified alternative",
        )
    else:
        require(candidate is None, "Unauthorized handoff")
    closed = number(log["closed"])
    require(
        last <= finish <= closed < end
        and finish - log["start"] <= 5000
        and log["status"] == status
        and log["state"] == state
        and number(log["used"]) == len(attempts)
        and log["repeat"] == (None if state == "active" else [state, None]),
        "Grant, budget, timing or repeated handoff",
    )
    return closed, {
        "status": status,
        "ready": status == "ready",
        "carts": len(attempts),
        "requests": len(reads) + 2 * len(attempts),
        "wire": sum(record["wire"] for record in [*reads, *log["carts"]]),
        "elapsed": finish - log["start"],
    }


def displays(row, modes, end, last):
    # The fixture presents the three candidates only after all reads and
    # guest checks are finished. Dispatch order is independent of read order.
    closed = number(row["closed"])
    require(last <= closed < row["approved"]["until"] * 1000, "Trial order")
    for mode in exp.MODES:
        lane = row["lanes"][mode]
        fields(lane, "different first ms send")
        base.c.screen(lane, end)
        score = modes[mode]
        require(
            (lane["send"] is not None) == score["ready"], "Phantom or missing display"
        )
        if score["ready"]:
            require(last <= number(lane["send"]) <= end - 600, "Early or late dispatch")
            last = lane["send"]
        score.update(
            success=lane["ms"] >= 500,
            different=lane["different"],
            ms=lane["ms"],
        )
    for lane in row["lanes"].values():
        if lane["first"] is not None:
            first = number(lane["first"])
            require(
                last <= first
                and first + lane["ms"] <= closed
                and 0 < lane["ms"] <= 690,
                "Unobserved display interval",
            )
    return closed


def trial(row, kind, ids, pairs, pages, seen, last):
    fields(
        row,
        "kind order initial approved build start baseline reference current truth arms lanes closed",
    )
    order = exp.MODES if exp.KINDS.index(kind) % 2 == 0 else exp.MODES[::-1]
    require(row["kind"] == kind and row["order"] == list(order), "Wrong paired order")
    for k in ("baseline", "arms", "lanes"):
        fields(row[k], "plain marked live")
    before, after = exp.scope(kind, ids)
    plan = decision(kind, pairs, before, after)
    winner = plan[0]
    sku = winner[1] if winner else None
    require((kind in exp.POSITIVE) == bool(winner), "Opportunity drift")
    target = winner or pairs[-1]
    require(target == pairs[(exp.expected(kind) or 150) - 51], "Wrong reference rank")
    last = base.coupon_edit(row["initial"], [before], last, seen)
    offer = row["initial"]["rows"][0]
    fields(row["approved"], "approved finish page start until")
    last = base.approval(row["approved"], 1, pages[1], last)
    fields(row["build"], "action bytes finish rows start")
    last = base.action(row["build"], "build", last, n=1)
    start = number(row["start"])
    end = offer["end"] * 1000
    require(last <= start < end < start + 60000, "Unexpected coupon or watch deadline")
    last = start
    targets = {"plain": pages[0], "marked": pages[0], "live": pages[2]}
    for mode in order:
        log = row["baseline"][mode]
        fields(log, "closed reads save")
        page = targets[mode]
        last = save(log["save"], page, mode, last)
        (response,) = log["reads"]
        last = read(response, page, ids, row["initial"], mode, last)
        require(last <= number(log["closed"]) < end, "Registration order")
        last = log["closed"]
    last = guest(
        row["reference"], target, offer, last, excluded=target[0] not in before
    )
    last = base.coupon_edit(row["current"], [after], last, seen, offer)
    last = guest(row["truth"], target, offer, last, excluded=target[0] not in after)
    modes = {}
    for mode in order:
        last, modes[mode] = arm(
            row["arms"][mode],
            mode,
            kind,
            targets[mode],
            ids,
            row["current"],
            plan,
            last,
        )
    last = displays(row, modes, end, last)
    return last, {
        "kind": kind,
        "expected": sku,
        "modes": modes,
        "guests": 2 + sum(s["carts"] for s in modes.values()),
        "requests": 3 + 4 + sum(s["requests"] for s in modes.values()),
    }


def check(doc):
    """Return ten matched results. Per-mode costs exclude enrollment and controls."""
    try:
        ids, pairs, pages, last = setup(doc)
        seen = set()
        runs = []
        for row, kind in zip(doc["rows"], exp.KINDS, strict=True):
            last, score = trial(row, kind, ids, pairs, pages, seen, last)
            runs.append(score)
        # Two warm-up requests and the initial catalog preceded the trials.
        require(
            len(seen) == len(exp.KINDS)
            and number(doc["guests"]) == sum(r["guests"] for r in runs)
            and number(doc["requests"]) == 3 + sum(r["requests"] for r in runs),
            "Guest or request mismatch",
        )
        return runs
    except (
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        IndexError,
        OverflowError,
    ) as exc:
        raise RuntimeError("Malformed ranked-choice evidence") from exc


def main():
    doc = load()
    runs = check(doc)
    for result in runs:
        print(
            result["kind"],
            result["expected"],
            {
                mode: (s["status"], s["carts"], s["ms"], s["different"])
                for mode, s in result["modes"].items()
            },
        )
    for mode in exp.MODES:
        scores = [r["modes"][mode] for r in runs if r["expected"]]
        print(
            mode,
            "success",
            sum(s["success"] for s in scores),
            "/",
            len(scores),
            "lanes with other pixel samples",
            sum(s["different"] for s in scores),
        )
    print(
        doc["guests"],
        "distinct guests",
        doc["requests"],
        "HTTP",
        doc["orders"],
        "orders",
    )


if __name__ == "__main__":
    main()
