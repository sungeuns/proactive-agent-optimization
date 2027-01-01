"""A causal screening audit for listing terms observed after a price cut."""

import json
import sys
from datetime import date
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-renew-droplease-prior-plan.ko.md"
OUT = ROOT / "results/catch-renew-droplease-prior.json"
PIN = "b6927f818e5fa2802279ef70ad274c172bd241978fb753bc5a0c1151385bff0c"
PERIODS = (1, 2, 3, 7)
STORES = {"colesDaily": (43, 1, (0, 205)), "wool": (22, 2, (1002, 1003))}
FILTERS = ("all", "ready7", "stable7", "seen", "prior", "joint")
FIELDS = (
    "n",
    "exact",
    "contradiction",
    "unknown",
    "cap",
    "capContradiction",
    "capUnknown",
    "off",
    "up",
    "down",
    "absent",
    "unclear",
    "gap",
    "offAndGap",
    "atEnd",
    "returned",
    "interruptedUnknown",
    "allPriced",
    "protect",
    "cap10",
    "honorCents",
    "cheaperCents",
    "excess",
    "observed",
)


def need(ok):
    if not ok:
        raise ValueError("inconsistent listing commitment evidence")


def priced(item):
    return item is not None and item > 0


def cut(before, now):
    return priced(before) and priced(now) and before > now


def screen(past, current, k):
    """The sole input at decision time is the observed prefix including today's cut."""
    need(k in PERIODS and len(past) >= 7 and cut(past[-1], current))
    selected = ["all"]
    ready = all(priced(x) for x in past[-7:])
    if ready:
        selected.append("ready7")
        if len(set(past[-7:])) == 1:
            selected.append("stable7")
    seen = False
    consecutive = 0
    for price in past:
        consecutive = consecutive + 1 if price == current else 0
        if consecutive >= k + 1:
            seen = True
            selected.append("seen")
            break
    if ready:
        for j in range(len(past) - k - 1, 0, -1):
            if cut(past[j - 1], past[j]):
                if all(past[z] == past[j] for z in range(j + 1, j + k + 1)):
                    selected.append("prior")
                    if seen:
                        selected.append("joint")
                break
    return selected


def outcomes(amount, future):
    """A missing row is None. An unclear row is 0. An explicitly off row is -1."""
    need(priced(amount) and future)
    missing = None in future
    unclear = 0 in future
    gap = missing or unclear
    off = -1 in future
    valid = [x for x in future if priced(x)]
    high = max([amount, *valid]) - amount
    low = amount - min([amount, *valid])
    up = high > 0
    down = low > 0
    bad = up or down or off
    capBad = up or off
    observed = 0
    for price in future:
        if price != amount:
            break
        observed += 1
    same = future[-1] == amount
    full = not off and not gap
    return {
        "n": 1,
        "exact": not bad and not gap,
        "contradiction": bad,
        "unknown": gap and not bad,
        "cap": not capBad and not gap,
        "capContradiction": capBad,
        "capUnknown": gap and not capBad,
        "off": off,
        "up": up,
        "down": down,
        "absent": missing,
        "unclear": unclear,
        "gap": gap,
        "offAndGap": off and gap,
        "atEnd": same,
        "returned": same and bad,
        "interruptedUnknown": same and gap and not bad,
        "allPriced": full,
        "protect": full and up,
        "cap10": full and high * 10 <= amount,
        "honorCents": high if full else 0,
        "cheaperCents": low if full else 0,
        "excess": full and down,
        "observed": observed,
    }


def blank():
    return {
        str(k): {
            "early": 0,
            "outside": 0,
            "earlyOutside": 0,
            "rows": {name: dict.fromkeys(FIELDS, 0) for name in (*FILTERS, "delayed")},
        }
        for k in PERIODS
    }


def update(out, past, now, future):
    for k in PERIODS:
        r = out[str(k)]
        if len(future) < k:
            r["outside"] += 1
            r["earlyOutside"] += int(len(past) < 7)
            continue
        if len(past) < 7:
            r["early"] += 1
            continue
        keys = screen(past, now, k)
        if k > 1 and future[0] == now:
            keys.append("delayed")
        actual = outcomes(now, future[:k])
        for key in keys:
            z = r["rows"][key]
            for v, n in actual.items():
                z[v] += n


def marked(previous, now):
    changes = both = 0
    for key, price in now.items():
        before = previous.get(key)
        if priced(price) and priced(before):
            both += 1
            changes += int(price > before)
    return both > 0 and 100 * changes >= both


