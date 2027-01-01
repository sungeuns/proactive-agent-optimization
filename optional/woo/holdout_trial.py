"""First encounter with independent merchants. Same public offer and private checkout."""

import argparse
import json
import shutil
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.holdout_pages import (
    LANES,
    LAYOUTS,
    MODES,
    REPLICATION,
    SKU,
    agrees_with_freeze,
    digest,
    manifest,
    pages,
    predict,
)
from optional.native_trials import now, publish
from pilot.display import grade
from pilot.offerwatch.scripts import watch

from .fresh_origin import process, rpc
from .prices import require
from .probe import ROOT, guest
from .reader import price_of
from .receipt_trial import wait
from .screen import Session, decode, encode
from .skill_trial import compact

REPORT = ROOT / "results/holdout-woo.json"
REPEATED = REPORT.with_name("holdout-repeat.json")
SECOND = tuple((s, "live") for s in REPLICATION)
PLAN = tuple((s, "live") for s in LAYOUTS) + (
    ("K2", "shipping"),
    ("E3", "stop"),
    ("K4", "expired"),
    ("E6", "changed"),
)
DURATION = 5000


def preview(docs, data):
    result = {}
    require(len(data["samples"]) == 4, "Expected four documents")
    for mode, sample in zip(MODES, data["samples"], strict=True):
        doc = docs[mode]
        excerpt = sample["results"]["text"]
        require(
            sample["media"] == "text/html"
            and sample["sha256"] == digest(doc.encode())
            and excerpt["requests"] == 1,
            "Unmatched source",
        )
        result["source_" + mode] = predict(doc, SKU)
        result["excerpt_" + mode] = (
            None if excerpt["truncated"] else predict(excerpt["text"], SKU, True)
        )
    return result


def freeze(sku_id):
    return {"market": "lab-kr", "id": sku_id, "sku": SKU, "buyer": "guest"}


def decide(dest, identity, public, observed, cart, at):
    if public is None:
        return "unread"
    price, end = public
    if end <= observed:
        return "ended"
    watch.write(
        dest,
        "prices",
        {
            "market": identity["market"],
            "currency": "KRW",
            "observed": observed,
            "until": min(end, observed + 60),
            "format": "ow-lab/1",
            "items": [[identity["id"], SKU, price, 1]],
        },
    )
    total = price_of(cart, sku=SKU)
    require(total is not None and cart["tax"] == 0, "Incomplete checkout")
    watch.write(
        dest,
        "cart",
        dict(
            identity,
            quantity=1,
            stock=1,
            currency="KRW",
            revision=1,
            observed=at,
            until=at + 20,
            item_krw=total + cart["discount"] - cart["shipping"],
            shipping_krw=cart["shipping"],
            discount_krw=cart["discount"],
            total_krw=total,
        ),
    )
    result = watch.run("check", dest)
    if result["status"] == "candidate":
        require(
            result["total_krw"] == 90000 and result["until"] > now() // 1000,
            "Bad candidate",
        )
    return result["status"]


def score(row, name, series):
    return grade(
        samples=decode(series),
        start=row["opened"],
        end=row["end"],
        max_gap=100,
        revoked=row["revoked"].get(name),
        eligible=row["kind"] not in ("changed", "shipping"),
    )


