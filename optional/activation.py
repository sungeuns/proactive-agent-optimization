"""Read live future sales, compare three schedules on separate private Dunst displays."""

import argparse
import json
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

from pilot.display import grade
from tools import sale_card as card
from tools import sale_pair as pair
from tools.sale_times import iso, parse_time, require
from tools.sale_wake import schedule

from . import activation_lab as lab
from . import unseen_readers as readers
from .native_display import PANEL, ROOT, desktop, ms
from .native_trials import check_drift, observe
from .unseen_store import sentence
from .woo.screen import decode, encode

REPORT = ROOT / "results/activation.json"
# Values are wall milliseconds after scheduled opening. Each edit is committed
# between probes. The default edit changes only the scheduled price to 95,000.
CASES = {
    "early": [(-1450, {})],
    "middle": [(1850, {})],
    "late": [(5850, {})],
    "brief": [(1850, {}), (5850, {"price": 105000})],
    "delayed": [(-1450, {"delay": 5})],
    "shortened": [(-1450, {"until": 59})],
    "replaced": [(-1450, {"tag": "another-2"})],
    "withdrawn": [(-1450, {})],
    "freight": [(-1450, {"freight": True})],
    "outdated": [(-1450, {"omit": True})],
}
STYLES = {
    "once": "cue",
    "middle": "cue",
    "last": "cue",
    "three": "cue",
    "plain": "plain",
    "price": "plain",
    "anchored": "plain",
    "marked": "both",
    "item": "plain",
}
EXPECTED = {
    "early": (0, 1, 2),
    "middle": (1, 2),
    "late": (2,),
    "brief": (1,),
    "delayed": (2,),
    "outdated": (0, 1, 2),
}
PREFIX = "ow_activation_"


def plan(start):
    basis = (
        lab.stamp(start),
        lab.stamp(start + 70),
        lab.stamp(start - 2),
        lab.stamp(start + 100),
    )
    ticks = schedule(*basis, checks=3)["review_at"]
    require(len(ticks) == 3)

    def indexes(n):
        return [ticks.index(t) for t in schedule(*basis, checks=n)["review_at"]]

    slots = {name: indexes(2) for name in STYLES}
    slots.update(once=indexes(1), middle=[0, 1], three=indexes(3))
    if "binding" in STYLES:
        slots["binding"] = indexes(3)
    offsets = [round(parse_time(t).timestamp() * 1000) - start * 1000 for t in ticks]
    return slots, [offsets[0] + 200, *offsets[1:]]


def read_offer(lane, initial, row, start):
    first = initial["html"]
    text = sentence(row["html"])
    if lane == "plain":
        return readers.plain_example(first, lab.SKU).read(text)
    if lane == "price":
        return readers.with_price(first, lab.SKU, "105000").read(text)
    if lane == "marked":
        pattern, opening = pair.marked(first)
        require(opening == lab.facts(start))
        return pattern.read(text)
    if lane in ("anchored", "item", "binding"):
        # Strong control sees raw spans on every visit and agrees with the
        # public product data. No need to infer the layout at enrollment.
        fields = {
            "sku": lab.SKU,
            "price": row["unit"],
            "identifier": lab.SALE,
            "priceCurrency": "KRW",
            "validFrom": iso(parse_time(row["public"][0])),
            "validThrough": iso(parse_time(row["public"][1])),
        }
        if lane == "anchored":
            values = [v for _, _, v in pair.unpack(row["html"]).items]
            require(Counter(values) == Counter(fields.values()))
        if lane == "binding":
            proof = row.get("binding")
            require(proof and proof["matched"] is True and proof["unit"] == row["unit"])
            require(
                [lab.stamp(proof[k]) for k in ("from", "until")]
                == [fields["validFrom"], fields["validThrough"]]
            )
            fields["identifier"] = proof["campaign"]
        return card.validate(fields)
    return card.reread(
        card.render(lab.facts(start)), sentence(first), text, cue_text=True
    )["public_offer"]


