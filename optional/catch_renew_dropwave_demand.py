"""Aggregate audience timing and seller work. No raw identifiers in the output."""

import argparse
import csv
import gzip
import json
from collections import Counter, defaultdict, deque
from datetime import date
from decimal import Decimal
from functools import lru_cache
from hashlib import file_digest, sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/catch-renew-dropwave-demand.json"
PLAN = ROOT / "research/catch-renew-dropwave-demand-plan.ko.md"
PIN = "f776ca55d7fb86a942c29b87a449ed6393ad2182eb7a074f2d8e1abb87df1c96"
FILES = {
    "cosmetics": {
        "2019-Oct.csv.gz": "c6b2c2871f8b800157e173cfeedd146483305c7d8a4e6d3395fb88aeff767d16",
        "2019-Nov.csv.gz": "05dc46bf7da6e3bacba66f406a80ad538a7304a38159ec126c29ea78387a3137",
        "2019-Dec.csv.gz": "f1be98b6d204c6500a873c0889efc05a063d8804e3e096309305f1b609aa2665",
        "2020-Jan.csv.gz": "21c81f5405cc9a8b5b07a35e14640bd799107832076216dcc835d18b057de055",
        "2020-Feb.csv.gz": "c87fb67bba9a4fe9937267d1d9fea83696c1106954a47efc684c866acec10b67",
    },
    "electronics": {
        "electronics-events.csv.gz": "cbcbedc28c39a6b2add493bbbd9f71c061ad9d84087b85e64c442e4d47f418e7"
    },
}
DATES = {
    "cosmetics": ("2019-10-01", "2020-02-29"),
    "electronics": ("2020-09-25", "2021-02-28"),
}
DAY = 86400
RATES = (0, 1, 10, 100)
SERVICES = (9, 210)
CAPS = (90, 95, 98)
HEADER = "event_time,event_type,product_id,category_id,category_code,brand,price,user_id,user_session"
CREDIT = "REES46 Marketing Platform, Michael Kechinov. https://data.rees46.com/ . Aggregate market observations and hypothetical arrivals for research only."


def need(x):
    if not x:
        raise ValueError("unexpected demand replay")


@lru_cache(maxsize=100000)
def cents(x):
    return max(0, int(Decimal(x) * 100))


def timeline(folder, name, audit):
    """No session field is retained. Discard account keys after the 7 day window."""
    import sys

    previous = ""
    moment = 0
    start, end = DATES[name]
    origin = date.fromisoformat(start)
    last_day = None
    views = {}
    actions = []
    for file, pin in FILES[name].items():
        path = folder / file
        with path.open("rb") as src:
            need(file_digest(src, "sha256").hexdigest() == pin)
        with gzip.open(path, "rt", encoding="utf8", newline="") as f:
            seq = csv.reader(f)
            need(next(seq) == HEADER.split(","))
            n = 0
            for ts, kind, sku, _, _, _, value, who, _ in seq:
                n += 1
                day = ts[:10]
                if not start <= day <= end:
                    continue
                if ts != previous:
                    need(ts > previous and ts.endswith(" UTC"))
                    if views or actions:
                        yield moment, views, actions
                    views = {}
                    actions = []
                    previous = ts
                    if day != last_day:
                        d = (date.fromisoformat(day) - origin).days * DAY
                        last_day = day
                    moment = (
                        d + int(ts[11:13]) * 3600 + int(ts[14:16]) * 60 + int(ts[17:19])
                    )
                key = int(sku)
                if kind == "view":
                    price = cents(value)
                    if views.setdefault(key, price) != price:
                        views[key] = 0
                else:
                    need(kind in ("cart", "purchase", "remove_from_cart"))
                    actions.append(
                        (key, int(who), cents(value) if kind == "cart" else None)
                    )
            audit[file] = n
            print(file, n, file=sys.stderr, flush=True)
    if views or actions:
        yield moment, views, actions


def pricing(arrivals, duration, fresh):
    """Call on first use. A completed proof may be used for fresh ms."""
    jobs = wait = instant = 0
    done = -duration - fresh
    for t in arrivals:
        if t >= done + fresh:
            jobs += 1
            done = t + duration
        wait += max(done - t, 0)
        instant += done <= t
    return jobs, wait, instant


