"""Reconstruct first strictly cheaper observations under actual receiver schedules."""

import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict

from tools.sale_times import require

from . import pricewindow_panel as panel
from .pricewindow_retry import signals

OUT = panel.OUT.with_name("since-panel.json")
PIN = "e9d15d78bf200257eb1b09e6985fada2adf7e3d247efefebac151ce36506f4ee"
START, END = panel.START, panel.END
DAILY = ("full", "w14", "prior2", "signup", "union")
PAIR = ("diff", "down", "since", "intersect", "prefix", "known", "patch")
SELECT = {"adaptive": ("full", "diff"), "candidate": ("w14", "patch")}
METHODS = (*DAILY, *PAIR[:-1], *SELECT)
WEAK = ("down", "prior2")


def schedules():
    plans = {}
    for step in (1, 3, 7):
        for phase in range(1, step + 1):
            plans[f"{step}-{phase}"] = (list(range(START + phase, END + 1, step)), None)
    for lost in range(START + 1, END + 1):
        plans[f"loss-{lost}"] = (list(range(START + 1, END + 1)), lost)
    return plans


def path(visits, lost):
    previous = START
    for day in visits:
        yield previous, day
        if day != lost:
            previous = day


def select(days, a, t, window):
    """Threshold public only for 'known'. All other rows use public day states."""
    require(START <= a < t <= END)
    old, now, registered = days[a], days[t], days[START]
    down = {k: v for k, v in now.items() if v < old.get(k, 0)}
    returned = {k: v for k, v in now.items() if k not in old}
    short = {k: v for k, v in returned.items() if k in window}
    prefix = {
        k: v for k, v in short.items() if any(r.get(k, 0) > v for r in days[t - 14 : a])
    }
    known = {
        k: v
        for k, v in now.items()
        if v < registered.get(k, 0) and old.get(k, registered[k]) >= registered[k]
    }
    # A decline against a is itself a witness in the 14-day window.
    require(
        down.keys() <= window.keys() and known.keys() <= down.keys() | prefix.keys()
    )
    return {
        "down": down,
        "since": down | returned,
        "intersect": down | short,
        "prefix": down | prefix,
        "known": known,
    }


def message(catalog, a, t, name, data):
    # Union and pairwise filters contain only today's fresh rows. No history leaves here.
    payload = [t, a, name, [[*catalog[k], data[k]] for k in sorted(data)]]
    body = gzip.compress(
        json.dumps(payload, separators=(",", ":")).encode(), compresslevel=6, mtime=0
    )
    require(json.loads(gzip.decompress(body)) == payload)
    return [len(data), len(body)]


def remainder(w14, daily):
    extra = {k: v for k, v in w14.items() if k not in daily}
    require((daily | extra) == w14 and daily.keys().isdisjoint(extra))
    return extra


def encode(catalog, days):
    shared = signals(days)
    used = defaultdict(set)
    for visits, lost in schedules().values():
        for a, t in path(visits, lost):
            used[t].add(a)
    snapshots = {}
    pairs = {}
    tags = {
        "diff": "dif",
        "down": "dwn",
        "since": "new",
        "intersect": "pre",
        "prefix": "pre",
        "known": "reg",
        "patch": "pat",
    }
    for t in sorted(used):
        now = days[t]
        day = shared[t]
        day["signup"] = {k: v for k, v in now.items() if v < days[START].get(k, 0)}
        snapshots[str(t)] = {
            key: message(catalog, 0, t, key, now if key == "full" else day[key])
            for key in DAILY
            if key != "union"
        }
        union = {}
        for a in sorted(used[t]):
            fields = select(days, a, t, day["w14"])
            union.update(fields["prefix"])
            if a == t - 1:
                tail = remainder(day["w14"], fields["prefix"])
                snapshots[str(t)]["rest"] = message(catalog, a, t, "ext", tail)
            fields["diff"] = panel.prior.difference(days[a], now)
            require(panel.apply(days[a], fields["diff"]) == now)
            if a != START:
                fields["patch"] = panel.prior.difference(shared[a]["w14"], day["w14"])
                require(panel.apply(shared[a]["w14"], fields["patch"]) == day["w14"])
            pairs[f"{a}-{t}"] = {
                k: message(catalog, a, t, tags[k], v) for k, v in fields.items()
            }
        require(union.keys() <= day["w14"].keys())
        snapshots[str(t)]["union"] = message(catalog, 0, t, "uni", union)
    return {
        "setup": message(catalog, 0, START, "full", days[START]),
        "days": snapshots,
        "pairs": pairs,
    }, shared


