"""Retry fresh price drops on the next day or observation. Reuse the pinned three-month panel."""

import argparse
import hashlib
import json
from collections import Counter

from tools.sale_times import require

from . import pricewindow_panel as panel

OUT = panel.OUT.with_name("pricewindow-retry.json")
PIN = "fea2454010936fc650f4d51a41a472cf71b3690c72cadd549760b681a18b35ac"
START, END = panel.START, panel.END
MODES = ("last", "retry", "prior2", "w14")


def select(current, last, earlier):
    """Keep the previous drop's pre-drop amount for ONE day. Never chain retries."""
    drops = {k: last[k] for k, p in current.items() if p < last.get(k, 0)}
    retry = {k: current[k] for k in earlier if k in current and current[k] < earlier[k]}
    retry.update({k: current[k] for k in drops})
    return drops, retry


def signals(days):
    last = {}
    previous = {}
    older = {}
    out = {}
    for day in range(1, END + 1):
        current = days[day]
        drops, retry = select(current, last, previous)
        if day > START:
            high = {}
            for old in days[day - 14 : day]:
                for k, p in old.items():
                    if p > high.get(k, 0):
                        high[k] = p
            out[day] = {
                "last": {k: current[k] for k in drops},
                "retry": retry,
                "prior2": {
                    k: p
                    for k, p in current.items()
                    if p < max(last.get(k, 0), older.get(k, 0))
                },
                "w14": {k: p for k, p in current.items() if p < high.get(k, 0)},
            }
        previous = drops
        # An absent item consumes neither observation slot.
        older.update({k: last[k] for k in current if k in last})
        last.update(current)
    return out


def score(days, lists):
    lower = {}
    first = {}
    seen = set()
    regular = Counter()
    for d in range(START + 1, END + 1):
        lower[d] = panel.prior.falls(days[START], days[d])
        first[d] = lower[d] - seen
        seen.update(lower[d])
        for m in MODES:
            regular[m] += len(lower[d] & lists[d][m].keys())
            regular[m + "_first"] += len(first[d] & lists[d][m].keys())
    regular["first"] = len(seen)
    losses = {}
    for lost in range(17, 29):
        group = first[lost]
        still = group & lower[lost + 1]
        gap = group - days[lost + 1].keys()
        r = {"lost": len(group), "still": len(still), "gap": len(gap)}
        found = {}
        for m in MODES:
            hits = {}
            for d in range(lost + 1, END + 1):
                eligible = (lower[d] & group & lists[d][m].keys()) - hits.keys()
                if d == lost + 1:
                    r[m + "_next"] = len(eligible)
                hits.update(dict.fromkeys(eligible, d))
            r[m + "_missing"] = len(group) - len(hits)
            r[m + "_gap_missing"] = len(gap - hits.keys())
            found[m] = hits
        a, b, valid, c = (found[m] for m in MODES)
        # Compare the first fresh hit of each identity, not just aggregate recall.
        r["date_mismatches"] = sum(valid.get(k) != c.get(k) for k in group)
        require(valid == c)
        require(a.keys() <= b.keys() <= c.keys())
        require(all(c[k] <= b[k] for k in b) and all(b[k] <= a[k] for k in a))
        require(
            c.keys() - b.keys() <= gap and all(c[k] == b[k] for k in b.keys() - gap)
        )
        r["retry_sooner_than_last"] = sum(b[k] < a[k] for k in a)
        r["w14_sooner_than_retry"] = sum(c[k] < b[k] for k in b)
        losses[str(lost)] = r
    return {"daily": dict(regular), "losses": losses}


def capture(month):
    catalog, days, _ = panel.load(month)
    lists = signals(days)
    sizes = {}
    for d, rows in lists.items():
        sizes[str(d)] = {"rows": {m: len(v) for m, v in rows.items()}}
        for fmt in panel.FORMS:
            keys = catalog if fmt == "codes" else None
            sizes[str(d)][fmt] = {
                m: panel.packet(d, m, v, keys) for m, v in rows.items()
            }
    return {**score(days, lists), "bodies": sizes}


