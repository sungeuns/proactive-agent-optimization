"""Reconcile saved, token-free Flock results. No shop startup or network calls.

The pinned runner checks guest-token uniqueness in memory. This replay checks
the resulting distinct count against guest records and HTTP accounting. Tokens,
addresses and cart bodies were intentionally omitted from the archive.
"""

from . import lantern_flock_run as exp
from .lantern_board_digest import c, coupons, ordered
from .lantern_flock_run import e, lab, require
from .lantern_islands import action, public
from .lantern_return import approval, request

NAME = "results/measured/lantern-flock.json"
PIN = "9398be9e10a918d14ebea92e5568556859bba669317d40aad732779905ca4a62"
PRICES = [104200, 10000, 0, 94200]


def load():
    file = lab.ROOT / NAME
    require(e.sha(file) == PIN, "Unexpected Flock evidence")
    data = lab.read(file)
    require(lab.h.lab.canonical(data) == file.read_bytes(), "Noncanonical evidence")
    return data


def fields(log, names):
    require(type(log) is dict and set(log) == set(names.split()), "Unexpected fields")


def number(value):
    require(type(value) is int and value >= 0, "Expected an unsigned integer")
    return value


def coupon_edit(log, lists, last, seen, prior=None):
    fields(log, "start finish rows")
    for row in log["rows"]:
        fields(row, "code members end")
        number(row["end"])
        require(all(type(i) is int for i in row["members"]), "Invalid member ID")
    return coupons(log, lists, last, seen, prior)


def page_read(log, page, html, last):
    fields(log, "cache cpu data finish n path start us wire")
    fields(log["data"], "id slug link status content")
    fields(log["data"]["content"], "protected rendered")
    finish = public(log, page, html, last)
    require(log["us"] < (finish - log["start"] + 1) * 1000, "Impossible page latency")
    return finish


def guest(log, pair, offer, last, *, excluded=False):
    fields(log, "start finish item sku code http amounts wire")
    finish = ordered(log, last)
    require(
        [number(log["item"]), log["sku"]] == pair
        and log["code"] == offer["code"]
        and log["start"] < finish < offer["end"] * 1000
        and number(log["wire"]) > 0
        and all(type(n) is int for n in log["http"])
        and log["http"] == [200, 201, 400 if excluded else 200],
        "Unbound or failed guest cart",
    )
    amounts = log["amounts"]
    if excluded:
        require(amounts is None, "Unexpected discount at registration")
    else:
        require(
            amounts == PRICES and all(type(n) is int for n in amounts),
            "Wrong price, discount, delivery fee or final total",
        )
    return finish


def setup(doc):
    fields(
        doc,
        "writer versions setup pages catalog background approved build sources "
        "requests orders guests excluded change truth rows",
    )
    fields(doc["versions"], "database db_schema php timezone woocommerce wordpress")
    c.base.versions(doc)
    require(
        doc["writer"] == "flock"
        and doc["versions"]["timezone"] == "Asia/Seoul"
        and doc["versions"]["db_schema"] == "11.4.1"
        and doc["versions"]["php"] == "8.5.4"
        and doc["versions"]["database"] == "11.8.6"
        and number(doc["orders"]) == 0
        and doc["sources"] == exp.sources(),
        "Unexpected lab or source drift",
    )
    state = doc["setup"]
    fields(state, "finish ids pid start tag")
    last = ordered(state, 1)
    ids = state["ids"]
    require(
        len(ids) == 442
        and all(e.d.b.valid_id(i) for i in ids)
        and ids == sorted(set(ids))
        and number(state["pid"]) == ids[220]
        and number(state["tag"]) > 0,
        "Catalog binding",
    )
    pages = [e.d.b.Page(**p) for p in doc["pages"]]
    require(len(pages) == 3, "Unexpected pages")
    previous = ids[-1]
    for page, slug in zip(pages, ("ow-public", "ow-return", "ow-copy"), strict=True):
        require(
            e.d.b.valid_id(page.page)
            and previous < page.page
            and page
            == e.d.b.Page(
                "local",
                page.page,
                slug,
                f"http://offerwatch.invalid/?page_id={page.page}",
            ),
            "Unbound page",
        )
        previous = page.page
    catalog = doc["catalog"]
    fields(catalog, "start finish n wire us cpu pairs")
    request(catalog)
    pairs = [[ids[i], f"TEA-{i + 1}"] for i in range(50, 150)]
    require(
        catalog["n"] == 100
        and catalog["us"] < (catalog["finish"] - catalog["start"] + 1) * 1000
        and catalog["pairs"] == pairs
        and all(type(pid) is int for pid, _ in catalog["pairs"]),
        "Missing or changed SKU",
    )
    last = ordered(catalog, last)
    seen = set()
    members = [[pid] for pid in ids[:50] + ids[150:250]]
    last = coupon_edit(doc["background"], members, last, seen)
    offer = doc["background"]["rows"][0]
    fields(doc["approved"], "approved finish page start until")
    last = approval(doc["approved"], 1, pages[1], last)
    fields(doc["build"], "action bytes finish rows start")
    last = action(doc["build"], "build", last, n=1)
    last = guest(doc["excluded"], pairs[0], offer, last, excluded=True)
    last = coupon_edit(doc["change"], [[ids[0], *ids[50:150]]], last, seen, offer)
    for pair, bill in zip(pairs, doc["truth"], strict=True):
        last = guest(bill, pair, offer, last)
    require(last < doc["excluded"]["start"] + 60000, "Late control sweep")
    return ids, pairs, pages[2], offer, seen, last


