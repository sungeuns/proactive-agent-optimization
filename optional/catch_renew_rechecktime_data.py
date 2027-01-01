"""Offline, non-commercial research on aggregate replay of synthetic stock holds."""

import argparse
import csv
import gzip
import json
from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from hashlib import file_digest, sha256
from itertools import groupby, pairwise
from multiprocessing import get_context
from pathlib import Path
from zipfile import ZipFile

from . import catch_renew_pressure as orders
from . import catch_renew_relaycart_history as carts

ROOT = orders.ROOT
OUT = ROOT / "results/measured/catch-renew-rechecktime-data.json"
PLAN = ROOT / "research/catch-renew-rechecktime-data-plan.ko.md"
PIN = "7733f92cd127ab0bdeee18628935c5e46b9e4c8cad61bf66e0a9bae5452d6a40"
STOCK = 4
DAY = 86400
EXTRA = 15
DAYS = (1, 6, 11, 16, 21, 26)
NEXT = tuple(d + 1 for d in DAYS)
WINDOWS = {"olist": 3600, "cosmetics": 300, "electronics": 300}
SCENES = (
    "quiet",
    "inflow",
    "cancel",
    "extend",
    "one",
    "two",
    "four",
    "half",
    "boundary",
    "needSeveral",
)
POLICIES = (
    "once",
    "first",
    "due1",
    "due5",
    "due30",
    "signal",
    "fixed1",
    "fixed5",
    "fixed30",
    "fixed60",
    "onceDue",
    "final",
    "guard5",
    "guard30",
)
FIELDS = ("checks", "hit", "early", "wait", "empty", "firstFail", "notices")
MARKS = (
    "trials",
    "possible",
    "needSeveral",
    "units",
    "arrivals",
    "admitted",
    "freeSeconds",
    "immediate",
)
BR = orders.SOURCES["br"]


def check(condition):
    if not condition:
        raise ValueError("Check the stock replay, aggregate counts or source archives")


def digest(data):
    return sha256(data).hexdigest()


def sources():
    raw = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(raw.count(tag) == 1)
    return {
        "script": digest(raw.replace(tag, b"PIN = " + b'""')),
        "plan": digest(PLAN.read_bytes()),
        "readers": {
            m.__name__: digest(Path(m.__file__).read_bytes()) for m in (orders, carts)
        },
        "olist": {k: v for k, v in BR.items() if k != "start"}
        | {
            "changes": "Order, seller and product line counts with synthetic quantities, holds, interventions and deadlines. Non-commercial aggregate adaptation licensed CC BY-NC-SA 4.0."
        },
        "events": carts.credit()
        | {
            "use": "Research only. Selected cart additions, duplicate filtering, aggregate simulated competition and deadlines. No event rows or identifiers redistributed."
        },
        "capacity": STOCK,
        "expirySeconds": WINDOWS,
        "extra": EXTRA,
        "calendarDays": list(DAYS),
        "validationDays": list(NEXT),
    }


def stock(holds):
    return STOCK - sum(q for _, q in holds)


def due(holds, count):
    """Earliest possible time from currently observed expirations, when blocked."""
    free = stock(holds)
    check(type(count) is int and 0 <= free < count <= STOCK)
    check(all(type(e) is int and e > 0 and type(q) is int and q > 0 for e, q in holds))
    check(all(a[0] <= b[0] for a, b in pairwise(holds)))
    for end, units in holds:
        free += units
        if free >= count:
            return end
    raise ValueError("No feasible quantity")


def admit(holds, now, quantities, ttl):
    accepted = 0
    free = stock(holds)
    for q in quantities:
        check(type(q) is int and q > 0)
        if q <= free:
            holds.append((now + ttl, q))
            free -= q
            accepted += 1
    holds.sort()
    return accepted


def anchor(entries, ttl):
    """First overlapping accepted holds with distinct expirations on this SKU-day."""
    holds = []
    for t, events in groupby(entries, key=lambda x: x[0]):
        if t + ttl + EXTRA > DAY:
            return None
        holds = [entry for entry in holds if entry[0] > t]
        added = admit(holds, t, (q for _, q in events), ttl)
        if added and t >= ttl and holds[0][0] < holds[-1][0]:
            return t, tuple(holds)
    return None