def duration(markers, step):
    need(step in (1, 2))
    previous = list(reversed(markers[-7:]))
    upcoming = [(-lag * step) % 7 or 7 for lag, flag in enumerate(previous) if flag]
    return (min(upcoming) - 1) // step if upcoming else 1


def calendar_bucket():
    return {
        name: dict.fromkeys((*FIELDS, "promised", "kept"), 0)
        for name in (*map(str, range(1, 8)), "week", "weekReady")
    }


def compare(book, now, future, length, ready):
    for h in range(1, 8):
        offers = [str(h)]
        if length == h:
            offers.append("week")
            if ready:
                offers.append("weekReady")
        row = outcomes(now, future[:h])
        for name in offers:
            book[name]["promised"] += h
            book[name]["kept"] += h * row["exact"]
            for k, v in row.items():
                book[name][k] += v


def evaluate(days, step=1):
    out = blank()
    extra = calendar_bucket()
    markers = []
    total = 0
    for i in range(1, len(days)):
        markers.append(marked(days[i - 1], days[i]))
        k = duration(markers, step)
        for key, amount in days[i].items():
            if cut(days[i - 1].get(key), amount):
                total += 1
                past = [d.get(key) for d in days[:i]]
                future = [d.get(key) for d in days[i + 1 : i + 8]]
                update(out, past, amount, future)
                if i >= 7 and len(future) == 7:
                    compare(extra, amount, future, k, all(priced(x) for x in past[-7:]))
    return {"cuts": total, "terms": out, "calendar": extra}


def capture():
    from . import catch_renew_dropgate_prior as old
    from . import catch_renew_stockbell_data as base

    manifest = base.files()
    result = {
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "extension": sha256(
            PLAN.with_name("catch-renew-droplease-prior-extension.ko.md").read_bytes()
        ).hexdigest(),
        "groups": {},
    }
    prior = old.OUT.read_bytes()
    need(sha256(prior).hexdigest() == old.PIN)
    for name, (count, step, stores) in STORES.items():
        metas = manifest[name]
        source = json.loads(prior)["groups"][name]
        need(
            len(metas) == count
            and sha256(base.encode(metas)).hexdigest() == source["manifest"]
        )
        start = date.fromisoformat(metas[0]["day"])
        days = {s: [] for s in stores}
        size = 0
        for i, meta in enumerate(metas):
            need((date.fromisoformat(meta["day"]) - start).days == step * i)
            blob = (ROOT / "artifacts" / meta["file"]).read_bytes()
            need(len(blob) <= 524288 and sha256(blob).hexdigest() == meta["sha256"])
            parsed, n = old.load(blob, name == "wool", stores, base)
            size += n
            for store, panel in parsed.items():
                days[store].append(
                    {
                        key: x.price if x.ready(0) else -1 if x.status == -1 else 0
                        for key, x in panel.items()
                    }
                )
        need(size == source["lines"])
        group = {
            "days": count,
            "interval": step,
            "manifest": source["manifest"],
            "lines": size,
            "stores": {},
        }
        for store, history in days.items():
            trace = evaluate(history, step)
            baseline = source["stores"][str(store)]["tables"]["solo"]
            need(trace["cuts"] == baseline["starts"])
            for k, win in trace["terms"].items():
                need(win["outside"] == baseline["wakes"][k]["outside"])
            group["stores"][str(store)] = trace
        result["groups"][name] = group
    return result


def verify_bucket(z, k):
    need(z.keys() == set(FIELDS) and all(type(n) is int and n >= 0 for n in z.values()))
    n = z["n"]
    need(n == z["exact"] + z["contradiction"] + z["unknown"])
    need(n == z["cap"] + z["capContradiction"] + z["capUnknown"])
    need(
        z["exact"]
        <= z["cap"]
        <= z["allPriced"]
        == n - z["off"] - z["gap"] + z["offAndGap"]
    )
    need(z["allPriced"] == z["cap"] + z["protect"])
    need(max(z["up"], z["off"]) <= z["capContradiction"] <= z["up"] + z["off"])
    need(
        max(z["capContradiction"], z["down"])
        <= z["contradiction"]
        <= z["capContradiction"] + z["down"]
    )
    need(z["unknown"] <= z["capUnknown"] <= z["gap"] <= n)
    need(max(z["absent"], z["unclear"]) <= z["gap"] <= z["absent"] + z["unclear"])
    need(z["offAndGap"] <= min(z["off"], z["gap"]))
    need(z["atEnd"] == z["exact"] + z["returned"] + z["interruptedUnknown"])
    need(
        z["returned"] <= z["contradiction"] and z["interruptedUnknown"] <= z["unknown"]
    )
    need(z["cap"] <= z["cap10"] <= z["allPriced"])
    if k is not None:
        need(
            z["observed"] >= k * z["exact"]
            and z["observed"] <= (k - 1) * n + z["exact"]
        )
    need(
        z["protect"] <= min(z["up"], z["honorCents"])
        and z["excess"] <= min(z["down"], z["cheaperCents"])
    )
    need(
        bool(z["protect"]) == bool(z["honorCents"])
        and bool(z["excess"]) == bool(z["cheaperCents"])
    )
    if k == 1:
        need(z["exact"] == z["atEnd"] and z["observed"] == z["exact"])


