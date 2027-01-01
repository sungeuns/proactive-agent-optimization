"""Reconcile Chromium responses with loopback request logs and public price schedules."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/boundary-chromium.json"
PLANS = [
    [[6, 12]],
    [[13, 19]],
    [[24, 30]],
    [[32, 38]],
    [[-2, 5]],
    [[24, 30], 4, [8, 14]],
    [[8, 14], 4, [30, 36]],
    [None, 4, [10, 16]],
    [[12, 35], 17, [12, 19]],
    [[10, 16], 13, [10, 30]],
    [[16, 22], 5, None],
    [None],
]
PHASE = [[[21, 25], 7, [i, i + 4]] for i in range(7, 13)] + [
    [[1, 21], 8, [1, i]] for i in range(8, 14)
]
POLICIES = ["fixed120", "fixed16", "fixed6", "validate", "cap120", "cap16", "cap6"]
REPAIR = ["fixed120", "cap120", "cap6", "validate", "mark120", "pulse", "late"]
TICKS = 48
LANES = len(PLANS) * len(POLICIES) * 2


def require(ok, message):
    if not ok:
        raise ValueError(message)


def catalog():
    out = []
    for price in (150000, 100000):
        body = f'<!doctype html><meta charset="utf-8"><article><b>OW-42</b><span>{price} KRW</span></article>'
        data = {
            "@context": "https://schema.org",
            "@type": "Product",
            "sku": "OW-42",
            "offers": {"@type": "Offer", "priceCurrency": "KRW", "price": str(price)},
        }
        encoded = json.dumps(data, separators=(",", ":"))
        for extra in ("", f'<script type="application/ld+json">{encoded}</script>'):
            raw = body + extra
            out.append(
                {
                    "body": raw,
                    "etag": '"' + hashlib.sha256(raw.encode()).hexdigest() + '"',
                }
            )
    return out


def expected(index, t, phase=False, repair=False):
    name = (REPAIR if repair else POLICIES)[(index // 2) % len(POLICIES)]
    name = {"mark120": "fixed120", "pulse": "cap120", "late": "cap120"}.get(name, name)
    edits = (PHASE if phase or repair else PLANS)[index // (2 * len(POLICIES))]
    window = edits[-1] if len(edits) > 1 and t >= edits[1] else edits[0]
    active = window is not None and window[0] <= t < window[1]
    content = 2 * int(active) + index % 2
    if name == "validate":
        return content, "no-cache"
    limit = int(name.removeprefix("cap").removeprefix("fixed"))
    if name.startswith("cap") and window:
        for mark in window:
            if t < mark:
                limit = min(limit, mark - t)
                break
    return content, f"public, max-age={limit}"


def check_signals(data):
    require(len(data["sent"]) == len(data["received"]) == 2, "Lost edit")
    for t, (sent, received) in enumerate(zip(data["sent"], data["received"]), 7):
        ids = [i for i, (_, edit, _) in enumerate(PHASE) if edit == t]
        frame = "data: " + json.dumps(ids, separators=(",", ":")) + "\n\n"
        require(
            sent[1:] == [ids, len(frame.encode())]
            and received[1:] == [ids]
            and t * 1000 <= sent[0] <= received[0] <= data["rounds"][t]["begin"],
            "Wrong edit or timing",
        )


def audit(data, *, phase=False, repair=False):
    phase = phase or repair
    reps = catalog()
    require(
        data["rows"] == (PHASE if phase else PLANS)
        and data["policies"] == (REPAIR if repair else POLICIES)
        and data["catalog"] == reps,
        "Unexpected terms",
    )
    require(
        len(data["rounds"]) == (24 if phase else TICKS)
        and data["epoch"] % 1000 == 0
        and abs(data["drift"]) < 50,
        "Clock or count changed",
    )
    if repair:
        check_signals(data)
    scores = [Counter() for _ in range(LANES)]
    cache = {}
    for t, group in enumerate(data["rounds"]):
        begin, finish = group["begin"], group["finished"]
        require(t * 1000 <= begin <= finish < (t + 1) * 1000, "Mixed interval")
        recorded = {r[0]: r[1:] for r in group["origin"]}
        require(
            len(recorded) == len(group["origin"])
            and set(recorded) <= set(range(LANES)),
            "Duplicated or foreign request",
        )
        for j, r in zip(range(LANES), group["reads"], strict=True):
            key, start, end, actual, stamp, control, *trigger = r
            require(
                key == (j + t * 37) % LANES and begin <= start <= end <= finish,
                "Wrong reader or timing",
            )
            if repair:
                case, policy = divmod(key // 2, len(REPAIR))
                delay = {"pulse": 0, "mark120": 0, "late": 1}.get(REPAIR[policy])
                force = delay is not None and t == PHASE[case][1] + delay
                require(
                    trigger == [force] and (not force or key in recorded),
                    "Inconsistent response to edit",
                )
            else:
                require(not trigger, "Unexpected signal")
            target, header = expected(key, t, phase, repair)
            score = scores[key]
            if key in recorded:
                when, body, prior, status, sent, length = recorded[key]
                saved = cache.get(key, (None, None, None))[0]
                require(
                    start <= when <= end and body == target and sent == header,
                    "Origin timing, content or policy changed",
                )
                require(
                    prior == saved and status == (304 if prior == target else 200),
                    "Wrong validator",
                )
                require(
                    length
                    == (0 if status == 304 else len(reps[body]["body"].encode())),
                    "Wrong size",
                )
                score.update(requests=1, not_modified=int(status == 304), body=length)
                cache[key] = (body, t, sent)
            require(
                cache.get(key) == (actual, stamp, control),
                "Inconsistent browser observation",
            )
            if key not in recorded:
                require(
                    control.startswith("public, max-age=")
                    and t - stamp < int(control.split("=")[1]),
                    "Reused an expired response",
                )
            before_first_sale = not score["discount"]
            score.update(
                queries=1,
                discount=int(target >= 2),
                hits=int(actual == target and target >= 2),
                missed=int(actual < 2 <= target),
                stale=int(target < 2 <= actual and not before_first_sale),
                premature=int(target < 2 <= actual and before_first_sale),
            )
    for c in scores:
        c.update(
            found=int(c["hits"] > 0),
            eligible=int(c["discount"] > 0),
            accurate=int(not (c["stale"] or c["premature"] or c["missed"])),
        )
    return scores


def summary(scores, scenarios, typed=False, repair=False):
    totals = {}
    for p, name in enumerate(REPAIR if repair else POLICIES):
        result = Counter()
        for case in scenarios:
            result.update(scores[(case * len(POLICIES) + p) * 2 + int(typed)])
        totals[name] = dict(result)
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", required=True)
    parser.add_argument("--source", type=Path, default=REPORT)
    args = parser.parse_args()
    data = json.loads(args.source.read_bytes())
    print(
        "run cases format policy found eligible accurate missed stale premature GET 304 bytes"
    )
    for key in ("primary", "phase", "repair"):
        repair = key == "repair"
        scores = audit(data[key], phase=key == "phase", repair=repair)
        split = 4 if key == "primary" else 6
        for cases in (range(split), range(split, 12)):
            for typed in (False, True):
                for name, row in summary(scores, cases, typed, repair).items():
                    print(
                        key,
                        f"{cases.start}-{cases.stop - 1}",
                        "jsonld" if typed else "html",
                        name,
                        *(
                            row[field]
                            for field in (
                                "found",
                                "eligible",
                                "accurate",
                                "missed",
                                "stale",
                                "premature",
                                "requests",
                                "not_modified",
                                "body",
                            )
                        ),
                    )


if __name__ == "__main__":
    main()