def assess(days, shared, visits, lost):
    seen = set()
    caught = {k: set() for k in WEAK}
    counts = Counter()
    active = []
    for a, t in path(visits, lost):
        active.append(len(days[START]) - len(seen))
        if t == lost:
            continue
        eligible = shared[t]["signup"].keys()
        fresh = eligible - seen
        chosen = select(days, a, t, shared[t]["w14"])
        require(fresh <= chosen["known"].keys() and fresh <= chosen["prefix"].keys())
        counts["first"] += len(fresh)
        counts["missing_base"] += len(fresh - days[a].keys())
        for k in fresh:
            old = days[t - 1].get(k)
            p = days[t][k]
            status = (
                "gap"
                if old is None
                else "up"
                if p > old
                else "same"
                if p == old
                else "down_today"
            )
            counts[status] += 1
        for mode, rows in [("down", chosen["down"]), ("prior2", shared[t]["prior2"])]:
            counts[mode + "_exact"] += len(fresh & rows.keys())
            caught[mode].update(eligible & rows.keys())
        seen.update(fresh)
    for mode in WEAK:
        counts[mode + "_later"] = len(caught[mode]) - counts[mode + "_exact"]
        counts[mode + "_never"] = len(seen) - len(caught[mode])
    require(counts["first"] == len(seen))
    return {"active": active, "score": dict(counts)}


def measure(month):
    catalog, days, _ = panel.load(month)
    print(month, "loaded", flush=True)
    data, shared = encode(catalog, days)
    data["plans"] = {
        label: assess(days, shared, *spec) for label, spec in schedules().items()
    }
    print(month, "priced", flush=True)
    return data


def capture():
    return {
        "pins": panel.prior.PINS,
        "months": {m: measure(m) for m in panel.prior.PINS},
    }


def resolve(month, a, t, method):
    if method in SELECT:
        full, delta = SELECT[method]
        if method == "candidate" and a == START:
            return resolve(month, a, t, full)
        options = [resolve(month, a, t, k) for k in (full, delta)]
        return min(options, key=lambda x: x[2])
    shared = method in DAILY
    source = month["days"][str(t)] if shared else month["pairs"][f"{a}-{t}"]
    rows, size = source[method]
    return (method, 0 if shared else a, t), rows, size


def split(month, a, t):
    yield "daily", month["pairs"][f"{t - 1}-{t}"]["prefix"]
    if a != t - 1:
        yield "rest", month["days"][str(t)]["rest"]


def group(months, names):
    plans = schedules()
    required = set()
    published = {m: {} for m in METHODS}
    counts = Counter()
    divided, files = Counter(), {}
    costs = {m: Counter() for m in METHODS}
    for month, record in months.items():
        for name in names:
            attempts, lost = plans[name]
            state = record["plans"][name]
            counts.update(state["score"])
            counts["setup"] += record["setup"][1]
            counts["registrations"] += record["setup"][0]
            counts["attempts"] += len(attempts)
            for (a, t), active in zip(
                path(attempts, lost), state["active"], strict=True
            ):
                required.add((month, a, t))
                for tag, (rows, n) in split(record, a, t):
                    files[month, t, tag] = n
                    divided["requests"] += 1
                    divided["empty"] += int(rows == 0)
                    divided["sent"] += n
                    divided["received"] += n * int(t != lost)
                    divided["one_item_sent"] += n * active
                for mode in METHODS:
                    key, rows, n = resolve(record, a, t, mode)
                    published[mode][month, key] = n
                    c = costs[mode]
                    c["sent"] += n
                    c["received"] += n * int(t != lost)
                    c["rows"] += rows
                    if mode not in WEAK:
                        c["one_item_sent"] += n * active
    counts["variants"] = len(required)
    divided["server_files"] = len(files)
    divided["server_bytes"] = sum(files.values())
    divided["extra_requests"] = divided["requests"] - counts["attempts"]
    divided["saved_bytes"] = costs["w14"]["sent"] - divided["sent"]
    if divided["extra_requests"]:
        divided["break_even"] = round(
            divided["saved_bytes"] / divided["extra_requests"], 3
        )
    costs["split"] = divided
    for mode, body in published.items():
        c = costs[mode]
        c["server_bytes"] = sum(body.values())
        c["server_files"] = len(body)
    return {"counts": dict(counts), "costs": {k: dict(v) for k, v in costs.items()}}