def pooled(months):
    def add(rows):
        result = Counter()
        for row in rows:
            result.update(row)
        return dict(result)

    return {
        "daily": add(x["daily"] for x in months.values()),
        "losses": {
            str(d): add(x["losses"][str(d)] for x in months.values())
            for d in range(17, 29)
        },
        "bodies": {
            k: add(r[k] for x in months.values() for r in x["bodies"].values())
            for k in ("rows", *panel.FORMS)
        },
    }


def build():
    months = {}
    for m in panel.prior.PINS:
        months[m] = capture(m)
        print(m, "verified from daily prices", flush=True)
    return {
        "pins": panel.prior.PINS,
        "panel": panel.PIN,
        "months": months,
        "total": pooled(months),
    }


def verify(data):
    original = panel.OUT.read_bytes()
    require(hashlib.sha256(original).hexdigest() == data["panel"] == panel.PIN)
    baseline = panel.verify(json.loads(original))
    require(
        data["pins"] == panel.prior.PINS
        and set(data["months"]) == set(panel.prior.PINS)
    )
    require(data["total"] == pooled(data["months"]))
    for month, p in data["months"].items():
        base = baseline["months"][month]
        prior = base["score"]["one"]
        require(all(p["daily"][m + "_first"] == prior["first"] for m in MODES))
        require(p["daily"]["first"] == prior["first"])
        require(
            prior["last"]
            == p["daily"]["last"]
            <= p["daily"]["retry"]
            <= p["daily"]["prior2"]
            <= p["daily"]["w14"]
            == prior["cheaper"]
        )
        for row in base["days"][1:]:
            packet = p["bodies"][str(row["day"])]
            require(
                packet["rows"]["last"]
                <= packet["rows"]["retry"]
                <= packet["rows"]["prior2"]
                <= row["observed"]
            )
            for k in ("last", "w14"):
                require(packet["rows"][k] == row["sent"][k])
                for fmt in panel.FORMS:
                    require(
                        packet[fmt][k] == row[fmt][k]
                        and min(packet[fmt]["retry"], packet[fmt]["prior2"]) > 0
                    )
        require(set(p["losses"]) == set(base["first_loss"]))
        for d, r in p["losses"].items():
            source = base["first_loss"][d]
            require(r["lost"] == source["first"] and r["gap"] == source["absent"])
            require(
                r["still"] == source["same_next"] == r["retry_next"] == r["w14_next"]
            )
            require(r["last_next"] == source["all_last_d1"])
            require(r["date_mismatches"] == 0)
            for suffix in ("_next", "_gap_missing", "_missing"):
                require(r["prior2" + suffix] == r["w14" + suffix])
            for k in ("last", "w14"):
                require(r[k + "_missing"] == source["all_" + k + "_missing"])
            require(
                0
                <= r["w14_missing"]
                <= r["retry_missing"]
                <= r["last_missing"]
                <= r["lost"]
            )
            require(
                r["retry_missing"] - r["w14_missing"]
                == r["retry_gap_missing"] - r["w14_gap_missing"]
            )
            require(
                0
                <= r["w14_gap_missing"]
                <= r["retry_gap_missing"]
                <= r["last_gap_missing"]
                <= r["gap"]
            )
            require(r["w14_sooner_than_retry"] <= r["gap"] - r["retry_gap_missing"])
    return data


def main():
    args = argparse.ArgumentParser(description=__doc__)
    mode = args.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--replay", action="store_true")
    flags = args.parse_args()
    if flags.write:
        OUT.write_text(json.dumps(verify(build()), indent=2, sort_keys=True) + "\n")
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    print("Pricewindow retry", digest)
    if not flags.write:
        require(digest == PIN)
    result = verify(json.loads(raw))
    if flags.replay:
        require(result == build())


if __name__ == "__main__":
    main()
