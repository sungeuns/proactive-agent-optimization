"""Paired pre-expiry observation experiment. Only aggregate counts survive."""

import argparse
import json
from collections import Counter, deque
from pathlib import Path

from tools.sale_times import require, unique

from . import signpost_window as visits
from .fold import digest

prior = visits.prior
old = prior.old
OUT = visits.OUT.with_name("doorway-transfer.json")
PLAN = prior.PLAN.with_name("doorway-transfer-plan.ko.md")
PIN = "559630738ab7757f0db5618e17ad9d78f975d2232912d97fbc8c8e1586db7686"
RATES = visits.RATES
CAMPAIGNS = {
    "week": (28, 56, 10),
    "day": (28, 32, 10),
    "slot": (28, 29, 10),
    "immediate": (0, 1, 10),
    "unchanged": (28, 56, 0),
}
METHODS = (
    "inline",
    "native",
    "page",
    "reverse",
    "descriptor",
    "bootstrap",
    "short",
    "short_page",
    "day",
    "day_page",
)
LIMITED = tuple("one_" + m for m in METHODS if m not in ("page", "reverse"))
TOTALS = ("owners", "watches", "early", "eligible", "single", "multi", "short", "day")
MEASURES = (
    "reads",
    "quotes",
    "first",
    "later",
    "miss",
    "no_route",
    "single_hits",
    "multi_hits",
    "gain_first",
    "loss_first",
    "gain_page",
    "loss_page",
)


def paths(slots, start, end, discount):
    return [
        {
            sku: p * (100 - discount) // 100 if start <= tick < end else p
            for sku, p in row.items()
        }
        for tick, row in enumerate(slots)
    ]


def cohort(panel, natural):
    people, daily, _ = panel
    out = []
    for owner, times in natural.items():
        choices = old.enroll({owner: people[owner]}, daily)
        if not choices:
            continue
        [(draw, watches)] = choices
        caps = {k: limit for k, limit, _ in watches}
        require(0 < len(caps) == len(watches) <= 50)
        out.append((draw, prior.SIGNUP - max(times), caps))
    return out


def read(caps, books, stop, method):
    """One catalog/page/description read per turn plus at most one quote per selected item."""
    require(0 < len(caps) <= 50)
    one = method.startswith("one_")
    method = method.removeprefix("one_")
    if method == "absent":
        return {}, 0, 0
    require(
        method in ("page", "reverse", "inline", "native", "descriptor", "bootstrap")
    )
    pending = deque(sorted(caps, reverse=method == "reverse"))
    found = {}
    reads = quotes = 0
    for t in range(stop):
        if not pending:
            break
        reads += 1
        if method == "descriptor" and t == 0:
            continue
        page = method in ("page", "reverse") or (method == "bootstrap" and t == 0)
        size = 1 if page else len(pending)
        for _ in range(size):
            sku = pending.popleft()
            value = books[sku].get(t)
            if value is not None and value[0] <= caps[sku]:
                quotes += 1
                if value[1] <= caps[sku]:
                    found[sku] = t
                    if one:
                        break
                    continue
                if one:
                    pending.append(sku)
                    break
            pending.append(sku)
    return found, reads, quotes


def routes(age):
    require(0 < age <= prior.SIGNUP)
    modes = {m: m for m in METHODS}
    for name, ttl in (("short", 1800), ("day", 86400)):
        modes[name] = "inline" if age < ttl else "absent"
        modes[name + "_page"] = "inline" if age < ttl else "page"
    for key in LIMITED:
        modes[key] = "one_" + modes[key.removeprefix("one_")]
    return modes


def trial(age, caps, books, start, stop):
    due = {}
    early = 0
    for sku, cap in caps.items():
        first = min(
            (t for t, (_, amount) in books[sku].items() if t < stop and amount <= cap),
            default=None,
        )
        if first is not None:
            if first < start:
                early += 1
            else:
                due[sku] = first
    n = len(due)
    single = len(caps) == 1
    base = {
        "owners": 1,
        "watches": len(caps),
        "early": early,
        "eligible": n,
        "single": n if single else 0,
        "multi": 0 if single else n,
        "short": int(age < 1800),
        "day": int(age < 86400),
    }
    mapping = routes(age)
    runs = {method: read(caps, books, stop, method) for method in set(mapping.values())}
    page = runs["page"][0]
    on_time = {k for k, t in due.items() if page.get(k) == t}
    results = {}
    for name, method in mapping.items():
        found, reads, quotes = runs[method]
        require(all(found.get(sku, t) >= t for sku, t in due.items()))
        hits = found.keys() & due.keys()
        timely = {k for k in hits if found[k] == due[k]}
        exact = len(timely)
        results[name] = {
            "reads": reads,
            "quotes": quotes,
            "first": exact,
            "later": len(hits) - exact,
            "miss": n - len(hits),
            "no_route": n if method.removeprefix("one_") == "absent" else 0,
            "single_hits": len(hits) if single else 0,
            "multi_hits": 0 if single else len(hits),
            "gain_first": len(timely - on_time),
            "loss_first": len(on_time - timely),
            "gain_page": len(hits - page.keys()),
            "loss_page": len((page.keys() & due.keys()) - hits),
        }
    require(results["inline"]["first"] == n and results["native"] == results["inline"])
    return base, results


def fresh():
    return {
        "base": Counter(dict.fromkeys(TOTALS, 0)),
        "methods": {k: Counter(dict.fromkeys(MEASURES, 0)) for k in METHODS + LIMITED},
    }


