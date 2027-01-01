"""Offline first-eligible-sale ledger on frozen MX changes and regional price tables."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

from . import boundary_history as clocks
from . import resend_history as mx
from . import store_prices as regional

ROOT = regional.ROOT
PLAN = ROOT / "research/ledger-history-plan.ko.md"
PLAN_HASH = "84d6e57ddf8cb8f948fc892d26f2f7d6b41607b2ba312b8124ee57692eaa28d8"
OUT = ROOT / "results/ledger-history.json"
DAY = 86400
CUTS = (10, 20, 50)
OFFLINE = (1, 3, 7, 14, 21, 28, 35, 42)
RETURNS = (4, 8, 13, 16, 22, 26)
LATE_MX = (14, 21, 28, 35)
LATE_REGIONS = (12, 17, 18, 21)
ARM_KEYS = (
    "proof_live",
    "proof_prior_under",
    "proof_first_in_cap",
    "proof_overblocked",
    "proof_one_wrong",
    "proof_two_wrong",
    "proof_opening_wrong",
    "proof_wrong_active",
    "thirty_wrong",
    "live_under",
    "first_sale",
    "first_in_cap",
    "prior_under",
    "overblocked",
    "last_one_wrong",
    "last_two_wrong",
    "opening_wrong",
    "all_time_low_lost",
    "all_time_low_dated_wrong",
    "prune_with_active_wrong",
    "suffix_wrong",
    "same_base",
    "same_base_wrong_current",
    "same_base_overblocked",
    "recent",
    "recent_wrong_current",
    "recent_overblocked",
)
TOTALS = (
    "thirty_rows",
    "thirty_retained",
    "thirty_multi",
    "thirty_bytes",
    "thirty_packed_bytes",
    "thirty_latest_bytes",
    "valid",
    "discounted",
    "active_new",
    "later_sale",
    "earlier_ended",
    "multi_closed",
    "closed",
    "retained",
    "bytes_all",
    "bytes_suffix",
    "bytes_latest",
    "same_base",
    "unknown_open",
)


def require(value):
    if not value:
        raise ValueError("Unexpected sale history or inconsistent ledger report")


def zeros(keys):
    return Counter(dict.fromkeys(keys, 0))


def compress(rows):
    """Rows are time-ordered pairs. A later tie dominates an earlier minimum."""
    keep = []
    for start, low in rows:
        if keep and start <= keep[-1][0]:
            raise ValueError("Invalid observed start order")
        while keep and keep[-1][1] >= low:
            keep.pop()
        keep.append((start, low))
    return keep


def size(rows):
    """Compact ASCII array of [Unix seconds,integer minor units], one newline."""
    if not rows:
        return 3
    return 2 + sum(4 + len(str(start)) + len(str(low)) for start, low in rows)


class State:
    """Unknown opening if the first observation already shows a discount."""

    __slots__ = (
        "at",
        "base",
        "changed",
        "closed",
        "current",
        "discounted",
        "price",
        "regular",
    )

    def __init__(self):
        self.discounted = None
        self.current = None
        self.closed = []
        self.changed = False
        self.price = 0
        self.base = None
        self.at = None
        self.regular = None

    def read(self, t, price, base):
        require(0 < price <= base and (self.at is None or self.at < t))
        sale = price < base
        if self.base is not None and self.base != base:
            self.changed = True
        if sale:
            if self.discounted is False:
                self.current = (t, price, price)
            elif self.current is not None:
                start, low, opening = self.current
                self.current = (start, min(low, price), opening)
        elif self.current is not None:
            self.closed.append(self.current)
            self.current = None
        if not sale:
            self.regular = t
        self.at = t
        self.base = base
        self.price = price
        self.discounted = sale


def panel():
    return {
        "totals": zeros(TOTALS),
        "lengths": Counter(),
        "compressed_lengths": Counter(),
        "caps": {str(c): zeros(ARM_KEYS) for c in CUTS},
    }


def classify(state, saved, cap, packed):
    """Compare guard errors among return offers which are currently affordable."""
    prior = [x for x in state.closed if x[0] > saved]
    blocked = any(low <= cap for _, low, _ in prior)
    if state.current is None or state.current[0] <= saved or state.price > cap:
        return None
    other = any(t > saved and p <= cap for t, p in packed)
    # A single minimum for all customers is not necessarily after registration.
    cheapest = min(state.closed, key=lambda v: (v[1], -v[0]), default=None)
    previous_low = cheapest is not None and cheapest[1] <= cap
    active_low = state.current[1]
    return {
        "first_sale": not prior,
        "first_in_cap": not blocked,
        "prior_under": blocked,
        "overblocked": bool(prior) and not blocked,
        "last_one_wrong": blocked and prior[-1][1] > cap,
        "last_two_wrong": blocked and all(x[1] > cap for x in prior[-2:]),
        "opening_wrong": blocked and all(x[2] > cap for x in prior),
        "all_time_low_lost": not blocked and previous_low,
        "all_time_low_dated_wrong": blocked and cheapest[0] <= saved,
        # Compressing with the active minimum would erase older >= active_low.
        "prune_with_active_wrong": blocked and all(x[1] >= active_low for x in prior),
        "suffix_wrong": other != blocked
        or bool(prior) != bool(packed and packed[-1][0] > saved),
    }


def record(data, state, saved, list_price, now):
    totals = data["totals"]
    totals["valid"] += 1
    totals["same_base"] += int(not state.changed)
    full = [(t, p) for t, p, _ in state.closed]
    packed = compress(full)
    totals["earlier_ended"] += int(bool(full))
    totals["multi_closed"] += int(len(full) >= 2)
    totals["closed"] += len(full)
    totals["retained"] += len(packed)
    data["lengths"][str(len(full))] += 1
    data["compressed_lengths"][str(len(packed))] += 1
    totals["bytes_all"] += size(full)
    totals["bytes_suffix"] += size(packed)
    totals["bytes_latest"] += size(full[-1:])
    horizon = now - 30 * DAY
    month = [x for x in full if x[0] >= horizon]
    compact = [x for x in packed if x[0] >= horizon]
    totals["thirty_rows"] += len(month)
    totals["thirty_retained"] += len(compact)
    totals["thirty_multi"] += int(len(month) >= 2)
    totals["thirty_bytes"] += size(month)
    totals["thirty_packed_bytes"] += size(compact)
    totals["thirty_latest_bytes"] += size(month[-1:])
    if not state.discounted:
        return
    totals["discounted"] += 1
    if state.current is None:
        totals["unknown_open"] += 1
    if not state.current or state.current[0] <= saved:
        return
    totals["active_new"] += 1
    totals["later_sale"] += int(bool(full) and full[-1][0] > saved)
    for cut in CUTS:
        cap = list_price * (100 - cut) // 100
        if state.price > cap:
            continue
        scores = classify(state, saved, cap, packed)
        a = data["caps"][str(cut)]
        a["live_under"] += 1
        a.update(scores)
        if state.regular > saved + 1:
            a["proof_live"] += 1
            a["proof_prior_under"] += int(scores["prior_under"])
            a["proof_first_in_cap"] += int(scores["first_in_cap"])
            a["proof_overblocked"] += int(scores["overblocked"])
            a["proof_one_wrong"] += int(scores["last_one_wrong"])
            a["proof_two_wrong"] += int(scores["last_two_wrong"])
            a["proof_opening_wrong"] += int(scores["opening_wrong"])
            a["proof_wrong_active"] += int(scores["prune_with_active_wrong"])
        a["thirty_wrong"] += int(
            any(t > saved and p <= cap for t, p in compact) != scores["prior_under"]
        )
        for name, truth in (
            ("same_base", not state.changed),
            ("recent", now - state.at <= DAY),
        ):
            if truth:
                a[name] += 1
                a[name + "_wrong_current"] += int(scores["prior_under"])
                a[name + "_overblocked"] += int(scores["overblocked"])


def mexican(path):
    data, clock = mx.read_steam(path)
    max_time = max(clock)
    out = {
        str(start): {
            str(d - start): panel()
            for d in OFFLINE
            if d > start and (start in (0, 14) or d == 42)
        }
        for start in (0, *LATE_MX)
    }
    count = 0
    for seq in data.values():
        epoch = seq[0][0]
        if seq[0][1] <= 0 or epoch + 42 * DAY > max_time:
            continue
        count += 1
        state = State()
        later = {}
        i = 0
        for elapsed in (0, *OFFLINE):
            now = epoch + elapsed * DAY
            while i < len(seq) and seq[i][0] <= now and seq[i][1] > 0:
                state.read(*seq[i])
                i += 1
            if i < len(seq) and seq[i][0] <= now:
                break  # explicit zero censors the remainder
            if elapsed == 0:
                base = state.base
                continue
            record(out["0"][str(elapsed)], state, epoch, base, now)
            if elapsed in LATE_MX:
                later[elapsed] = state.base
            for s, initial in later.items():
                if elapsed > s and (s == 14 or elapsed == 42):
                    record(
                        out[str(s)][str(elapsed - s)],
                        state,
                        epoch + s * DAY,
                        initial,
                        now,
                    )
    return {"enrolled": count, "first": min(clock), "last": max_time, "panels": out}


def prices(file):
    path = ROOT / "artifacts/steam" / Path(file["path"]).name
    require(hashlib.sha256(path.read_bytes()).hexdigest() == file["sha256"])
    rows = {}
    with path.open(encoding="utf8", newline="") as f:
        reader = csv.reader(f)
        require(next(reader) == regional.HEADER)
        for app, cc, cur, initial, final, pct, free in reader:
            key = int(app) * 8 + regional.INDEX[cc]
            pair = None
            if (
                free == "0"
                and cur == regional.REGIONS[cc]
                and initial.isdecimal()
                and final.isdecimal()
                and pct.isdecimal()
            ):
                a, b = int(final), int(initial)
                if 0 < a <= b and (a < b) == (int(pct) > 0):
                    pair = (a, b)
            if key in rows and rows[key] != pair:
                pair = None
            rows[key] = pair
    return {k: v for k, v in rows.items() if v is not None}


def guard(state, saved, cap):
    return bool(
        state.current
        and state.current[0] > saved
        and state.price <= cap
        and not any(t > saved and low <= cap for t, low, _ in state.closed)
    )


def regions():
    files = clocks.manifest()
    panels = {
        str(start): {
            str(j): panel()
            for j in RETURNS
            if j > start and (start in (0, 8) or j == 26)
        }
        for start in (0, 8, *LATE_REGIONS)
    }
    totals = {}
    saved = {}
    times = [clocks.seconds(f["end"]) for f in files]
    sparse = zeros(("both", "lost", "wrong", "neither"))
    for j, f in enumerate(files):
        rows = prices(f)
        if not j:
            states = {k: State() for k in rows}
            partial = {k: State() for k in rows}
        for k in tuple(states):
            if k not in rows:
                del states[k]
                continue
            states[k].read(times[j], *rows[k])
            if j % 2 == 0:
                partial[k].read(times[j], *rows[k])
        if j in (0, 8, *LATE_REGIONS):
            totals[str(j)] = len(states)
            saved[j] = {k: s.base for k, s in states.items()}
        if j in RETURNS:
            for start, limits in saved.items():
                if j > start and (start in (0, 8) or j == 26):
                    bucket = panels[str(start)][str(j)]
                    for k, s in states.items():
                        record(bucket, s, times[start], limits[k], times[j])
    for k, s in states.items():
        cap = saved[0][k] * 80 // 100
        yes = guard(s, times[0], cap)
        approx = guard(partial[k], times[0], cap)
        sparse[
            "both"
            if yes and approx
            else "lost"
            if yes
            else "wrong"
            if approx
            else "neither"
        ] += 1
    return {
        "enrolled": totals,
        "times": times,
        "panels": panels,
        "alternate_seller_scans": sparse,
    }


def build(path):
    return {
        "plan_sha256": PLAN_HASH,
        "mx_sha256": mx.STEAM,
        "regions_manifest_sha256": clocks.MANIFEST_HASH,
        "mx": mexican(path),
        "regions": regions(),
    }


def verify_panel(row, duration, enrolled):
    total = row["totals"]
    require(set(total) == set(TOTALS) and set(row["caps"]) == set(map(str, CUTS)))
    for entries in (
        total,
        row["lengths"],
        row["compressed_lengths"],
        *row["caps"].values(),
    ):
        require(all(type(n) is int and n >= 0 for n in entries.values()))
    valid = total["valid"]
    require(valid <= enrolled and total["same_base"] <= valid)
    require(total["later_sale"] <= total["active_new"] <= total["discounted"] <= valid)
    require(total["unknown_open"] + total["active_new"] <= total["discounted"])
    for key, name in (("lengths", "closed"), ("compressed_lengths", "retained")):
        hist = row[key]
        require(sum(hist.values()) == valid)
        require(sum(int(n) * k for n, k in hist.items()) == total[name])
        require(valid - hist.get("0", 0) == total["earlier_ended"])
    require(
        total["multi_closed"] == total["earlier_ended"] - row["lengths"].get("1", 0)
    )
    require(total["thirty_multi"] <= total["multi_closed"])
    require(total["earlier_ended"] <= total["retained"] <= total["closed"])
    require(total["thirty_retained"] <= total["thirty_rows"] <= total["closed"])
    require(total["thirty_retained"] <= total["retained"])
    require(
        3 * valid
        <= total["bytes_latest"]
        <= total["bytes_suffix"]
        <= total["bytes_all"]
    )
    require(
        3 * valid
        <= total["thirty_latest_bytes"]
        <= total["thirty_packed_bytes"]
        <= total["thirty_bytes"]
        <= total["bytes_all"]
    )
    ceiling = total["active_new"]
    for c in CUTS:
        a = row["caps"][str(c)]
        require(set(a) == set(ARM_KEYS))
        require(a["live_under"] <= ceiling)
        ceiling = a["live_under"]
        require(a["first_sale"] + a["overblocked"] == a["first_in_cap"])
        require(a["first_in_cap"] + a["prior_under"] == ceiling)
        require(a["overblocked"] + a["prior_under"] <= total["later_sale"])
        require(a["last_two_wrong"] <= a["last_one_wrong"] <= a["prior_under"])
        require(a["last_one_wrong"] <= total["multi_closed"])
        require(
            a["opening_wrong"] <= a["prior_under"]
            and a["prune_with_active_wrong"] <= a["prior_under"]
        )
        require(a["all_time_low_lost"] <= a["first_in_cap"])
        require(a["all_time_low_dated_wrong"] <= a["prior_under"])
        require(
            a["suffix_wrong"] == 0 and (duration > 30 * DAY or a["thirty_wrong"] == 0)
        )
        require(
            a["proof_first_in_cap"] + a["proof_prior_under"]
            == a["proof_live"]
            <= ceiling
        )
        for left, right in (
            ("first_in_cap", "first_in_cap"),
            ("prior_under", "prior_under"),
            ("overblocked", "overblocked"),
            ("one_wrong", "last_one_wrong"),
            ("two_wrong", "last_two_wrong"),
            ("opening_wrong", "opening_wrong"),
            ("wrong_active", "prune_with_active_wrong"),
        ):
            require(a["proof_" + left] <= a[right])
        for k in ("recent", "same_base"):
            require(a[k] <= ceiling)
            require(a[k + "_wrong_current"] <= a["prior_under"])
            require(a[k + "_overblocked"] <= a["overblocked"])
            require(a[k + "_wrong_current"] + a[k + "_overblocked"] <= a[k])


def verify(report):
    require(
        hashlib.sha256(PLAN.read_bytes()).hexdigest()
        == report["plan_sha256"]
        == PLAN_HASH
    )
    require(
        report["mx_sha256"] == mx.STEAM
        and report["regions_manifest_sha256"] == clocks.MANIFEST_HASH
    )
    data = report["mx"]
    require(data["last"] - data["first"] >= 42 * DAY)
    require(set(data["panels"]) == set(map(str, (0, *LATE_MX))))
    for begin, series in data["panels"].items():
        start = int(begin)
        require(
            set(series)
            == {
                str(n - start)
                for n in OFFLINE
                if n > start and (start in (0, 14) or n == 42)
            }
        )
        for key, row in series.items():
            verify_panel(row, int(key) * DAY, data["enrolled"])
            original = data["panels"]["0"][str(start + int(key))]
            require(
                row["lengths"] == original["lengths"]
                and row["compressed_lengths"] == original["compressed_lengths"]
            )
    region = report["regions"]
    times = [clocks.seconds(f["end"]) for f in clocks.manifest()]
    require(times == region["times"])
    require(
        set(region["panels"])
        == set(region["enrolled"])
        == set(map(str, (0, 8, *LATE_REGIONS)))
    )
    for begin, series in region["panels"].items():
        start = int(begin)
        require(
            set(series)
            == {str(j) for j in RETURNS if j > start and (start in (0, 8) or j == 26)}
        )
        for key, row in series.items():
            verify_panel(row, times[int(key)] - times[start], region["enrolled"][begin])
            require(row["lengths"] == region["panels"]["0"][key]["lengths"])
    last = region["panels"]["0"]["26"]
    sparse = region["alternate_seller_scans"]
    require(sparse["both"] + sparse["lost"] == last["caps"]["20"]["first_in_cap"])
    require(sum(sparse.values()) == last["totals"]["valid"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, metavar="MEXICO_ZIP")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.write and not args.replay:
        parser.error("--write requires --replay")
    report = build(args.replay) if args.replay else json.loads(OUT.read_bytes())
    verify(report)
    if args.write:
        OUT.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    elif args.replay:
        require(report == json.loads(OUT.read_bytes()))
    for d in LATE_MX:
        data = report["mx"]["panels"][str(d)][str(42 - d)]["caps"]["20"]
        print(
            42 - d, "days", data["live_under"], data["prior_under"], data["overblocked"]
        )


if __name__ == "__main__":
    main()
