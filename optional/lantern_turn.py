"""Replay coupon edits, restarted readers, reference carts and five screen traces."""

from . import lantern_duet as v
from . import lantern_turn_run as exp
from .lantern_duet import exact, fields, lab, number, ordered, require

NAME = "results/measured/lantern-turn.json"
PIN = "5d1a71a67b1086ce6c2d32abb1fde72a420ba26288e971f81e76825c2e24589c"
MODES = ("targets", "static", "manual", "html", "json")
HOLD = "<p>공개 쿠폰 확인 보류</p>\n"


def load():
    path = lab.ROOT / NAME
    require(v.e.sha(path) == PIN, "Evidence changed")
    doc = lab.read(path)
    require(lab.h.lab.canonical(doc) == path.read_bytes(), "Noncanonical evidence")
    return doc


def setup(doc):
    fields(
        doc,
        "writer versions setup sources pages catalog probe requests guests processes orders rows",
    )
    exact(
        doc["versions"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    require(
        doc["writer"] == "turn"
        and doc["sources"] == exp.sources()
        and number(doc["orders"]) == 0,
        "Source or environment drift",
    )
    state = doc["setup"]
    fields(state, "ids pid tag start finish")
    last = ordered(state, 1)
    ids = state["ids"]
    require(
        len(ids) == 442
        and all(v.e.d.b.valid_id(pid) for pid in ids)
        and ids == sorted(set(ids))
        and number(state["pid"]) == ids[220]
        and number(state["tag"]) > 0,
        "Catalog drift",
    )
    pages = [v.e.d.b.Page(**p) for p in doc["pages"]]
    previous = ids[-1]
    for page, slug in zip(pages, ("ow-public", "ow-return", "ow-copy"), strict=True):
        require(
            v.e.d.b.valid_id(page.page)
            and previous < page.page
            and page
            == v.e.d.b.Page(
                "local",
                page.page,
                slug,
                f"http://offerwatch.invalid/?page_id={page.page}",
            ),
            "Unbound page",
        )
        previous = page.page
    items = [[ids[i - 1], f"TEA-{i}", price] for i, price in v.PRICES.items()]
    catalog = doc["catalog"]
    fields(catalog, "start finish n wire us cpu pairs")
    v.base.request(catalog)
    last = ordered(catalog, last)
    require(
        number(catalog["n"]) == 2
        and catalog["us"] < (last - catalog["start"] + 1) * 1000,
        "Bad projection",
    )
    exact(catalog["pairs"], [item[:2] for item in items[1:]])
    return pages, items, last


def command(log, op, source, last):
    fields(log, "op start finish code mode")
    finish = ordered(log, last)
    require(
        log["op"] == op
        and log["code"] == (None if op == "drop" else source["code"])
        and log["mode"] == ("both" if op == "bind" else None)
        and (op == "drop" or finish < source["end"] * 1000),
        "Wrong control",
    )
    return finish


def read(log, page, source, mode, last, action=None):
    if page.slug == "ow-public":
        return v.read(log, page, source, "html", last)
    fields(log, "cache cpu data finish n path start us wire")
    fields(log["data"], "id slug link status content")
    fields(log["data"]["content"], "protected rendered")
    html, obj = v.published(source, mode)
    body = {"restrict": HOLD, "drop": exp.r.MARKER}.get(action, html)
    finish = v.base.public(log, page, body, last, dynamic=action != "drop")
    require(
        log["us"] < (finish - log["start"] + 1) * 1000
        and finish < source["end"] * 1000,
        "Impossible timing",
    )
    if action == "drop":
        require(log["cache"] is None, "Approval still active")
    elif action != "restrict":
        exact(exp.t.parse(log["data"]["content"]["rendered"][:-1], mode), obj)
    return finish


def create_pair(row, items, rule, seen, last):
    a, b = row["create"], row["before"]
    last = v.audit(a, items, last, "create", *rule, False, seen=seen)
    return v.audit(b, items, last, "expand", *rule, True, original=a)


def safety(row, pages, items, seen, last):
    fields(row, "create before checks")
    last = create_pair(row, items, exp.S2, seen, last)
    for check, op in zip(
        row["checks"], ("bind", "restrict", "restore", "drop"), strict=True
    ):
        fields(check, "command reads")
        last = command(check["command"], op, row["before"], last)
        for log, page, mode in zip(
            check["reads"], pages[1:], ("html", "json"), strict=True
        ):
            last = read(log, page, row["before"], mode, last, op)
    return last


def reference(bills, choices, source, last):
    rank = None
    for i, (bill, basket) in enumerate(zip(bills, choices, strict=True)):
        last = v.guest(bill, source, basket.counts, last)
        if (
            rank is None
            and bill["after"]
            and bill["after"]["totals"][3] <= basket.ceiling
        ):
            rank = i
    return last, rank


def phase(log, row, k, stage, pages, last, previous=None, choice=None):
    kind = row["kind"]
    page = pages[exp.page_index(k)]
    mode = "json" if k == "json" else "html"
    final = stage == "final"
    replay = stage == "repeat"
    race = bool(choice and kind == "race")
    interrupted = kind == "both4" and stage == "quiet" and k not in ("manual", "static")
    fields(
        log,
        "start finish reads carts consent state status candidate"
        + (" revert" if race else ""),
    )
    finish = ordered(log, last)
    last = log["start"]
    status = "unchanged"
    ticks = 4
    if replay:
        status, ticks = previous[3], 0
    elif stage == "enroll":
        status = "enrolled"
    elif interrupted:
        status, ticks = "unverified", 2
    elif final and kind == "withdraw":
        status, ticks = "revoked", 1
    elif choice:
        if kind == "during":
            status, ticks = "revoked", 6
        elif race and k != "manual":
            status, ticks = "changed", 9
        else:
            status, ticks = "ready", 10
    revoked = status == "revoked" and not replay
    exact(log["consent"], [True] * (ticks - int(revoked)) + [False] * int(revoked))
    output = v.candidate(row["after"], choice) if status == "ready" else None
    exact(log["candidate"], output)
    recheck = status in ("ready", "changed")
    io = not replay and not (final and kind == "withdraw")
    require(
        log["status"] == status
        and len(log["reads"]) == int(io) + recheck
        and len(log["carts"]) == int(bool(choice)),
        "Unexpected action",
    )
    source = row["after"] if final and k != "static" else row["before"]
    if io:
        last = read(
            log["reads"][0],
            page,
            source,
            mode,
            last,
            "restrict" if interrupted else None,
        )
    tick_floor = last
    if choice:
        last = v.guest(log["carts"][0], source, choice.counts, last)
    if race:
        last = v.audit(
            log["revert"],
            source["items"],
            last,
            "change",
            *exp.S2,
            True,
            original=source,
        )
    if recheck:
        last = read(
            log["reads"][1],
            page,
            log["revert"] if race and k != "manual" else source,
            mode,
            last,
        )
    require(last <= finish and finish - log["start"] <= 5000, "Reader outside window")
    if replay:
        exact(log["state"], previous)
    else:
        require(finish + 600 <= source["end"] * 1000, "Too late")
        tick = number(log["state"][2])
        terminal = {"ready": "spent", "revoked": "revoked"}.get(status, "closed")
        exact(
            log["state"],
            [
                int(not final),
                exp.STAGES.index(stage),
                tick,
                terminal if final else "active",
            ],
        )
        if final and kind == "withdraw":
            require(tick == previous[2], "Read after withdrawal")
        elif revoked:
            require(
                tick_floor <= tick <= log["carts"][0]["start"],
                "Cart clock after revocation",
            )
        else:
            require(last <= tick <= finish, "Invalid clock")
    return finish


def screens(row, expected, last):
    closed = number(row["closed"])
    require(last <= closed, "Display out of order")
    results = {}
    active = []
    for k in MODES:
        arm = row["arms"][k]
        lane = row["lanes"][k]
        out = arm["candidate"]
        result = v.display(
            lane, last, row["create"]["end"] * 1000, closed, out, out == expected
        )
        if out:
            active.append(lane)
        logs = [row[stage][k] for stage in ("baseline", "quiet", "arms", "repeat")]
        reads = [r for log in logs for r in log["reads"]]
        carts = arm["carts"]
        results[k] = {
            **result,
            "status": arm["status"],
            "candidate": out,
            "carts": len(carts),
            "requests": len(reads) + 2 * len(carts),
            "wire": sum(r["wire"] for r in reads + carts),
        }
    for lane in active:
        require(last <= lane["send"], "Reordered send")
        last = lane["send"]
    for samples in zip(*(lane["samples"] for lane in active), strict=True):
        for at, _ in samples:
            require(last <= at, "Reordered frames")
            last = at
    return closed, results


def trial(pos, row, pages, items, seen, last):
    fields(
        row,
        "kind event order create before bind static start baseline initial interruption quiet updates after truth edit restored arms final lanes closed repeat drop",
    )
    for stage in ("baseline", "quiet", "arms", "lanes", "repeat"):
        fields(row[stage], " ".join(MODES))
    kind, old, new, event, table = exp.CASES[pos]
    order = exp.order_for(pos)
    exact([row["kind"], row["event"], row["order"]], [kind, event, order])
    baskets = exp.choices(table)
    last = create_pair(row, items, old, seen, last)
    before, after = row["before"], row["after"]
    last = command(row["bind"], "bind", before, last)
    last = v.save(row["static"], pages[0], "html", last)
    require(last <= number(row["start"]), "Early reader")
    last = row["start"]
    for k in order:
        last = phase(row["baseline"][k], row, k, "enroll", pages, last)
    last, original = reference(row["initial"], baskets, before, last)
    pause = row["interruption"]
    if kind == "both4":
        require(len(pause) == 2, "Missing interruption")
        last = command(pause[0], "restrict", before, last)
    else:
        exact(pause, [])
    for k in order:
        last = phase(row["quiet"][k], row, k, "quiet", pages, last)
    if pause:
        last = command(pause[1], "restore", before, last)
    updates = list(row["updates"])
    if old[0] != new[0]:
        last = v.audit(
            updates.pop(0), items, last, "change", new[0], old[1], True, original=before
        )
    if old[1] != new[1]:
        last = command(updates.pop(0), "limit", before, last)
    exact(updates, [])
    last = v.audit(after, items, last, "audit", *new, True, original=before)
    last, current = reference(row["truth"], baskets, after, last)
    improved = current is not None and (
        original is None
        if event == "first"
        else original is not None and current < original
    )
    chosen = baskets[current] if improved and kind != "withdraw" else None
    race = kind == "race"
    restored = list(row["restored"])
    for k in order:
        if race and k in ("html", "json"):
            last = v.audit(
                restored.pop(0), items, last, "change", *new, True, original=before
            )
        if k == "manual":
            last = v.save(row["edit"], pages[0], "html", last)
        choice = chosen if k not in ("targets", "static") else None
        last = phase(
            row["arms"][k],
            row,
            k,
            "final",
            pages,
            last,
            row["quiet"][k]["state"],
            choice,
        )
    exact(restored, [])
    if race:
        last, again = reference(
            row["final"], baskets, row["arms"]["json"]["revert"], last
        )
        require(again is None, "Final cart still eligible")
    else:
        exact(row["final"], [])
    expected = (
        v.candidate(after, chosen)
        if chosen and kind not in ("race", "during")
        else None
    )
    require(bool(expected) == (pos < 10), "Unexpected reference outcome")
    last, arms = screens(row, expected, last)
    for k in order:
        last = phase(
            row["repeat"][k], row, k, "repeat", pages, last, row["arms"][k]["state"]
        )
    last = command(row["drop"], "drop", before, last)
    controls = 2 * len(baskets) + len(row["final"])
    return last, {
        "kind": kind,
        "expected": expected,
        "arms": arms,
        "reference": controls,
        "carts": controls + sum(a["carts"] for a in arms.values()),
        "requests": controls * 2 + sum(a["requests"] for a in arms.values()),
    }


def check(doc):
    try:
        pages, items, last = setup(doc)
        seen = set()
        last = safety(doc["probe"], pages, items, seen, last)
        rows = []
        require(len(doc["rows"]) == len(exp.CASES) == 18, "Missing trial")
        for pos, row in enumerate(doc["rows"]):
            last, result = trial(pos, row, pages, items, seen, last)
            rows.append(result)
        require(
            number(doc["guests"]) == sum(r["carts"] for r in rows)
            and number(doc["requests"]) == 11 + sum(r["requests"] for r in rows)
            and number(doc["processes"]) == len(rows) * len(MODES) * 4,
            "Count mismatch",
        )
        return rows
    except (
        TypeError,
        ValueError,
        KeyError,
        IndexError,
        AttributeError,
        OverflowError,
    ) as exc:
        raise RuntimeError("Malformed Turn evidence") from exc


def main():
    doc = load()
    rows = check(doc)
    for k in MODES:
        arms = [r["arms"][k] for r in rows]
        print(
            k,
            "main",
            sum(a["success"] for a in arms[:10]),
            "stale controls",
            sum(a["stale"] for a in arms[10:]),
            "all",
            {
                key: sum(a[key] for a in arms)
                for key in ("carts", "requests", "wire", "different")
            },
        )
    print({k: doc[k] for k in ("guests", "processes", "requests", "orders")})


if __name__ == "__main__":
    main()