def buckets():
    return {
        "base": Counter(),
        "natural": Counter(),
        "model": {
            str(rate): {
                "counts": Counter(),
                "ms": {str(ms): Counter() for ms in SERVICES},
            }
            for rate in RATES
        },
    }


def probe(dst, service, arrivals, hot):
    n = len(arrivals)
    pre_wait = sum(max(0, service - t) for t in arrivals)
    pre_hit = sum(t >= service for t in arrivals)
    dst.update(
        independent=n,
        independentWait=service * n,
        attached=1,
        attachedWait=pre_wait,
        attachedInstant=pre_hit,
    )
    for k, label in ((0, "flight"), (100, "short"), (1000, "fresh")):
        jobs, wait, instant = pricing(arrivals, service, k)
        dst[label] += jobs
        dst[label + "Wait"] += wait
        dst[label + "Instant"] += instant
    dst["select"] += 1 if hot else jobs
    dst["selectWait"] += pre_wait if hot else wait
    dst["selectInstant"] += pre_hit if hot else instant


def wave(b, active, key, t, old, new, extra=None):
    picks = []
    for user, (_, cap, participation) in active.items():
        if old > cap >= new:
            delay = (
                int.from_bytes(sha256(f"{key}/{t}/{user}".encode()).digest()[:8], "big")
                % 301
            )
            picks.append((delay, participation))
    picks.sort()
    for rate in RATES:
        record = b["model"][str(rate)]
        c = record["counts"]
        arrivals = [delay for delay, part in picks if part < rate]
        n = len(arrivals)
        c["peak"] = max(c["peak"], n)
        label = (
            "empty"
            if not n
            else "one"
            if n == 1
            else "small"
            if n < 10
            else "tens"
            if n < 100
            else "hundreds"
        )
        c[label] += 1
        c[label + "People"] += n
        hot = len(active) >= 10
        c.update(
            requests=n,
            hot=int(hot),
            wastedHot=int(hot and not n),
            hotPeople=n if hot else 0,
        )
        for service in SERVICES:
            probe(record["ms"][str(service)], service, arrivals, hot)
            if extra is not None:
                compare(extra, t, len(active), arrivals, rate, service)


def cohort(name):
    def find(t):
        if name == "electronics":
            return name
        return "november" if 31 * DAY <= t < 61 * DAY else "other"

    return find


def replay(name, seq, extra=None):
    result = {
        tag: buckets()
        for tag in (("november", "other") if name == "cosmetics" else ("electronics",))
    }
    start, end = (date.fromisoformat(x) for x in DATES[name])
    stop = (end - start).days * DAY + DAY
    group = cohort(name)
    # Only the last cart for a product/account matters. Re-additions supersede it.
    active = defaultdict(dict)
    expiring = deque()
    previous = {}
    current = {}
    for t, views, actions in seq:
        while expiring and expiring[0][0] < t - 7 * DAY:
            prior, item, user = expiring.popleft()
            old = active[item].get(user)
            if old and old[0] == prior:
                del active[item][user]
        for key, p in views.items():
            last, old = previous.get(key, (-DAY - 1, 0))
            previous[key] = t, p
            if not p or p != old:
                current.pop(key, None)
            if t < 7 * DAY:
                continue
            b = result[group(t)]
            base = b["base"]
            base["views"] += 1
            if not p:
                base["invalid"] += 1
            elif not old or t - last > DAY:
                base["reset"] += 1
            elif p == old:
                base["same"] += 1
            elif p > old:
                base["up"] += 1
            else:
                base["down"] += 1
                base["edge"] += t + 3600 >= stop
                wave(b, active[key], key, t, old, p, extra)
                current[key] = [t, p, b["natural"], None]
        for key, user, price in actions:
            if not price:
                active[key].pop(user, None)
                continue
            if key in current:
                began, quote, observed, last_cart = current[key]
                interval = t - began
                if interval <= 3600:
                    if not interval:
                        observed["tied"] += 1
                    elif price != quote:
                        observed["otherPrice"] += 1
                    else:
                        observed["requests"] += 1
                        observed["withinOne"] += interval == 1
                        observed["withinTwo"] += interval <= 2
                        observed["withinMinute"] += interval <= 60
                        observed["events"] += last_cart is None
                        observed["sameSecond"] += last_cart == t
                        observed["sameOrNear"] += (
                            last_cart is not None and t - last_cart <= 2
                        )
                        current[key][3] = t
            seed = sha256(f"wave/{name}/{user}".encode()).digest()
            cap = price * CAPS[int.from_bytes(seed[:4], "big") % 3] // 100
            active[key][user] = (t, cap, int.from_bytes(seed[4:8], "big") % 100)
            expiring.append((t, key, user))
    return result