def accumulate(dst, base, methods):
    dst["base"].update(base)
    for key, rec in methods.items():
        dst["methods"][key].update(rec)


def window(panel, natural):
    users = cohort(panel, natural)
    items = {k for _, _, caps in users for k in caps}
    free = {k for k in items if old.pool.assignment("unsignalled-products", k)[0] < 5}
    data = {str(r): {} for r in RATES}
    for name, (start, stop, discount) in CAMPAIGNS.items():
        slots = paths(panel[2][:stop], start, stop, discount)
        books = {
            k: {
                t: (lo, total)
                for t, lo, _, total, *_ in old.basis.announcements(
                    slots, k, k in free, 0, 1
                )
            }
            for k in items
        }
        for r in RATES:
            data[str(r)][name] = fresh()
        for draw, age, caps in users:
            base, methods = trial(age, caps, books, start, stop)
            for r in RATES:
                if draw < r:
                    accumulate(data[str(r)][name], base, methods)
    return data


def sources():
    return {
        p.name: digest(p)
        for p in (
            PLAN,
            visits.OUT,
            prior.OUT,
            prior.booth.OUT,
            Path(prior.__file__),
            Path(old.__file__),
            Path(old.basis.__file__),
        )
    }


def build(path):
    panels, counts = old.panels(path)
    raw = prior.views(path)
    require(digest(path) == old.SHA)
    return {
        "source": old.SHA,
        "data": counts,
        "sources": sources(),
        "windows": {date: window(panel, raw[date]) for date, panel in panels.items()},
    }


def totals(data, rate=10, campaign="week"):
    result = fresh()
    for w in data["windows"].values():
        r = w[str(rate)][campaign]
        accumulate(result, r["base"], r["methods"])
    return result["base"], result["methods"]


def check(data):
    timing = visits.load()
    reference = prior.booth.load()
    require(
        data["source"] == old.SHA
        and data["data"] == timing["data"]
        and data["sources"] == sources()
    )
    require(set(data["windows"]) == set(timing["windows"]))
    for date, win in data["windows"].items():
        require(set(win) == set(map(str, RATES)))
        for r, scenes in win.items():
            tt = timing["windows"][date][r]
            require(set(scenes) == set(CAMPAIGNS))
            for scene, rec in scenes.items():
                b, methods = rec["base"], rec["methods"]
                require(
                    set(b) == set(TOTALS) and set(methods) == set(METHODS + LIMITED)
                )
                require(all(type(v) is int and v >= 0 for v in b.values()))
                require(b["owners"] == tt["owners"])
                require(
                    b["eligible"]
                    == b["single"] + b["multi"]
                    <= b["watches"] - b["early"]
                )
                for i, key in ((0, "short"), (2, "day")):
                    require(b[key] == tt["within"][i] - tt["boundary"][i])
                ctl = prior.booth.totals(
                    reference, 0 if scene == "unchanged" else 10, int(r), date=date
                )
                require(b["watches"] == ctl["pairs"])
                if scene in ("week", "unchanged"):
                    require(b["eligible"] + b["early"] <= ctl["first"])
                require(
                    methods["inline"] == methods["native"]
                    and methods["inline"]["first"] == b["eligible"]
                )
                page = methods["page"]
                for key, row in methods.items():
                    require(
                        set(row) == set(MEASURES)
                        and all(type(n) is int and n >= 0 for n in row.values())
                    )
                    hits = row["first"] + row["later"]
                    require(
                        hits + row["miss"] == b["eligible"]
                        and row["no_route"] <= row["miss"]
                    )
                    require(row["single_hits"] + row["multi_hits"] == hits)
                    require(
                        row["single_hits"] <= b["single"]
                        and row["multi_hits"] <= b["multi"]
                    )
                    require(
                        hits >= 0
                        and page["miss"] - row["miss"]
                        == row["gain_page"] - row["loss_page"]
                    )
                    require(hits <= row["quotes"] <= b["watches"] * CAMPAIGNS[scene][1])
                    require(row["reads"] <= b["owners"] * CAMPAIGNS[scene][1])
                    require(
                        row["first"] - page["first"]
                        == row["gain_first"] - row["loss_first"]
                    )
                    if key in LIMITED:
                        require(row["quotes"] <= row["reads"])
                    if key in ("short", "day"):
                        require(row["no_route"] == row["miss"])
                    elif key in ("one_short", "one_day"):
                        require(row["no_route"] == methods[key[4:]]["no_route"])
                    else:
                        require(row["no_route"] == 0)
                require(methods["one_inline"] == methods["one_native"])
                require(page["single_hits"] == b["single"])
                require(methods["short"]["first"] <= methods["day"]["first"])
                require(methods["short_page"]["miss"] <= page["miss"])
                require(methods["day_page"]["miss"] <= methods["short_page"]["miss"])
                require(methods["bootstrap"]["loss_page"] == 0)


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def report(data):
    for r in RATES:
        for scene in CAMPAIGNS:
            b, m = totals(data, r, scene)
            print(r, scene, dict(b))
            print(
                "method: first / later / missed / single hits / multi hits / reads / quotes"
            )
            for key, v in m.items():
                print(
                    key,
                    *(
                        v[k]
                        for k in (
                            "first",
                            "later",
                            "miss",
                            "single_hits",
                            "multi_hits",
                            "reads",
                            "quotes",
                        )
                    ),
                )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--electronics", type=Path)
    args = parser.parse_args()
    data = load()
    if args.electronics:
        require(build(args.electronics) == data)
    report(data)


if __name__ == "__main__":
    main()
