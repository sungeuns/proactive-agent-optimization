"""FirstReturn. Replay isolated restart gaps with market, interest and scoring data separated."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstreturn_tail_price as prices
from . import catch_renew_firstreturn_tail_queue as queue
from . import catch_renew_firstwire_trace as trace

NAME = "catch-renew-firstreturn-tail"
PLAN = trace.d.ROOT / f"research/{NAME}-plan.ko.md"
OUT = trace.d.ROOT / f"results/{NAME}.json"
PLAN_PIN = "96921cc9f9632a21f1b70072969e36ddfdb4406376b992e2352c5d5a9425bded"
EXTRA = PLAN.with_name(f"{NAME}-extension.ko.md")
EXTRA_PIN = "2e5cc06ba7896712a25f036ef8b48d8e17a41ab3ec8d6562edf1906c090e55b0"
PRICE = PLAN.with_name(f"{NAME}-price.ko.md")
PRICE_PIN = "1aaa1ec20c042c75aefa3d7acd7418a4cfe4e9984849571ecc993de3c9382a3d"
PIN = "bb79196c3fc3724efdfb682e8885f919cb946ae5f49556e8145ffdc46c154b33"
GAPS = (150, 3600, 28800, 86400)
LAGS = (5, 30)
SIZES = (20, 100)
LISTS = ("old", "new", "latest", "held")
DIRECT = ("ascending", "descending", "eight", "personal")
END = trace.END - trace.T
need = trace.need


class State:
    """Single shared state. A bit map ranks all active IDs without consulting a target list."""

    def __init__(self):
        self.starts = {}
        self.prices = {}
        self.active = 0
        self.unknown = 0

    def observe(self, at, tag, key, amount):
        prior = self.prices.get(key, (None, 0))[1]
        if tag == "+":
            need(key not in self.starts)
            self.starts[key] = at
            self.active |= 1 << key
            self.unknown += not prior
        elif tag == "-":
            del self.starts[key]
            self.active ^= 1 << key
            self.unknown -= not prior
        else:
            need(tag == "P")
            if key in self.starts:
                self.unknown += bool(prior) - bool(amount)
            self.prices[key] = (at, amount)

    def pages(self, key):
        """Time slots for recovering this item in full, local-ID-ordered price scans."""
        if key not in self.starts:
            return {}
        n = len(self.starts)
        before = (self.active & ((1 << key) - 1)).bit_count()
        return {
            "ascending": before // 100 + 1,
            "descending": (n - 1 - before) // 100 + 1,
            "eight": before // 800 + 1,
            "personal": 1,
        }


def project(drops, prices, method):
    """Public order. No local interests or W fields are accepted by the seller algorithm."""
    if method == "old":
        return [key for t, key, price in drops]
    if method == "new":
        return [key for t, key, price in reversed(drops)]
    need(method in ("latest", "held"))
    seen = set()
    result = []
    for t, key, price in reversed(drops):
        if key in seen:
            continue
        seen.add(key)
        if method == "latest" or prices[key] == (t, price):
            result.append(key)
    return result


def plan(drops, state):
    """Freeze ranks and service costs at reconnect. W is deliberately absent here."""
    delays = {}
    volume = {}
    for method in LISTS:
        items = project(drops, state.prices, method)
        for size in SIZES:
            for limit in ("one", "all"):
                key = f"{method}/{size}/{limit}"
                seen = {}
                length = min(len(items), size) if limit == "one" else len(items)
                for i, item in enumerate(items[:length]):
                    if item in state.starts:
                        # One request for this item, valued at the second response.
                        seen.setdefault(item, i // size + 2)
                delays[key] = seen
                volume[key] = (max(1, (length + size - 1) // size), len(seen), length)
    n = len(state.starts)
    for method in DIRECT:
        delays[method] = {}
        volume[method] = (n if method == "personal" else (n + 99) // 100, 0, n)
    # For speed, look up positions only for scored candidates. The scan order, cost
    # and universe are determined solely by the bitmap of *all* active items.
    for item in {i for t, i, p in drops}:
        for method, slot in state.pages(item).items():
            delays[method][item] = slot
    return delays, volume


def condition(t, price, current):
    if current == (t, price):
        return "unchanged"
    if not current[1]:
        return "unknown"
    if current[1] == price:
        return "returned"
    return "raised" if current[1] > price else "lowered"


def measure(start, now, drops, labels, state):
    slots, volume = plan(drops, state)
    summary = Counter(drops=len(drops), products=len({i for t, i, v in drops}))
    live = []
    for t, key, price in drops:
        kind = condition(t, price, state.prices[key])
        summary[kind] += 1
        windows = labels.get((t, key), ())
        summary["windows"] += len(windows)
        for a, b in windows:
            need(0 < a <= b)
            if now - t >= b:
                continue
            # Every label still open at T is backed by the *same* price episode.
            need(key in state.starts and kind == "unchanged")
            short = t + a - now
            prior = state.starts[key] <= start
            summary["short"] += short > 0
            summary["long"] += 1
            summary["priorShort"] += prior and short > 0
            summary["priorLong"] += prior
            live.append((key, short, t + b - now))
    cases = {}
    for method, mapping in slots.items():
        pages, checks, records = volume[method]
        reference = (
            "old/100/all" if method in DIRECT else "old/" + method.split("/", 1)[1]
        )
        control = slots[reference]
        baseline = {"pages": pages, "checks": checks, "items": records}
        for lag in LAGS:
            s = l = gs = gl = ls = ll = 0
            for item, a, b in live:
                wait = lag * mapping.get(item, END)
                old = lag * control.get(item, END)
                s += wait < a
                l += wait < b
                gs += wait < a <= old
                ls += old < a <= wait
                gl += wait < b <= old
                ll += old < b <= wait
            cases[f"{method}/{lag}"] = Counter(
                **baseline,
                short=s,
                long=l,
                gainShort=gs,
                lossShort=ls,
                gainLong=gl,
                lossLong=ll,
            )
    return summary, cases


class Group:
    def __init__(self, step):
        self.step = step
        self.next = step
        self.pending = []
        self.labels = {}
        self.totals = Counter()
        self.cases = {}
        self.peak = None
        self.extra = {}

    def record(self, t, tag, key, a, b):
        if tag == "D":
            self.pending.append((t, key, a))
        else:
            need(tag == "W")
            self.labels.setdefault((t, key), []).append((a, b))

    def close(self, state):
        n = len(state.starts)
        self.totals["restarts"] += 1
        self.totals["active"] += n
        self.totals["missing"] += state.unknown
        self.totals["directPages"] += (n + 99) // 100
        extension = {}
        if self.step in (28800, 86400):
            extension = queue.queue(self.next, self.pending, self.labels, state)
            queue.update(self.extra, extension)
        if not self.pending:
            self.totals["empty"] += 1
            self.totals["idleActive"] += n
            self.totals["idlePages"] += (n + 99) // 100
        else:
            stat, cases = measure(
                self.next - self.step, self.next, self.pending, self.labels, state
            )
            self.totals.update(stat)
            for key, values in cases.items():
                self.cases.setdefault(key, Counter()).update(values)
            if self.peak is None or stat["drops"] > self.peak["stat"]["drops"]:
                self.peak = {
                    "at": self.next,
                    "stat": stat,
                    "cases": cases,
                    "queue": extension,
                }
        self.next += self.step
        self.pending = []
        self.labels = {}

    def finish(self):
        for key, row in self.cases.items():
            mode = key.split("/")[0]
            if mode in DIRECT:
                row["pages"] += self.totals[
                    "idleActive" if mode == "personal" else "idlePages"
                ]
                row["items"] += self.totals["idleActive"]
            else:
                row["pages"] += self.totals["empty"]
        return {
            "stat": self.totals,
            "cases": self.cases,
            "peak": self.peak,
            "queue": self.extra,
        }


def replay(events, gaps=GAPS, end=END):
    need(all(x > 0 and end % x == 0 for x in gaps))
    groups = [Group(gap) for gap in gaps]
    state = State()
    last = 0
    next_at = min(gaps)
    for t, k, i, a, b in events:
        effective = t + (k in ("D", "W"))
        need(last <= effective <= end)
        last = effective
        if effective > next_at:
            for g in groups:
                while g.next < effective:
                    g.close(state)
            next_at = min(g.next for g in groups)
        if k in ("D", "W"):
            for g in groups:
                g.record(t, k, i, a, b)
        else:
            state.observe(t, k, i, a)
    for g in groups:
        while g.next <= end:
            g.close(state)
    return {str(g.step): g.finish() for g in groups}


def derive(path):
    h = sha256()
    base = trace.frozen()

    price = prices.History()

    def events():
        with path.open("rb") as f:
            for line in f:
                h.update(line)
                t, k, i, a, b = line.split()
                # D magnitudes are public. Counts of historical accounts must not reach the model.
                yield (
                    int(t),
                    k.decode("ascii"),
                    int(i),
                    int(a),
                    int(b) if k == b"W" else 0,
                )

    def observe():
        for row in events():
            t, tag, i, x, _ = row
            if tag != "W":
                price.accept(t, tag, i, x)
            yield row

    data = replay(observe())
    need(h.hexdigest() == base["sha256"])
    return {
        "timeline": base["sha256"],
        "plan": PLAN_PIN,
        "extension": EXTRA_PIN,
        "gaps": data,
        "price_plan": PRICE_PIN,
        "paths": price.summary,
    }


def verify_counts(data, lag, control, subset=""):
    row = data[subset + str(lag)]
    base = data[control + str(lag)]
    for label in ("short", "long"):
        gained = row["gain" + label.title()]
        lost = row["loss" + label.title()]
        need(0 <= gained <= row[label] and 0 <= lost <= base[label])
        need(gained - lost == row[label] - base[label])


def verify_samples(data, gap, peak=False):
    stat = data["stat"]
    runs = data["cases"]
    n = stat["drops"]
    need(0 < stat["products"] <= n and stat["products"] == n)
    need(
        sum(
            stat.get(k, 0)
            for k in ("unchanged", "raised", "returned", "unknown", "lowered")
        )
        == n
    )
    need(0 <= stat["priorShort"] <= stat["short"] <= stat["long"] <= stat["windows"])
    need(stat["priorShort"] <= stat["priorLong"] <= stat["long"])
    need(len(runs) == len(LAGS) * (len(LISTS) * len(SIZES) * 2 + len(DIRECT)))
    for key, row in runs.items():
        need(all(type(v) is int and v >= 0 for v in row.values()))
        need(
            row["short"] <= row["long"] <= stat["long"]
            and row["short"] <= stat["short"]
        )
        mode, s = key.split("/", 1)
        prefix, lag = key.rsplit("/", 1)
        other = runs[prefix + "/5"]
        need(all(row[k] == other[k] for k in ("items", "pages", "checks")))
        need(all(other[k] >= row[k] for k in ("short", "long")))
        if mode in DIRECT:
            need(row["checks"] == 0)
            if not peak:
                need(row["items"] == stat["active"])
                need(
                    row["pages"]
                    == (stat["active"] if mode == "personal" else stat["directPages"])
                )
            control = "old/100/all/"
            faster = runs["personal/" + lag]
        else:
            width, scope, _ = s.split("/")
            need(0 <= row["checks"] <= row["items"] <= n)
            if scope == "all":
                need(row["items"] == (stat["unchanged"] if mode == "held" else n))
            else:
                need(row["pages"] == (1 if peak else stat["restarts"]))
                need(row["items"] <= int(width) * row["pages"])
            control = f"old/{width}/{scope}/"
            faster = runs[f"{mode}/{width}/all/{lag}"]
            if mode == "latest":
                need(row == runs["new/" + s])
        need(all(faster[k] >= row[k] for k in ("short", "long")))
        verify_counts(runs, lag, control, prefix + "/")
    measured = data["queue"]
    if gap not in (28800, 86400):
        need(measured == {})
        return
    need(
        len(measured)
        == len(queue.RATES)
        * len(queue.LANES)
        * (1 + len(queue.WIDTHS) * len(queue.MODES))
    )
    for key, record in measured.items():
        need(len(record) == 6 and all(type(x) is int and x >= 0 for x in record))
        pub, checks, feed, carts, short, long = record
        need(short <= stat["short"] and short <= long <= stat["long"])
        rate, lanes, mode = key.split("/", 2)
        need(int(rate) in queue.RATES and int(lanes) in queue.LANES)
        direct = runs["ascending/5"]
        if mode == "direct":
            need(pub == feed == 0 and checks == direct["pages"])
            need(carts == checks * 32 + direct["items"] * 6)
        else:
            width, order = mode.split("/")
            original = runs["old/100/all/5"]
            need(
                pub
                == (
                    original["pages"]
                    if order in ("old", "recent")
                    else 1
                    if peak
                    else stat["restarts"]
                )
            )
            need(0 <= checks <= original["checks"] <= checks * int(width))
            need(carts == checks * 32 + original["checks"] * 6)
            if order == "set":
                need(33 * pub <= feed <= 33 * pub + 2 * n)
            else:
                need(feed == pub * 32 + 2 * n)
        faster = measured[f"102400/8/{mode}"]
        need(record[:4] == faster[:4])
        need(short <= faster[4] and long <= faster[5])


def verify(data):
    base = trace.frozen()
    need(data["timeline"] == base["sha256"])
    need(sha256(PLAN.read_bytes()).hexdigest() == data["plan"] == PLAN_PIN)
    need(sha256(EXTRA.read_bytes()).hexdigest() == data["extension"] == EXTRA_PIN)
    need(set(data["gaps"]) == set(map(str, GAPS)))
    need(sha256(PRICE.read_bytes()).hexdigest() == data["price_plan"] == PRICE_PIN)
    prices.validate(data["paths"], base["kinds"]["D"])
    for step in GAPS:
        group = data["gaps"][str(step)]
        stat = group["stat"]
        peak = group["peak"]
        need(stat["restarts"] * step == END and 0 <= stat["empty"] < stat["restarts"])
        need(
            stat["drops"] == base["kinds"]["D"]
            and stat["windows"] == base["kinds"]["W"]
        )
        need(0 <= stat["missing"] <= stat["active"] <= stat["directPages"] * 100)
        need(0 < peak["at"] <= END and peak["at"] % step == 0)
        need(all(v <= stat[k] for k, v in peak["stat"].items()))
        for key, row in peak["cases"].items():
            need(all(v <= group["cases"][key][k] for k, v in row.items()))
        for key, row in peak["queue"].items():
            need(
                all(
                    v <= total
                    for v, total in zip(row, group["queue"][key], strict=True)
                )
            )
        verify_samples(group, step)
        verify_samples(peak, step, True)
    return data


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, metavar="LOCAL_TSV")
    args = parser.parse_args()
    data = frozen()
    if args.trace:
        need(derive(args.trace) == data)
    print("Independent gaps. All hits are modeled, never human receipts.")
    print("seconds restarts eligible(short,long) old-100-all-5(short,long) peak drops")
    for gap, g in data["gaps"].items():
        s = g["stat"]
        r = g["cases"]["old/100/all/5"]
        print(
            gap,
            s["restarts"],
            s["short"],
            s["long"],
            r["short"],
            r["long"],
            g["peak"]["stat"]["drops"],
        )
    print(
        "8-hour gaps, 100 KiB/s. pages, checks, public and verification bytes, short and long hits"
    )
    for k, v in data["gaps"]["28800"]["queue"].items():
        if k.startswith("102400/"):
            print(k, *v)


if __name__ == "__main__":
    main()