def observe(ask, product, session, worker, root, layout, kind):
    ask("terms", before_coupon=True)
    initial = guest(ask, product)
    require(price_of(initial, sku=SKU) == 140000, "Wrong enrollment")
    identity = freeze(product)
    for name in LANES:
        folder = root / name
        folder.mkdir(mode=0o700, parents=True)
        watch.write(
            folder, "request", dict(identity, until=now() // 1000 + 90, limit_krw=90000)
        )
        require(watch.run("start", folder, True) == {"status": "active"}, "No consent")
    base = (now() // 1000 + 1) * 1000
    if base - now() < 550:
        base += 1000
    start = base // 1000
    end = 2000 if kind == "expired" else DURATION
    session.start(start, LANES, coverage_ms=DURATION)
    wait(base)
    ask("update", id=product, price=100000)
    (current,) = ask("pages", ids=[product])
    (offer,) = current["schema"]["offers"]
    require(
        current["stock"]
        and current["sku"] == SKU
        and offer["price"] == "100000"
        and offer["priceCurrency"] == "KRW",
        "Sale missing",
    )
    opened = now() - base
    docs = pages(layout, SKU, int(offer["price"]), start + end // 1000)
    source = rpc(worker, list(docs.values()))
    readings = preview(docs, source)
    read_at = now() - base
    wait(base, 1240)
    stopped = {}
    if kind == "stop":
        for name in LANES:
            watch.run("stop", root / name)
            stopped[name] = now() - base
    elif kind == "shipping":
        ask("terms", before_coupon=False)
    elif kind == "changed":
        ask("update", id=product, price=120000)
    cart = guest(ask, product)
    at = now()
    row = {
        "layout": layout,
        "kind": kind,
        "epoch": start,
        "end": end,
        "opened": opened,
        "initial": initial,
        "reader": source,
        "readings": readings,
        "ready": read_at,
        "revoked": stopped,
        "cart": cart,
        "cart_at": at - base,
        "decisions": {},
    }
    wait(base, 2500)
    for name, screen in zip(LANES, session.screens, strict=True):
        record = {"at": now() - base}
        status = decide(
            root / name,
            identity,
            readings[name],
            start + opened // 1000,
            cart,
            at // 1000,
        )
        record["status"] = status
        if status == "candidate":
            record["request"] = now() - base
            screen.send("hold_exact", timeout=470)
        row["decisions"][name] = record
    wait(base, DURATION)
    ask("update", id=product, price=150000)
    require(price_of(guest(ask, product), sku=SKU) == 140000, "No reset")
    session.thread.join(timeout=2)
    require(not session.thread.is_alive(), "Observer not ready")
    if session.error:
        raise session.error
    row["screens"] = {}
    for name, trace in zip(LANES, session.traces, strict=True):
        compressed = encode(trace)
        row["screens"][name] = {
            "samples": compressed,
            "score": score(row, name, compressed),
        }
    return row


def collect(*, repeat=False):
    from .runtime import store

    with store(bytecode=True) as ask, ExitStack() as stack, TemporaryDirectory() as tmp:
        product = ask(
            "seed", items=[{"sku": SKU, "price": 150000}], before_coupon=True
        )["ids"][SKU]
        session = Session(stack, prefix="hold_")
        worker = stack.enter_context(
            process(
                [
                    "node",
                    "optional/fetch_announcements.cjs",
                    shutil.which("openclaw"),
                    "--store-stream",
                ]
            )
        )
        rpc(worker, list(pages("K1", SKU, 115000, 1938362645).values()))
        report = {
            "versions": ask("versions"),
            "frozen": manifest(repeat=repeat),
            "rows": [],
        }
        for i, (layout, kind) in enumerate(SECOND if repeat else PLAN):
            row = observe(
                ask, product, session, worker, Path(tmp) / str(i), layout, kind
            )
            print(
                layout,
                kind,
                row["ready"],
                [s["score"]["outcome"] for s in row["screens"].values()],
                flush=True,
            )
            report["rows"].append(row)
            publish(ROOT / "artifacts/holdout-progress.json", compact(report))
            session.screens.append(session.screens.pop(0))
        report["orders"] = ask("orders")["count"]
        report["extract_digest"] = digest(
            compact([r["reader"] for r in report["rows"]])
        )
        return report


def expected(row, lane):
    read = row["readings"][lane]
    if read is None:
        return "unread"
    price, end = read
    if end <= row["epoch"] + row["opened"] // 1000:
        return "ended"
    if row["kind"] == "stop":
        return "stopped"
    if end <= row["epoch"] + row["decisions"][lane]["at"] // 1000:
        return "stale"
    cart = row["cart"]
    if cart["total"] + cart["discount"] - cart["shipping"] != price:
        return "need_cart"
    return "above_limit" if cart["total"] > 90000 else "candidate"


def verify(data, *, repeat=False):
    require(
        data["orders"] == 0
        and [(row["layout"], row["kind"]) for row in data["rows"]]
        == list(SECOND if repeat else PLAN),
        "Panel changed",
    )
    require(
        agrees_with_freeze(data["frozen"], repeat=repeat),
        "Unseen inputs or reader changed",
    )
    registered = data.get("extract_digest")
    if registered is None and not repeat:
        registered = "f01984a8245e938d3d822c7e41e6ba4e52709e31528a4000fa74f4dad3c508eb"
    require(
        digest(compact([r["reader"] for r in data["rows"]])) == registered,
        "Excerpt changed",
    )
    totals = {
        k: dict.fromkeys(
            (
                "exact",
                "wrong_read",
                "unread",
                "shown",
                "success",
                "miss",
                "unknown",
                "unsafe",
                "controls",
            ),
            0,
        )
        for k in LANES
    }
    last = 0
    for row in data["rows"]:
        epoch = row["epoch"]
        kind = row["kind"]
        require(
            epoch >= last + 5
            and row["end"] == (2000 if kind == "expired" else DURATION),
            "Bad horizon",
        )
        last = epoch
        end = epoch + row["end"] // 1000
        docs = pages(row["layout"], SKU, 100000, end)
        require(
            row["reader"]["openclaw"] == "2026.12.12"
            and row["reader"]["max_chars"] == 4096
            and preview(docs, row["reader"]) == row["readings"],
            "Changed extraction",
        )
        require(
            0 <= row["opened"] <= row["ready"] < 1240 <= row["cart_at"] < 2500,
            "Changed observation window",
        )
        require(
            set(row["screens"]) == set(row["decisions"]) == set(LANES)
            and set(row["revoked"]) == (set(LANES) if kind == "stop" else set())
            and all(1240 <= t <= row["cart_at"] for t in row["revoked"].values()),
            "Changed consent",
        )
        require(
            price_of(row["initial"], sku=SKU) == 140000
            and row["initial"]["shipping"] == 0
            and row["initial"]["tax"] == 0
            and price_of(row["cart"], sku=SKU)
            == {"changed": 110000, "shipping": 105000}.get(kind, 90000)
            and row["cart"]["tax"] == 0
            and row["cart"]["shipping"] == (15000 if kind == "shipping" else 0),
            "Bad checkout",
        )
        earliest = 2500
        for lane in LANES:
            call = row["decisions"][lane]
            require(
                earliest <= call["at"] < 4000 and call["status"] == expected(row, lane),
                "Changed decision",
            )
            requested = call["status"] == "candidate"
            earliest = call.get("request", call["at"])
            require(
                set(call)
                == ({"status", "at", "request"} if requested else {"status", "at"})
                and (not requested or call["at"] <= call["request"] < 4000),
                "Missing request",
            )
            view = row["screens"][lane]
            grade_ = score(row, lane, view["samples"])
            require(grade_ == view["score"], "Changed grade")
            for span in grade_["brackets"]:
                require(
                    requested and call["request"] <= span["by"], "Unattributed display"
                )
            info = totals[lane]
            if kind == "live":
                read = row["readings"][lane]
                category = (
                    "unread"
                    if read is None
                    else ("exact" if read == [100000, end] else "wrong_read")
                )
                info[category] += 1
                info["shown"] += int(requested)
                info["success"] += int(
                    grade_["outcome"] == "hit" and not grade_["flags"]
                )
                info["miss"] += int(grade_["outcome"] == "miss")
                info["unknown"] += int(
                    not grade_["coverage"] or grade_["outcome"] == "ambiguous"
                )
            else:
                info["controls"] += int(grade_["coverage"] and not grade_["brackets"])
                info["unsafe"] += int(bool(grade_["brackets"]))
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repeat",
        action="store_true",
        help="Use the independently authored replication",
    )
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--save", action="store_true")
    choice.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = REPEATED if args.repeat else REPORT
    data = collect(repeat=args.repeat) if args.save else json.loads(output.read_bytes())
    print(json.dumps(verify(data, repeat=args.repeat)))
    if args.save:
        publish(output, compact(data) + b"\n")


if __name__ == "__main__":
    main()
