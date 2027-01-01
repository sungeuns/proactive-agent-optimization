"""Reconcile the pinned 20-product selection trial without starting a shop.

The reader logs one common body per phase. The measurement runner checks each
response for equality before discarding the redundant copies and guest tokens.
Candidates are selections, with no observations of desktop delivery here.
"""

from itertools import permutations

from . import lantern_blend_scale_run as exp
from . import lantern_duet as v
from .lantern_duet import exact, fields, lab, number, ordered, require

NAME = "results/measured/lantern-blend-scale.json"
PIN = "96b87f32c00d2308d7c75555b268defcea2284ce40b65b2dea716844998b9e42"
MODES = ("pairs", "primary", "all", "linear")
SKU = tuple(range(51, 71))
RANKED = tuple(permutations(SKU[::-1], 2))
BUDGET = 297700
# Archive cross-checks. Compressed messages and headers are not retained,
# so the byte counters cannot be reconstructed from the HTML alone.
CATALOG_BYTES = 1435
PAGE_BYTES = {2: 1342, 0: 1331}
REFERENCE_BYTES = (1952686, 0, 1953243)
QUOTE_BYTES = {"pairs": 5142, "primary": 5142, "all": 5140, "linear": 5143}


def load():
    path = lab.ROOT / NAME
    require(v.e.sha(path) == PIN, "Changed Blend trial")
    doc = lab.read(path)
    require(lab.h.lab.canonical(doc) == path.read_bytes(), "Noncanonical evidence")
    return doc


def control(log, op, last):
    fields(log, "op start finish")
    require(log["op"] == op, "Unexpected control")
    return ordered(log, last)


def setup(doc):
    fields(
        doc,
        "writer setup versions pages catalog vary create stages drop requests guests orders sources",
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
        doc["writer"] == "blend-scale"
        and number(doc["orders"]) == 0
        and doc["sources"] == exp.sources()
        and exp.MODES == MODES
        and exp.BUDGET == BUDGET
        and exp.s.CATALOG == SKU
        and exp.s.DESC == SKU[::-1],
        "Unexpected fixture or sources",
    )
    state = doc["setup"]
    fields(state, "start finish ids pid tag")
    last = ordered(state, 1)
    ids = state["ids"]
    require(
        len(ids) == 442
        and all(v.e.d.b.valid_id(i) for i in ids)
        and ids == sorted(set(ids))
        and number(state["pid"]) == ids[220]
        and number(state["tag"]) > 0,
        "Unbound catalog",
    )
    previous = ids[-1]
    pages = []
    for raw, slug in zip(
        doc["pages"], ("ow-public", "ow-return", "ow-copy"), strict=True
    ):
        page = v.e.d.b.Page(**raw)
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
            "Wrong page",
        )
        previous = page.page
        pages.append(page)
    last = control(doc["vary"], "vary", last)
    items = [[ids[i - 1], f"TEA-{i}", 104200 + (i - 51) * 100] for i in SKU]
    log = doc["catalog"]
    fields(log, "start finish n us cpu wire pairs")
    last = ordered(log, last)
    v.base.request(log)
    require(
        number(log["n"]) == 20
        and log["wire"] == CATALOG_BYTES
        and log["us"] < (last - log["start"] + 1) * 1000,
        "Wrong catalog read",
    )
    exact(log["pairs"], [item[:2] for item in items])
    return pages[1], items, last


def coupon(log, items, last, op, limit, original=None):
    fields(log, "op start finish scope limit items code discount end members")
    finish = ordered(log, last)
    end = number(log["end"])
    exact(log["items"], items)
    exact(log["members"], [row[0] for row in items])
    require(
        log["op"] == op
        and log["scope"] == "pool"
        and number(log["limit"]) == limit
        and number(log["discount"]) == 5000
        and exp.d.run.notice.CODE.fullmatch(log["code"])
        and finish < end * 1000,
        "Unexpected live coupon",
    )
    if original is None:
        require(
            log["start"] // 1000 + 600 <= end <= finish // 1000 + 600, "Wrong lifetime"
        )
    else:
        require(
            log["code"] == original["code"] and end == original["end"],
            "Coupon replacement",
        )
    return finish


def invoice(log, offer, pair, last):
    fields(log, "start finish code http wire error before after")
    finish = ordered(log, last)
    require(
        log["code"] == offer["code"]
        and log["error"] is None
        and number(log["wire"]) > 0
        and log["start"] < finish < offer["end"] * 1000,
        "Invalid guest",
    )
    exact(log["http"], [200, 201, 201, 200])
    lines = []
    for index in sorted(pair):
        pid, sku, price = offer["items"][index - 51]
        n = 2 if index == pair[0] else 1
        lines.append([pid, sku, n, price, price * n, price * n])
    gross = sum(row[-1] for row in lines)
    exact(log["before"], {"lines": lines, "totals": [gross, 0, 0, gross]})
    # Price increases with SKU in this fixture. Allocate to the expensive
    # units first, even when the cheaper product was the first added.
    remaining = offer["limit"] or 3
    for row in reversed(lines):
        count = min(row[2], remaining)
        row[-1] -= count * 5000
        remaining -= count
    net = sum(row[-1] for row in lines)
    exact(log["after"], {"lines": lines, "totals": [gross, gross - net, 0, net]})
    return finish, net