def verify(d):
    need(d["groups"].keys() == STORES.keys())
    for name, (count, step, stores) in STORES.items():
        source = d["groups"][name]
        need(source["days"] == count and source["interval"] == step)
        need(source["lines"] > 0 and set(source["stores"]) == set(map(str, stores)))
        for summary in source["stores"].values():
            need(set(summary["terms"]) == set(map(str, PERIODS)))
            previous = summary["cuts"]
            warm = None
            for k in PERIODS:
                term = summary["terms"][str(k)]
                need(
                    all(
                        type(term[key]) is int and term[key] >= 0
                        for key in ("early", "outside", "earlyOutside")
                    )
                )
                if warm is None:
                    warm = term["early"] + term["earlyOutside"]
                need(
                    warm == term["early"] + term["earlyOutside"]
                    and term["earlyOutside"] <= term["outside"]
                )
                rows = term["rows"]
                need(rows.keys() == {*FILTERS, "delayed"})
                control = rows["all"]
                need(summary["cuts"] == term["early"] + term["outside"] + control["n"])
                need(control["exact"] <= previous)
                previous = control["exact"]
                for z in rows.values():
                    verify_bucket(z, k)
                    need(all(z[key] <= control[key] for key in FIELDS))
                for child, parent in (
                    ("stable7", "ready7"),
                    ("prior", "ready7"),
                    ("joint", "seen"),
                    ("joint", "prior"),
                ):
                    need(all(rows[child][key] <= rows[parent][key] for key in FIELDS))
                delayed = rows["delayed"]
                if k > 1:
                    need(
                        delayed["exact"] == control["exact"]
                        and delayed["observed"] >= delayed["n"]
                    )
                else:
                    need(delayed["n"] == 0)
            calendar = summary["calendar"]
            need(calendar.keys() == calendar_bucket().keys())
            ceiling = 0
            base = summary["terms"]["7"]["rows"]["all"]
            for h in range(1, 8):
                row = calendar[str(h)]
                need(row["n"] == base["n"] and row["promised"] == h * row["n"])
                need(row["kept"] == h * row["exact"])
                ceiling += row["exact"]
                need(row["observed"] == ceiling)
            need(all(base[f] == calendar["7"][f] for f in FIELDS))
            for kind, row in calendar.items():
                need(row.keys() == set(FIELDS) | {"promised", "kept"})
                verify_bucket(
                    {f: row[f] for f in FIELDS}, int(kind) if kind.isnumeric() else None
                )
                need(all(type(row[f]) is int for f in ("promised", "kept")))
                need(
                    row["n"] <= base["n"]
                    and row["n"] <= row["promised"] <= row["n"] * 7
                )
                need(
                    row["exact"]
                    <= row["kept"]
                    <= row["observed"]
                    <= min(ceiling, row["promised"])
                )
                need(row["observed"] <= row["promised"] - row["n"] + row["exact"])
            need(
                all(v <= calendar["week"][f] for f, v in calendar["weekReady"].items())
            )


def main(args):
    need(args in ([], ["--raw"]))
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    result = json.loads(raw)
    verify(result)
    if args:
        need(capture() == result)
    for group in result["groups"].values():
        for s, series in group["stores"].items():
            for k in PERIODS:
                control = series["terms"][str(k)]["rows"]["all"]
                print(
                    s,
                    k * group["interval"],
                    "days",
                    *(control[x] for x in ("n", "exact", "contradiction", "unknown")),
                )


if __name__ == "__main__":
    main(sys.argv[1:])