def batch(log, remaining, page, expected, offer, mode, until, limit, estimate, last):
    fields(log, "start read carts results finish")
    finish = ordered(log, last)
    start = log["start"]
    paced = mode == "paced"
    width = min(len(remaining), 10 if mode == "ten" else 100, limit)
    results, bills = log["results"], log["carts"]
    require(
        0 < len(results) <= width
        and (paced or len(results) == width)
        and len(bills) <= len(results)
        and start + 600 + (100 + estimate if paced else 0) <= until,
        "Unexpected batch size or admission",
    )
    read = log["read"]
    last = page_read(read, page, expected, start)
    # The reader takes its own starting timestamp after batch creation and
    # before fetch. The initial interval is narrowed by each verified cart.
    earliest = min(until - 600, start + 5000)
    latest = min(until - 600, read["start"] + 5000)
    stop = earliest
    accepted = []
    for i, (status, payload, done) in enumerate(results):
        prior = results[i - 1][2] if i else start
        require(last <= number(done) <= finish, "Non-sequential outcome")
        if paced:
            require(prior + estimate <= stop, "Pacing overrun before invocation")
        charged = i < len(bills)
        if charged:
            require(
                len(accepted) == i and last <= latest, "Repeated or late guest attempt"
            )
            bill = bills[i]
            last = guest(bill, remaining[i], offer, last)
            require(last <= done, "Returned before the cart")
            estimate = last - bill["start"]
        if status == "ready":
            # done is taken after the SQLite commit. A cart that finished too
            # late cannot qualify, even when the scheduler's timestamps differ.
            require(
                charged
                and last <= latest
                and payload
                == {
                    "sku": remaining[i][1],
                    "coupon": offer["code"],
                    "krw": 94200,
                    "until": until,
                }
                and type(payload["krw"]) is int
                and type(payload["until"]) is int,
                "Incorrect or late candidate",
            )
            earliest = max(earliest, last)
            accepted.append(done)
        else:
            require(
                status == "retry" and payload is None and done > earliest,
                "Unexpected loss or invented refusal",
            )
            latest = min(latest, done - 1)
        last = done
    if len(results) < width:
        require(paced and finish + estimate > stop, "Paced batch stopped too early")
    return estimate, accepted, finish


def trial(row, case, ids, pairs, page, offer, seen, last):
    fields(
        row,
        "mode limit previous baseline change due start finish batches repeat closed",
    )
    mode, limit = case
    require(
        (row["mode"], number(row["limit"])) == case and 1 <= len(row["batches"]) <= 10,
        "Comparison or page budget changed",
    )
    last = coupon_edit(row["previous"], [[ids[0]]], last, seen, offer)
    initial = e.body(ids, row["previous"], None, 1)
    last = page_read(row["baseline"], page, initial, last)
    due = number(row["due"])
    require(last <= due - 1200 <= row["change"]["start"], "Rescheduled watch")
    last = coupon_edit(row["change"], [[ids[0], *ids[50:150]]], last, seen, offer)
    expected = e.body(ids, row["change"], None, 1)
    until = due + 12000
    require(last < due and until < offer["end"] * 1000, "Setup or coupon expiry")
    finish = ordered(row, due)
    last = row["start"]
    estimate = 100
    attempted = calls = wire = 0
    accepted = []
    for log in row["batches"]:
        estimate, ready, last = batch(
            log,
            pairs[attempted:],
            page,
            expected,
            offer,
            mode,
            until,
            limit - calls,
            estimate,
            last,
        )
        attempted += len(log["results"])
        calls += len(log["carts"])
        wire += log["read"]["wire"] + sum(b["wire"] for b in log["carts"])
        accepted.extend(ready)
    pages = len(row["batches"])
    require(
        last <= finish <= number(row["closed"])
        and (
            attempted == 100
            or calls == limit
            or pages == 10
            or finish + 600 + (100 + estimate if mode == "paced" else 0) > until
        ),
        "Incomplete sweep",
    )
    require(row["repeat"] == [["spent", None]] * len(accepted), "Repeated handoff")
    return row["closed"], {
        "mode": mode,
        "limit": limit,
        "ready": len(accepted),
        "pages": pages,
        "carts": calls,
        "requests": pages + 2 * calls,
        "wire": wire,
        "elapsed": finish - row["start"],
        "attempted": attempted,
        "late": calls - len(accepted),
        "lastReadyMs": accepted[-1] - due if accepted else None,
        "afterReserve": sum(done + 600 > until for done in accepted),
    }


def check(doc):
    """Verify one saved trial. Totals per sweep exclude registration and controls."""
    try:
        ids, pairs, page, offer, seen, last = setup(doc)
        scores = []
        for row, case in zip(doc["rows"], exp.CASES, strict=True):
            last, score = trial(row, case, ids, pairs, page, offer, seen, last)
            scores.append(score)
        # A warm-up GET + batch precedes the catalog. No replay makes a request.
        controls = 1 + len(pairs)
        require(
            last < doc["approved"]["until"] * 1000
            and len(seen) == 150
            and number(doc["guests"]) == controls + sum(s["carts"] for s in scores)
            and number(doc["requests"])
            == 2 + 1 + 2 * controls + len(scores) + sum(s["requests"] for s in scores),
            "Expired policy, reused guest, untracked HTTP request or replay",
        )
        return scores
    except (
        KeyError,
        TypeError,
        ValueError,
        IndexError,
        AttributeError,
        OverflowError,
    ) as exc:
        raise RuntimeError("Malformed Flock evidence") from exc


def main():
    doc = load()
    for score in check(doc):
        print(score)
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