def reference(bills, offer, stage, last):
    require(type(bills) is list, "Expected guest controls")
    if stage == 1:
        exact(bills, [])
        return last, None
    matches = []
    for pair, bill in zip(RANKED, bills, strict=True):
        last, net = invoice(bill, offer, pair, last)
        if net <= BUDGET:
            matches.append(pair)
    require(
        sum(bill["wire"] for bill in bills) == REFERENCE_BYTES[stage],
        "Changed control transfers",
    )
    require(
        matches == ([(51, 52)] if stage == 2 else []), "Unexpected affordable pairs"
    )
    if not matches:
        return last, None
    return last, {
        "sku": "TEA-51×2 + TEA-52×1",
        "coupon": offer["code"],
        "without": 312700,
        "krw": 297700,
        "until": offer["end"] * 1000,
    }


def phase(log, page, offer, mode, expected, last):
    fields(log, "start finish data reads carts candidate")
    finish = ordered(log, last)
    last = log["start"]
    reads, carts = log["reads"], log["carts"]
    steps = {"pairs": 380, "primary": 20, "all": 1, "linear": 1}[mode]
    final = expected is not None
    require(
        type(reads) is type(carts) is list
        and len(reads) == steps + final
        and len(carts) == int(final),
        "Missing or extra requests",
    )
    exact(log["candidate"], expected)
    obj = exp.t.terms(offer, "html")
    body = exp.t.render(obj, "html", public=True) + "\n"
    for i, read in enumerate(reads):
        if i == steps:
            last, net = invoice(carts[0], offer, (51, 52), last)
            require(
                net == BUDGET and carts[0]["wire"] == QUOTE_BYTES[mode], "Invalid quote"
            )
        fields(read, "cache cpu finish n path start us wire")
        last = v.base.page_read({**read, "data": log["data"]}, page, body, last)
        require(read["wire"] == PAGE_BYTES[offer["limit"]], "Changed page transfer")
    exact(exp.t.parse(log["data"]["content"]["rendered"][:-1], "html"), obj)
    elapsed = finish - log["start"]
    require(
        last <= finish
        and finish + 600 <= offer["end"] * 1000
        and (mode != "linear" or elapsed <= 5000),
        "Late or reordered phase",
    )
    return finish, {
        "requests": len(reads) + 2 * len(carts),
        "reads": len(reads),
        "carts": len(carts),
        "wire": sum(x["wire"] for x in reads + carts),
        "ms": elapsed,
    }


def reconcile(doc):
    page, items, last = setup(doc)
    original = doc["create"]
    last = coupon(original, items, last, "create", 2)
    steps = {mode: [] for mode in MODES}
    controls = []
    require(type(doc["stages"]) is list and len(doc["stages"]) == 3, "Missing stage")
    for i, stage in enumerate(doc["stages"]):
        fields(stage, "current grid arms order")
        fields(stage["arms"], " ".join(MODES))
        order = MODES[i:] + MODES[:i]
        exact(stage["order"], list(order))
        offer = stage["current"]
        last = coupon(
            offer,
            items,
            last,
            "edit" if i == 2 else "audit",
            0 if i == 2 else 2,
            original,
        )
        last, expected = reference(stage["grid"], offer, i, last)
        controls.extend(stage["grid"])
        for mode in order:
            last, usage = phase(stage["arms"][mode], page, offer, mode, expected, last)
            steps[mode].append(usage)
    last = control(doc["drop"], "drop", last)
    require(last < original["end"] * 1000, "Late approval removal")
    catalog = doc["catalog"]
    arms = {}
    for mode, rows in steps.items():
        usage = {k: sum(row[k] for row in rows) for k in rows[0]}
        arms[mode] = {
            **usage,
            "steps": rows,
            "candidate": expected,
            "with_catalog_requests": usage["requests"] + 1,
            "with_catalog_wire": usage["wire"] + catalog["wire"],
            "with_catalog_ms": usage["ms"] + catalog["finish"] - catalog["start"],
        }
    truth = {
        "carts": len(controls),
        "requests": 2 * len(controls),
        "wire": sum(log["wire"] for log in controls),
        "ms": sum(log["finish"] - log["start"] for log in controls),
    }
    guests = len(controls) + sum(x["carts"] for x in arms.values())
    requests = 3 + truth["requests"] + sum(x["requests"] for x in arms.values())
    require(
        number(doc["requests"]) == requests and number(doc["guests"]) == guests,
        "Count mismatch",
    )
    return {"arms": arms, "reference": truth, "requests": requests, "guests": guests}


def check(doc):
    try:
        return reconcile(doc)
    except (
        TypeError,
        ValueError,
        KeyError,
        IndexError,
        AttributeError,
        OverflowError,
    ) as exc:
        raise RuntimeError("Malformed Blend scale trial") from exc


def main():
    result = check(load())
    for mode, arm in result["arms"].items():
        print(mode, {k: v for k, v in arm.items() if k != "steps"})
    print(
        "reference",
        result["reference"],
        "guests",
        result["guests"],
        "requests",
        result["requests"],
    )


if __name__ == "__main__":
    main()