def summary(months):
    plans = schedules()
    cohorts = {
        k: [n for n in plans if n.startswith(k + "-")] for k in ("1", "3", "7", "loss")
    }
    cohorts["ordinary"] = [n for n in plans if not n.startswith("loss-")]
    cohorts["all"] = list(plans)
    cohorts["miss22"] = ["loss-22"]
    return {k: group(months, names) for k, names in cohorts.items()}


def verify(data):
    require(
        data["pins"] == panel.prior.PINS
        and set(data["months"]) == set(panel.prior.PINS)
    )
    require(data["summary"] == summary(data["months"]))
    raw = panel.OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == panel.PIN)
    prior = panel.verify(json.loads(raw))
    expected = {f"{a}-{t}" for spec in schedules().values() for a, t in path(*spec)}
    for m, v in data["months"].items():
        baseline = prior["months"][m]
        require(set(v["plans"]) == set(schedules()) and set(v["pairs"]) == expected)
        require(
            v["setup"]
            == [
                baseline["score"]["one"]["registered"],
                baseline["days"][0]["codes"]["setup"],
            ]
        )
        for old in baseline["days"][1:]:
            d = v["days"][str(old["day"])]
            require(d["full"] == [old["observed"], old["codes"]["full"]])
            require(d["w14"] == [old["sent"]["w14"], old["codes"]["w14"]])
        for key, r in v["pairs"].items():
            a, t = map(int, key.split("-"))
            d = v["days"][str(t)]
            require(
                0
                <= r["down"][0]
                <= r["prefix"][0]
                <= r["intersect"][0]
                <= r["since"][0]
                <= r["diff"][0]
            )
            require(r["known"][0] <= min(r["prefix"][0], d["signup"][0]))
            require(r["intersect"][0] <= d["w14"][0] and r["since"][0] <= d["full"][0])
            require(a != t - 1 or r["prefix"] == r["intersect"])
            if a == t - 1:
                require(r["prefix"][0] + d["rest"][0] == d["w14"][0])
                require(d["rest"][0] >= 0 and d["rest"][1] > 0)
            require(r["prefix"][0] <= d["union"][0] <= d["w14"][0])
            require(a != START or r["known"][0] == d["signup"][0])
            require(all(isinstance(n, int) and n > 0 for _, n in r.values()))
        for name, record in v["plans"].items():
            s = Counter(record["score"])
            require(
                s["first"] == sum(s[k] for k in ("gap", "up", "same", "down_today"))
            )
            require(s["first"] <= baseline["score"]["one"]["first"])
            require(s["missing_base"] == s["first"] - s["down_exact"])
            require(record["active"] == sorted(record["active"], reverse=True))
            require(
                record["active"][0] == v["setup"][0]
                and record["active"][-1] >= v["setup"][0] - s["first"]
            )
            for mode in WEAK:
                require(
                    s["first"]
                    == sum(
                        s[mode + suffix] for suffix in ("_exact", "_later", "_never")
                    )
                )
            if name == "1-1":
                require(s["first"] == baseline["score"]["one"]["first"])
            if name.startswith("loss-") and name[5:] in baseline["first_loss"]:
                lost = baseline["first_loss"][name[5:]]
                require(
                    s["first"]
                    == baseline["score"]["one"]["first"] - lost["all_w14_missing"]
                )
                require(s["prior2_exact"] == s["first"])
    return data


def build():
    data = capture()
    data["summary"] = summary(data["months"])
    return verify(data)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    mode = args.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--replay", action="store_true")
    flags = args.parse_args()
    if flags.write:
        OUT.write_text(json.dumps(build(), indent=2, sort_keys=True) + "\n")
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    print("Since panel", digest)
    if not flags.write:
        require(digest == PIN)
    saved = verify(json.loads(raw))
    if flags.replay:
        require(saved == build())


if __name__ == "__main__":
    main()