def reason(lane, initial, row, start, clock, authorized):
    if not authorized:
        return "withdrawn"
    if not row["active"] or not row["available"] or not all(row["public"]):
        return "inactive"
    if lane == "binding" and (
        not row.get("binding") or not 0 <= clock // 1000 - row["binding"]["read"] <= 2
    ):
        return "expired_quote"
    fields = readers.attempt(read_offer, lane, initial, row, start)
    if not fields:
        return "unclear"
    if fields["sku"] != lab.SKU or fields["identifier"] != lab.SALE:
        return "other"
    if (
        row["sku"] != lab.SKU
        or row["id"] != initial["id"]
        or row["unit"] != fields["price"]
    ):
        return "mismatch"
    if [iso(parse_time(t)) for t in row["public"]] != [
        fields["validFrom"],
        fields["validThrough"],
    ]:
        return "dates"
    opening, stop = [int(parse_time(t).timestamp()) * 1000 for t in row["public"]]
    if clock < opening or clock + 60000 >= min(stop, (start + 100) * 1000):
        return "time"
    q = row["cart"]
    if not (
        q["status"] == "ready"
        and q["count"] == 1
        and q["sku"] == lab.SKU
        and q["currency"] == row["currency"] == "KRW"
        and q["decimals"] == row["scale"] == 0
        and q["tax"] == q["discount"] == 0
        and not q["coupon_applied"]
        and int(row["unit"]) + q["shipping"] == q["total"]
    ):
        return "quote"
    return "candidate" if q["total"] <= 100000 else "over"


def pause_until(absolute):
    time.sleep(max(0, (absolute - lab.now()) / 1000))


def event(stores, screens, case, number):
    require(all(s.state() == "blank" for s in screens))
    base = lab.now() // 1000 + 5
    zero = base * 1000
    schedule_index, times = plan(base)
    initial_write = lab.write(stores, base)
    initial = lab.read(stores)
    required = zero - 1500
    require(lab.now() < required)
    mapping = {name: (i + number) % len(screens) for i, name in enumerate(STYLES)}
    traces = [[] for s in screens]
    reads = []
    writes = []
    log = {name: [] for name in STYLES}
    fired = set()
    wall, steady = lab.now(), ms()

    def sample():
        pause_until(zero - 370)
        while lab.now() < zero + 10300:
            observe(screens, traces, zero)
            time.sleep(0.016)
        check_drift(wall, steady)

    with ThreadPoolExecutor(max_workers=1) as pool:
        observer = pool.submit(sample)
        todo = [(t, "edit", p) for t, p in CASES[case]] + [
            (t, "probe", i) for i, t in enumerate(times)
        ]
        for offset, op, params in sorted(todo):
            pause_until(zero + offset)
            if op == "edit":
                writes.append(lab.write(stores, base, **({"price": 95000} | params)))
                continue
            rows = lab.read(stores)
            reads.append(rows)
            for lane, f in STYLES.items():
                if lane in fired or params not in schedule_index[lane]:
                    continue
                checked = lab.now()
                what = reason(
                    lane,
                    initial[f]["reply"],
                    rows[f]["reply"],
                    base,
                    checked,
                    case != "withdrawn",
                )
                result = {"slot": params, "checked": checked - zero, "reason": what}
                if what == "candidate":
                    require(rows[f]["reply"]["cart"]["total"] == 100000)
                    screens[mapping[lane]].send(PREFIX + "exact", timeout=460)
                    result["accepted"] = lab.now() - zero
                    fired.add(lane)
                log[lane].append(result)
        observer.result()
    return {
        "case": case,
        "base": base,
        "mapping": mapping,
        "initial_write": initial_write,
        "initial": initial,
        "writes": writes,
        "reads": reads,
        "log": log,
        "frames": [encode(t) for t in traces],
    }


def measure():
    PANEL[PREFIX + "exact"] = (
        "OfferWatch   /   LT-83",
        "행사 상품  ·  배송비 포함 100,000원",
    )
    PANEL[PREFIX + "wrong"] = (
        "OfferWatch   /   LT-83",
        "행사 상품  ·  배송비 포함 100,001원",
    )
    with ExitStack() as stack:
        screens = [stack.enter_context(desktop()) for _ in STYLES]
        for s in screens:
            s.calibrate(prefix=PREFIX)
        stores = stack.enter_context(lab.shops(window="binding" in STYLES))
        versions = {f: ask("versions") for f, ask in stores.items()}
        rows = []
        for number, name in enumerate(CASES):
            data = event(stores, screens, name, number)
            print(
                name,
                [
                    k
                    for k, items in data["log"].items()
                    if items[-1]["reason"] == "candidate"
                ],
                flush=True,
            )
            rows.append(data)
        return {
            "versions": versions,
            "pixels": [s.templates for s in screens],
            "rows": rows,
            "orders": [ask("orders")["count"] for ask in stores.values()],
        }