def combine(groups):
    all_data = buckets()
    for b in groups:
        for k in ("base", "natural"):
            all_data[k].update(b[k])
        for rate, z in b["model"].items():
            target = all_data["model"][rate]
            peak = max(target["counts"]["peak"], z["counts"]["peak"])
            target["counts"].update(z["counts"])
            target["counts"]["peak"] = peak
            for ms, part in z["ms"].items():
                target["ms"][ms].update(part)
    return all_data


CUTS = (0, 1, 3, 10, 30, 100, 300, 1000, "never")
ADDED = OUT.with_name("catch-renew-dropwave-demand-extension.json")
EXTRA_PIN = "16f3156787a79ffc872fb17ab78507a173857d26d5b1b6187ac288fcc317b74e"
EXTRA_PLAN = "364ca81452f38d65010bfa9769121f570d7781cff21ddc2ce46bbd4dcaee0601"


def compare(extra, t, size, arrivals, rate, service):
    book = (
        extra.setdefault("train" if t < 61 * DAY else "later", {})
        .setdefault(str(rate), {})
        .setdefault(str(service), {})
    )
    jobs, wait, _ = pricing(arrivals, service, 1000)
    early = sum(max(service - a, 0) for a in arrivals)
    for level in CUTS:
        attach = level != "never" and size >= level
        record = book.setdefault(str(level), [0, 0, 0, 0, 0])
        record[0] += 1
        record[1] += len(arrivals)
        record[2] += int(attach)
        record[3] += 1 if attach else jobs
        record[4] += early if attach else wait


def choice(table, ms):
    return min(reversed(CUTS), key=lambda j: table[str(j)][3] * ms + table[str(j)][4])


def capture(folder, extra=None):
    out = {}
    audit = {}
    for name in DATES:
        out.update(
            replay(
                name,
                timeline(folder, name, audit),
                extra if name == "cosmetics" else None,
            )
        )
    out["cosmetics"] = combine((out["november"], out["other"]))
    return {
        "audit": audit,
        "markets": out,
        "files": FILES,
        "credit": CREDIT,
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
    }


PLAN_SHA = "c923b1b46fd72b1a8cb4e3f560b806d73771d6e28a25a859b9102a1f54803cce"


def nonnegative(book):
    need(all(type(v) is int and v >= 0 for v in book.values()))
    return Counter(book)