def trajectory(start, initial, entries, ttl, scenario):
    """Generate all state changes independently of the chosen checking policy."""
    check(scenario in ("quiet", "inflow", "cancel", "extend") and ttl > 2)
    check(initial and all(start < e <= start + ttl and q > 0 for e, q in initial))
    check(stock(initial) >= 0 and list(initial) == sorted(initial))
    stop = start + ttl + EXTRA
    holds = list(initial)
    rows = [(start, initial)]
    later = defaultdict(list)
    if scenario != "quiet":
        for t, q in entries:
            if start < t < stop:
                later[t].append(q)
    notice = start + ttl // 3 if scenario in ("cancel", "extend") else None
    moments = set(later) | {end for end, _ in holds} | {t + ttl for t in later}
    if notice is not None:
        moments.add(notice)
        moments.add(start + ttl + ttl // 2)
    accepted = 0
    for now in sorted(moments):
        if now >= stop:
            break
        holds = [entry for entry in holds if entry[0] > now]
        if now == notice:
            if scenario == "cancel":
                holds = [r for r in holds if r[0] != start + ttl]
            else:
                holds = [(e + ttl // 2 if e == start + ttl else e, q) for e, q in holds]
        accepted += admit(holds, now, later.get(now, ()), ttl)
        if tuple(holds) != rows[-1][1]:
            rows.append((now, tuple(holds)))
    alert = (notice, scenario) if notice is not None else None
    return rows, alert, sum(map(len, later.values())), accepted


def intervals(rows, want, stop):
    spans = []
    for i, (t, holds) in enumerate(rows):
        if t >= stop:
            break
        if stock(holds) < want:
            continue
        end = min(rows[i + 1][0], stop) if i + 1 < len(rows) else stop
        if spans and spans[-1][1] == t:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((t, end))
    return spans


def fixed(start, stop, spans, period):
    """Count all checks including failed checks, without stepping through empty seconds."""
    for a, b in spans:
        when = ((a + period - 1) // period) * period
        if when < b:
            return when, when // period - start // period, 0
    return None, (stop - 1) // period - start // period, 0


def scheduled(rows, want, stop, policy, notice):
    now, holds = rows[0]
    checks = notices = 0
    guarded = policy in ("guard5", "guard30")
    quantum = {"due5": 5, "due30": 30, "guard5": 5, "guard30": 30}.get(policy, 1)
    if policy == "final":
        when = stop - 1
        if when <= now:
            return None, 0, 0
        i = bisect_right(rows, when, key=lambda r: r[0]) - 1
        return (when if stock(rows[i][1]) >= want else None), 1, 0
    while True:
        expiry = holds[0][0] if policy in ("once", "first") else due(holds, want)
        when = ((expiry + quantum - 1) // quantum) * quantum
        if guarded and expiry < stop <= when:
            when = stop - 1
        if (
            notice is not None
            and now < notice[0] < min(when, stop)
            and (policy == "signal" or guarded and notice[1] == "cancel")
        ):
            when = notice[0]
            notices += 1
        if when >= stop:
            break
        check(when > now)
        now = when
        i = bisect_right(rows, now, key=lambda r: r[0]) - 1
        holds = rows[i][1]
        checks += 1
        if stock(holds) >= want:
            return now, checks, notices
        if policy in ("once", "onceDue"):
            break
    return None, checks, notices


def blank():
    return {
        **dict.fromkeys(MARKS, 0),
        **{k: dict.fromkeys(FIELDS, 0) for k in POLICIES},
    }


def compare(trace, want, stop):
    rows, notice, arrivals, admitted = trace
    now, holds = rows[0]
    check(type(want) is int and 1 <= want <= STOCK and now < stop)
    output = blank()
    if stock(holds) >= want:
        output["immediate"] = 1
        return output
    spans = intervals(rows, want, stop)
    possible = bool(spans)
    output.update(
        trials=1,
        possible=int(possible),
        needSeveral=int(due(holds, want) > holds[0][0]),
        units=STOCK - stock(holds),
        arrivals=arrivals,
        admitted=admitted,
        freeSeconds=sum(b - a for a, b in spans),
    )
    for policy in POLICIES:
        hit, checks, signals = (
            fixed(now, stop, spans, int(policy[5:]))
            if policy.startswith("fixed")
            else scheduled(rows, want, stop, policy, notice)
        )
        found = hit is not None
        if found:
            check(any(a <= hit < b for a, b in spans))
        wait = hit - spans[0][0] if found else 0
        if (
            policy in ("signal", "fixed1")
            or notice is None
            and policy in ("due1", "first")
        ):
            check(found == possible and wait == 0)
        output[policy].update(
            checks=checks,
            hit=int(found),
            early=int(found and wait < 5),
            wait=wait,
            empty=checks - int(found),
            firstFail=int(checks > int(found)),
            notices=signals,
        )
    return output


def add(dest, source):
    for key, value in source.items():
        if isinstance(value, dict):
            add(dest.setdefault(key, {}), value)
        else:
            dest[key] = dest.get(key, 0) + value


def replay_day(groups, ttl, output):
    stats = output["stats"]
    for entries in groups.values():
        stats["productDays"] += 1
        if len(entries) < 2:
            continue
        snapshot = anchor(entries, ttl)
        if snapshot is None:
            continue
        start, initial = snapshot
        stats["observed"] += 1
        stats["multiUnit"] += int(any(q > 1 for _, q in initial))
        stats["threeOrMore"] += int(len(initial) >= 3)
        until = start + ttl + EXTRA
        for label in ("quiet", "inflow", "cancel", "extend"):
            trace = trajectory(start, initial, entries, ttl, label)
            result = compare(trace, 3, until)
            add(output[label], result)
            if label != "inflow":
                continue
            if result["needSeveral"]:
                add(output["needSeveral"], result)
            for k, want in (("one", 1), ("two", 2), ("four", 4)):
                add(output[k], compare(trace, want, until))
            for k, span in (("half", ttl // 2), ("boundary", ttl)):
                subset = [(t, q) for t, q in entries if t < start + span]
                add(
                    output[k],
                    compare(
                        trajectory(start, initial, subset, ttl, label), 3, start + span
                    ),
                )


def template():
    return {"stats": Counter(), **{k: blank() for k in SCENES}}


def olist(root):
    path = root / BR["file"]
    check(digest(path.read_bytes()) == BR["sha256"])
    data = template()
    stats = data["stats"]
    events = Counter()
    with ZipFile(path) as archive:
        lines = set()
        for ident, pos in orders.olist_csv(
            archive, "order_items", "order_id order_item_id"
        ):
            check(pos.isdecimal() and int(pos) > 0 and (ident, pos) not in lines)
            lines.add((ident, pos))
        for key, stamp, sku, _ in orders.br_rows(archive, stats):
            events[stamp, sku, key] += 1
    check(len(lines) == stats["lines"])
    stats["events"] = len(events)
    days = defaultdict(lambda: defaultdict(list))
    for (stamp, sku, _), q in events.items():
        stats["multiRows"] += int(q > 1)
        stats["overCapacity"] += int(q > STOCK)
        d, t = divmod(stamp, DAY)
        days[d][sku].append((t, q))
    stats["days"] = len(days)
    stats["firstOrdinal"] = min(days)
    stats["lastOrdinal"] = max(days)
    for groups in days.values():
        for rows in groups.values():
            rows.sort(key=lambda r: r[0])
        replay_day(groups, WINDOWS["olist"], data)
    return data


def cart_file(folder, store, name, days):
    path = folder / name
    with path.open("rb") as stream:
        check(file_digest(stream, "sha256").hexdigest() == carts.FILES[store][name])
    data = template()
    stats = data["stats"]
    ttl = WINDOWS[store]
    last = ""
    groups = defaultdict(list)
    seen = {}
    with gzip.open(path, "rt", encoding="utf8", newline="") as stream:
        reader = csv.reader(stream)
        check(next(reader) == carts.source.HEADER.split(","))
        for record in reader:
            stats["lines"] += 1
            if record[1] != "cart":
                continue
            stats["allCarts"] += 1
            stamp = record[0]
            day = stamp[:10]
            if (
                not carts.START[store] < day < carts.STOP[store]
                or int(day[-2:]) not in days
            ):
                continue
            check(last <= day and stamp.endswith(" UTC") and len(record) == 9)
            if day != last:
                replay_day(groups, ttl, data)
                groups.clear()
                seen.clear()
                stats["days"] += 1
                last = day
            hr, minute, second = map(int, stamp[11:19].split(":"))
            t = (hr * 60 + minute) * 60 + second
            check(0 <= t < DAY)
            sku = int(record[2])
            key = sku, int(record[7])
            stats["sample"] += 1
            if t < seen.get(key, -ttl) + ttl:
                stats["duplicate"] += 1
                continue
            seen[key] = t
            stats["events"] += 1
            check(not groups[sku] or groups[sku][-1][0] <= t)
            groups[sku].append((t, 1))
    replay_day(groups, ttl, data)
    return data


def task(spec):
    source, name, folder = spec
    if source == "olist":
        return olist(folder)
    return cart_file(
        folder,
        source.removesuffix("Next"),
        name,
        NEXT if source.endswith("Next") else DAYS,
    )


def raw(archives, folder):
    specs = [
        ("olist", BR["file"], archives),
        *(
            (k + suffix, name, folder)
            for suffix in ("", "Next")
            for k, files in carts.FILES.items()
            for name in files
        ),
    ]
    panels = {}
    with ProcessPoolExecutor(max_workers=5, mp_context=get_context("spawn")) as pool:
        for (store, _, _), output in zip(specs, pool.map(task, specs), strict=True):
            add(panels.setdefault(store, {}), output)
    return {"sources": sources(), "panels": panels}


def natural(data):
    if isinstance(data, dict):
        for v in data.values():
            natural(v)
    else:
        check(type(data) is int and data >= 0)


def verify_scene(label, r):
    check(r.keys() == set(MARKS + POLICIES))
    n, p = r["trials"], r["possible"]
    check(n >= p and r["needSeveral"] <= n and r["arrivals"] >= r["admitted"])
    check(2 * n <= r["units"] <= STOCK * n and r["freeSeconds"] >= p)
    for key in POLICIES:
        item = r[key]
        check(item.keys() == set(FIELDS))
        hit = item["hit"]
        check(p >= hit >= item["early"] and item["checks"] == item["empty"] + hit)
        check(item["firstFail"] <= min(n, item["empty"]))
        check(item["notices"] <= min(n, item["checks"]))
        if key not in ("signal", "guard5", "guard30"):
            check(not item["notices"])
        if key in ("once", "onceDue", "final"):
            check(item["checks"] <= n and item["firstFail"] == item["empty"])
        if (
            key in ("fixed1", "signal")
            or label != "cancel"
            and key in ("first", "due1")
        ):
            check(hit == item["early"] == p and item["wait"] == 0)
        if key in ("once", "onceDue"):
            check(item["hit"] <= r["first" if key == "once" else "due1"]["hit"])
    if label != "cancel":
        for q in (5, 30):
            check(r[f"due{q}"]["hit"] == r[f"fixed{q}"]["hit"])
            check(r[f"guard{q}"]["hit"] >= r[f"due{q}"]["hit"])
        check(r["due1"]["checks"] <= r["first"]["checks"])
    if label == "quiet":
        check(
            r["once"]["hit"] == n - r["needSeveral"] and p == n == r["due1"]["checks"]
        )
        check(r["arrivals"] == 0)


def verify(doc):
    check(doc["sources"] == sources())
    panels = doc["panels"]
    check(panels.keys() == set(WINDOWS) | {"cosmeticsNext", "electronicsNext"})
    natural(panels)
    for name, panel in panels.items():
        check(panel.keys() == set(SCENES) | {"stats"})
        stats = panel["stats"]
        n = stats["observed"]
        check(stats["productDays"] >= n >= stats["multiUnit"])
        check(n >= stats["threeOrMore"])
        if name == "olist":
            check(
                stats["lines"]
                >= stats["usable"]
                >= stats["events"]
                >= stats["multiRows"]
                >= stats["overCapacity"]
            )
            check(stats["lastOrdinal"] > stats["firstOrdinal"])
        else:
            check(
                stats["lines"]
                >= stats["allCarts"]
                >= stats["sample"]
                == stats["events"] + stats["duplicate"]
            )
            check(not stats["multiUnit"])
        for scene in SCENES:
            r = panel[scene]
            verify_scene(scene, r)
            if scene == "needSeveral":
                check(r["trials"] == r["needSeveral"] == panel["inflow"]["needSeveral"])
            else:
                check(r["trials"] + r["immediate"] == n)
        check(
            panel["one"]["trials"]
            <= panel["two"]["trials"]
            <= panel["inflow"]["trials"]
            == panel["four"]["trials"]
            == n
        )
        check(
            panel["half"]["possible"]
            <= panel["boundary"]["possible"]
            <= panel["inflow"]["possible"]
        )


def read():
    raw_bytes = OUT.read_bytes()
    check(digest(raw_bytes) == PIN)
    doc = json.loads(raw_bytes)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Replay all seven local archives and verify the aggregates",
    )
    parser.add_argument(
        "--archives",
        type=Path,
        default=ROOT / "artifacts",
        help="Directory containing the pinned Olist zip",
    )
    parser.add_argument(
        "--cart-folder",
        type=Path,
        help="Directory containing all six pinned REES46 gzip files",
    )
    args = parser.parse_args()
    doc = read()
    if args.raw:
        if args.cart_folder is None:
            parser.error("--raw requires the local --cart-folder")
        check(raw(args.archives, args.cart_folder) == doc)
    print(
        json.dumps(
            {
                k: {
                    m: v["inflow"][m]
                    for m in (
                        "trials",
                        "possible",
                        "once",
                        "first",
                        "due1",
                        "due5",
                        "guard5",
                        "fixed5",
                    )
                }
                for k, v in doc["panels"].items()
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