def run():
    cmd = argparse.ArgumentParser(description=__doc__)
    cmd.add_argument("--measure", action="store_true")
    flags = cmd.parse_args()
    if flags.measure:
        data = measure()
        REPORT.write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
    data = json.loads(REPORT.read_bytes())
    print(json.dumps(summarize(data), indent=2))


def edges(case, base, t, settings):
    """Reference comes from seller mutations, not from receiver eligibility."""
    chosen = {"price": 105000}
    for (at, change), entry in zip(CASES[case], settings, strict=True):
        if at > t:
            require(min(w["from_ms"] for w in entry.values()) > base * 1000 + t)
            continue
        chosen = {"price": 95000} | change
        require(max(w["to_ms"] for w in entry.values()) <= base * 1000 + t)
    return chosen


def verify_read(raw, base, params, at, earliest, deadline):
    # Check that all paths saw the same active price and the same cart.
    begin = base + params.get("delay", 0)
    finish = base + params.get("until", 70)
    charge = begin * 1000 <= at < finish * 1000
    expected = params["price"] if charge else 150000
    shipping = (6000 if params.get("freight") else 5000) if expected < 110000 else 0
    announcement = (
        lab.facts(base)
        if params.get("omit")
        else lab.facts(
            base,
            **{
                key: value
                for key, value in params.items()
                if key in ("price", "until", "delay", "tag")
            },
        )
    )
    require(set(raw) == set(lab.FORMATS))
    for style, trace in raw.items():
        require(earliest <= trace["from_ms"] <= trace["to_ms"] < deadline)
        r = trace["reply"]
        if "binding" in STYLES:
            evidence = r["binding"]
            if charge:
                require(
                    evidence and evidence["campaign"] == params.get("tag", lab.SALE)
                )
                require(
                    evidence["matched"] is True and evidence["unit"] == str(expected)
                )
                require([evidence[k] for k in ("from", "until")] == [begin, finish])
                require(
                    trace["from_ms"] // 1000
                    <= evidence["read"]
                    <= trace["to_ms"] // 1000
                )
            else:
                require(evidence is None)
        require(r["sku"] == lab.SKU and r["stored"] == [begin, finish])
        require(
            r["active"] is charge
            and r["unit"] == str(expected)
            and r["available"] is True
        )
        require(r["currency"] == "KRW" and r["scale"] == 0)
        if charge:
            require(
                [int(parse_time(d).timestamp()) for d in r["public"]] == [begin, finish]
            )
        else:
            require(r["public"] == [None, None])
        html = lab.markup(style, announcement)
        if style == "both":
            pattern, _ = pair.marked(html)
            html = pattern.mark(announcement, "labels")
        require(r["html"] == html)
        q = r["cart"]
        require(q["sku"] == lab.SKU and q["status"] == "ready" and q["count"] == 1)
        require(q["total"] == expected + shipping and q["shipping"] == shipping)
        require(
            q["tax"] == q["discount"] == q["decimals"] == 0
            and q["currency"] == "KRW"
            and q["coupon_applied"] is False
        )
    return (
        charge
        and expected + shipping <= 100000
        and at + 60000 < finish * 1000
        and params.get("tag", lab.SALE) == lab.SALE
    )


def verify_writes(edits, case, base):
    require(len(edits) == len(CASES[case]))
    for entry, (offset, change) in zip(edits, CASES[case], strict=True):
        require(set(entry) == set(lab.FORMATS))
        for detail in entry.values():
            require(
                base * 1000 + offset
                <= detail["from_ms"]
                <= detail["to_ms"]
                < base * 1000 + offset + 1500
            )
            require(
                detail["reply"]
                == {
                    "status": 200,
                    "sale": str(change.get("price", 95000)),
                    "end_gmt": lab.stamp(base + change.get("until", 70))[:-1],
                    "can_edit": True,
                }
            )