def verify(data):
    need(data["credit"] == CREDIT and data["files"] == FILES)
    need(data["plan"] == PLAN_SHA)
    if PLAN.is_file():
        need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    need(set(data["audit"]) == {f for files in FILES.values() for f in files})
    need(all(n > 0 for n in nonnegative(data["audit"]).values()))
    groups = data["markets"]
    need(set(groups) == {"cosmetics", "november", "other", "electronics"})
    need(groups["cosmetics"] == combine((groups["november"], groups["other"])))
    for b in groups.values():
        z = nonnegative(b["base"])
        n = nonnegative(b["natural"])
        need(
            z["views"] == sum(z[k] for k in ("invalid", "reset", "same", "up", "down"))
        )
        need(n["events"] <= min(n["requests"], z["down"]))
        need(n["withinOne"] <= n["withinTwo"] <= n["withinMinute"] <= n["requests"])
        need(n["sameSecond"] <= n["sameOrNear"] <= n["requests"] - n["events"])
        need(set(b["model"]) == set(map(str, RATES)))
        last = prior = 0
        for rate in RATES:
            book = b["model"][str(rate)]
            c = nonnegative(book["counts"])
            requests = c["requests"]
            used = z["down"] - c["empty"]
            need(
                last <= requests and prior <= used <= requests and c["peak"] <= requests
            )
            last, prior = requests, used
            if not rate:
                need(requests == 0)
            need(c["wastedHot"] <= c["hot"] <= z["down"] and c["hotPeople"] <= requests)
            need(c["wastedHot"] <= c["empty"])
            need(c["one"] == c["onePeople"])
            need(2 * c["small"] <= c["smallPeople"] <= 9 * c["small"])
            need(10 * c["tens"] <= c["tensPeople"] <= 99 * c["tens"])
            need(
                100 * c["hundreds"] <= c["hundredsPeople"] <= c["peak"] * c["hundreds"]
            )
            bins = ("one", "small", "tens", "hundreds")
            need(
                sum(c[k] for k in bins) == used
                and sum(c[k + "People"] for k in bins) == requests
            )
            need(set(book["ms"]) == set(map(str, SERVICES)))
            for ms in SERVICES:
                q = nonnegative(book["ms"][str(ms)])
                need(
                    q["fresh"]
                    == used
                    <= q["short"]
                    <= q["flight"]
                    <= q["independent"]
                    == requests
                )
                need(q["attached"] == z["down"])
                need(q["select"] == used + c["wastedHot"] <= q["attached"])
                need(q["independentWait"] == ms * requests)
                need(
                    q["attachedWait"]
                    <= q["selectWait"]
                    <= q["freshWait"]
                    <= q["independentWait"]
                )
                for method in ("flight", "short", "fresh", "select", "attached"):
                    need(q[method + "Instant"] <= requests)
                    need(q[method + "Wait"] <= ms * (requests - q[method + "Instant"]))
                need(q["flightInstant"] == 0)
                need(q["freshInstant"] <= q["selectInstant"] <= q["attachedInstant"])
    return data


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


def extension(data):
    raw = ADDED.read_bytes()
    need(sha256(raw).hexdigest() == EXTRA_PIN)
    extra = json.loads(raw)
    need(extra["plan"] == EXTRA_PLAN)
    more = PLAN.with_name("catch-renew-dropwave-demand-extension.ko.md")
    if more.is_file():
        need(sha256(more.read_bytes()).hexdigest() == EXTRA_PLAN)
    primary = data["markets"]["cosmetics"]
    for rate, records in primary["model"].items():
        for ms, q in records["ms"].items():
            samples = [extra[split][rate][ms] for split in ("train", "later")]
            for table in samples:
                previous = None
                for label in CUTS:
                    current = table[str(label)]
                    n, m, e, h, w = current
                    need(0 <= e <= h <= n and 0 <= w <= int(ms) * m)
                    if previous:
                        need(previous[:2] == current[:2])
                        need(previous[2] >= e and previous[3] >= h and previous[4] <= w)
                    previous = current
            for limit, method in (
                ("0", "attached"),
                ("10", "select"),
                ("never", "fresh"),
            ):
                n, m, e, h, w = [
                    sum(x)
                    for x in zip(*(sample[limit] for sample in samples), strict=True)
                ]
                need(n == primary["base"]["down"] and m == q["independent"])
                need(h == q[method] and w == q[method + "Wait"])
    return extra


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, metavar="ARCHIVE_FOLDER")
    args = parser.parse_args()
    data = frozen()
    extra = extension(data)
    if args.raw is not None:
        observed = {"plan": EXTRA_PLAN}
        need(capture(args.raw, observed) == data and observed == extra)
    print(
        "market share_pct service_ms requests flight fresh100 fresh1000 select drops all_changes"
    )
    for key, b in data["markets"].items():
        base = Counter(b["base"])
        for pct in RATES:
            m = b["model"][str(pct)]
            for ms in SERVICES:
                r = Counter(m["ms"][str(ms)])
                print(
                    key,
                    pct,
                    ms,
                    *(
                        r[k]
                        for k in (
                            "independent",
                            "flight",
                            "short",
                            "fresh",
                            "select",
                            "attached",
                        )
                    ),
                    base["down"] + base["up"],
                )

    print(
        "share_pct service_ms threshold later_drops requests attached checks total_wait_ms"
    )
    for rate in map(str, RATES):
        for ms in SERVICES:
            cutoff = choice(extra["train"][rate][str(ms)], ms)
            print(rate, ms, cutoff, *extra["later"][rate][str(ms)][str(cutoff)])


if __name__ == "__main__":
    main()
