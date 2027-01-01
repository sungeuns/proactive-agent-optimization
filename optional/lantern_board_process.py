"""Check newly launched workers, SQLite handoffs and native display outcomes."""

import argparse

from . import lantern_board_digest as v
from . import lantern_board_process_run as p
from .lantern_board_digest import c, d, exp, lab, require, sha

PIN = "b87e4b06eb5b449693feb7e2e1814bfa31fd26ff1e175fe6d4250f3d9d1c4a26"
EXPECTED = {
    "new": ("ready", "spent"),
    "added": ("ready", "spent"),
    "existing": ("existing", "existing"),
    "denied": ("retry", "retry"),
    "revoked": ("revoked", "revoked"),
    "retry": ("retry", "ready"),
}


def load():
    file = lab.ROOT / "results/measured/lantern-board-process.json"
    require(sha(file) == PIN, "Unexpected process record")
    doc = lab.read(file)
    require(file.read_bytes() == lab.h.lab.canonical(doc), "Noncanonical record")
    return doc


def phase(job, state, source, html, prior, has_code, offer, last, count):
    require(
        job["state"] == state
        and last <= job["launch"] <= job["start"] <= job["finish"] <= job["exit"],
        "Job execution",
    )
    last = job["start"]
    stored = {"spent": "spent", "ready": "spent", "revoked": "revoked"}.get(
        state, "watching"
    )
    require(
        job["stored"] == stored and job["hasCode"] == int(has_code),
        "Unexpected local state",
    )
    if state in ("spent", "revoked"):
        require(not job["reads"] and job["last"] == prior, "Request after closure")
    else:
        (log,) = job["reads"]
        _, last = v.public(log, source, html, last)
        count += 1
    record = None
    if state in ("ready", "retry"):
        (cart,) = job["carts"]
        require(cart["code"] == offer["code"], "Wrong code")
        c.base.bill(
            cart, lab.TARGET if state == "ready" else None, last, offer["end"] * 1000
        )
        last = cart["finish"]
        count += 2
        if state == "ready":
            record = {
                "coupon": offer["code"],
                "krw": lab.TARGET,
                "sku": lab.SKU,
                "until": offer["end"] * 1000,
            }
    else:
        require(not job["carts"], "Unexpected cart")
    if job["reads"]:
        require(
            last <= job["last"] <= min(job["start"] + 5000, job["finish"]),
            "Checkpoint time",
        )
    require(count == job["count"] and job["candidate"] == record, "Unverified handoff")
    last = job["exit"]
    if state != "registered":
        lane = job["screen"]
        end = offer["end"] * 1000
        c.screen(lane, end)
        if lane["send"] is not None:
            require(record and last <= lane["send"], "Display without a new handoff")
            last = lane["send"]
        elif record:
            require(last + 600 > end, "Omitted timely handoff")
        if lane["first"] is not None:
            last = lane["first"] + lane["ms"]
    return last, count


def check(doc):
    c.base.versions(doc)
    require(
        doc["writer"] == "process"
        and doc["sources"] == p.sources()
        and doc["versions"]["timezone"] == "Asia/Seoul",
        "Lab drift",
    )
    setup = doc["setup"]
    ids = setup["ids"]
    require(
        len(ids) == 442 and ids == sorted(set(ids)) and ids[220] == setup["pid"],
        "Changed products",
    )
    page = d.b.Page(**doc["source"])
    require(
        page.page > ids[-1]
        and page
        == d.b.Page(
            "local",
            page.page,
            "ow-public",
            f"http://offerwatch.invalid/?page_id={page.page}",
        ),
        "Foreign page",
    )
    base = doc["background"]
    seen = set()
    last = v.coupons(base, exp.allocation(ids, exp.sizes()), setup["finish"], seen)
    count = 2
    summary = {}
    for row, kind in zip(doc["rows"], p.CASES, strict=True):
        first = row["initial"]
        item = first["data"]
        c.request(first)
        c.same(item, item)
        require(
            row["kind"] == kind
            and item["id"] == ids[220]
            and first["n"] == 1
            and first["path"] == exp.shop.s.path([item["id"]]),
            "Registration mismatch",
        )
        last = v.ordered(first, last)
        count += 1
        old, new = row["previous"], row["current"]
        prior = None
        if kind == "new":
            require(old is None, "Preissued")
        else:
            last = v.coupons(old, [exp.members(ids, kind, False)], last, seen)
            prior = old["rows"][0]
        for key in ("stage", "publication"):
            require(row[key]["saved"] == page.page, "Wrong page save")
        last = v.ordered(row["stage"], last)
        registration = row["registration"]
        initial = exp.body(ids, base, old, 151)
        has_code = kind == "existing"
        last, count = phase(
            registration, "registered", page, initial, None, has_code, None, last, count
        )
        stamp = registration["last"]
        last = v.coupons(new, [exp.members(ids, kind, True)], last, seen, prior)
        current = new["rows"][0]
        last = v.ordered(row["publication"], last)
        final = exp.body(ids, base, new, 151)
        require(
            d.parse(final).validate() == 450
            and d.parse(final).offers[-1].code == current["code"],
            "Last coupon",
        )
        price = None if kind in ("retry", "denied") else lab.TARGET
        c.base.bill(row["truth"], price, last, current["end"] * 1000)
        last = row["truth"]["finish"]
        count += 2
        require(
            (row["repair"] is not None) == (kind == "retry"), "Changed intervention"
        )
        for j, (job, state) in enumerate(zip(row["jobs"], EXPECTED[kind], strict=True)):
            if j and row["repair"]:
                last = v.coupons(
                    row["repair"], [current["members"]], last, seen, current
                )
            last, count = phase(
                job, state, page, final, stamp, has_code, current, last, count
            )
            stamp = job["last"]
        summary[kind] = [
            (j["state"], len(j["reads"]), len(j["carts"]), j["screen"]["ms"])
            for j in row["jobs"]
        ]
    require(count == doc["requests"] and len(seen) == 156, "Unaccounted traffic")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rerun", action="store_true")
    print(check(p.measure() if parser.parse_args().rerun else load()))