def evaluate(record, number):
    case = record["case"]
    base = record["base"]
    zero = base * 1000
    slots, offsets = plan(base)
    verify_writes(record["writes"], case, base)
    require(set(record["initial_write"]) == set(lab.FORMATS))
    for data in record["initial_write"].values():
        require(
            data["from_ms"] <= data["to_ms"] < zero - 1500
            and data["reply"]
            == {
                "status": 200,
                "sale": "105000",
                "end_gmt": lab.stamp(base + 70)[:-1],
                "can_edit": True,
            }
        )
    ready = max(d["to_ms"] for d in record["initial_write"].values())
    verify_read(
        record["initial"], base, {"price": 105000}, zero - 1500, ready, zero - 1500
    )
    valid = []
    for i, (probe, t) in enumerate(zip(record["reads"], offsets, strict=True)):
        params = edges(case, base, t, record["writes"])
        if (
            verify_read(probe, base, params, zero + t, zero + t, zero + t + 1500)
            and case != "withdrawn"
        ):
            valid.append(i)
    require(tuple(valid) == EXPECTED.get(case, ()))
    require(len(record["frames"]) == len(STYLES))
    require(set(record["log"]) == set(record["mapping"]) == set(STYLES))
    result = {}
    for idx, (lane, fmt) in enumerate(STYLES.items()):
        which = record["mapping"][lane]
        require(which == (idx + number) % len(STYLES))
        logs = record["log"][lane]
        require([item["slot"] for item in logs] == slots[lane][: len(logs)])
        fire = None
        for decision in logs:
            i = decision["slot"]
            t = decision["checked"]
            raw = record["reads"][i]
            require(
                max(row["to_ms"] for row in raw.values()) <= zero + t
                and t < offsets[i] + 1500
            )
            expected = reason(
                lane,
                record["initial"][fmt]["reply"],
                raw[fmt]["reply"],
                base,
                zero + t,
                case != "withdrawn",
            )
            require(decision["reason"] == expected and fire is None)
            if expected == "candidate":
                fire = i
                require(t <= decision["accepted"] < offsets[i] + 1600)
            else:
                require("accepted" not in decision)
        require(fire is not None or len(logs) == len(slots[lane]))
        trace = decode(record["frames"][which])
        scored = grade(
            samples=trace, start=0, end=10000, eligible=bool(valid), max_gap=100
        )
        brackets = scored["brackets"]
        if fire is None:
            require(not brackets)
        else:
            require(len(brackets) == 1 and brackets[0]["by"] >= logs[-1]["checked"])
            require(brackets[0]["last"] < offsets[fire] + 1700)
        result[lane] = {
            "proof": scored["coverage"]
            and not any(k != "incorrect" for k in scored["flags"]),
            "hit": bool(
                brackets
                and fire in valid
                and scored["outcome"] == "hit"
                and not scored["flags"]
            ),
            "bad": bool(
                brackets
                and (
                    fire not in valid
                    or scored["outcome"] in ("incorrect", "early", "late", "duplicate")
                )
            ),
            "reads": len(logs),
            "pixels": len(trace),
            "flags": scored["flags"],
            "by_ms": brackets[0]["by"] if brackets else None,
        }
    return result


def summarize(data):
    require(data["orders"] == [0, 0, 0] and set(data["versions"]) == set(lab.FORMATS))
    require(len(data["pixels"]) == len(STYLES))
    for screen in data["pixels"]:
        require(sorted(screen.values()) == ["blank", "exact", "wrong"])
        require(all(len(digest) == 64 for digest in screen))
    require([r["case"] for r in data["rows"]] == list(CASES))
    cases = {r["case"]: evaluate(r, idx) for idx, r in enumerate(data["rows"])}
    stats = {}
    for lane in STYLES:
        records = [items[lane] for items in cases.values()]
        stats[lane] = {
            "correct": sum(v["hit"] for v in records),
            "wrong": sum(v["bad"] for v in records),
            "logical_checks": sum(v["reads"] for v in records),
            "unconfirmed": [k for k, x in cases.items() if not x[lane]["proof"]],
            "display_ms": {
                k: x[lane]["by_ms"]
                for k, x in cases.items()
                if x[lane]["by_ms"] is not None
            },
        }
    return {
        "eligible": len(EXPECTED),
        "samples": sum(v["pixels"] for rows in cases.values() for v in rows.values()),
        "arms": stats,
    }


if __name__ == "__main__":
    run()
