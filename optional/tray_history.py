"""Upper bound on coalescing private cart checks within one device and observation."""

import argparse
import hashlib
import json
from collections import defaultdict
from statistics import median

from tools.sale_times import require, unique

from . import refill_history as prior

OUT = prior.OUT.with_name("tray-history.json")
PLAN = prior.PLAN.with_name("tray-history-plan.ko.md")
PLAN_PIN = "629b120984adfe52cb71534d2bccc1960e685e1a79de8711d25fd253a520f9e1"
PIN = "c63ab71dde6b040d305e028356d39cf56a325cc8b440d0fc3ad66f88c4b11342"
SCHEDULES = {k: prior.SCHEDULES[k] for k in ("always", "18-21")}
RISKS = ("none", "item10", "all")
COHORTS = {
    "registered": (1, 5, 25, 100),
    "full25": (1, 5, 25),
    "full100": (1, 5, 25, 100),
}
CAPS = (1, 5, 10, 25, 100)
HIST = ("sizes", "firstSizes", "retrySizes")


def blank(n):
    def fresh():
        return {
            "active": 0,
            "sessions": 0,
            "first": 0,
            "failed": 0,
            "retry": 0,
            "mixed": 0,
            "successDays": [0] * 14,
            **{field: [0] * (n + 1) for field in HIST},
        }

    return {
        "devices": 0,
        "items": 0,
        "full": 0,
        "cases": {s: {risk: fresh() for risk in RISKS} for s in SCHEDULES},
    }


def table():
    return {key: {str(n): blank(n) for n in widths} for key, widths in COHORTS.items()}


def calls(hist, cap):
    require(type(cap) is int and 1 <= cap <= 100)
    return sum(count * ((n + cap - 1) // cap) for n, count in enumerate(hist))


def request_hist(hist, cap):
    """Size of each individual HTTP request after splitting a day's work."""
    require(type(cap) is int and 1 <= cap <= 100)
    sizes = [0] * (cap + 1)
    for n, count in enumerate(hist):
        q, r = divmod(n, cap)
        sizes[cap] += q * count
        if r:
            sizes[r] += count
    return sizes


def schedule(watches, online):
    # One-based day index. Zero denotes no further valid observation.
    events = []
    for eligible, selected in watches:
        visible = eligible & online
        first = prior.FIRST(visible)
        second = prior.FIRST(visible ^ first)
        events.append((first.bit_length(), second.bit_length(), selected))
    return events


def session(stats, watches, capacity):
    """All actions within one store, device and month. No waiting across days."""
    n = len(watches)
    stats["devices"] += 1
    stats["items"] += n
    stats["full"] += n == capacity
    for key, online in SCHEDULES.items():
        events = schedule(watches, online)
        for risk in RISKS:
            result = stats["cases"][key][risk]
            days = {}
            before_break = 0
            for day, next_day, selected in events:
                if not day:
                    continue
                days.setdefault(day, [0, 0])[0] += 1
                result["first"] += 1
                success = day
                if risk == "all" or (risk == "item10" and selected):
                    result["failed"] += 1
                    success = next_day
                    if next_day:
                        result["retry"] += 1
                        days.setdefault(next_day, [0, 0])[1] += 1
                if success:
                    result["successDays"][success - 1] += 1
                    before_break += success <= 2
            result["sessions"] += 1 + int(key == "18-21" and before_break < n)
            result["active"] += bool(days)
            for first, retry in days.values():
                result["sizes"][first + retry] += 1
                if first:
                    result["firstSizes"][first] += 1
                if retry:
                    result["retrySizes"][retry] += 1
                result["mixed"] += bool(first and retry)


def store(stats, watches):
    for name, widths in COHORTS.items():
        count = len(watches)
        if name != "registered":
            count -= count % widths[-1]
        for n in widths:
            row = stats[name][str(n)]
            for start in range(0, count, n):
                session(row, watches[start : min(start + n, count)], n)


def measure(month, catalog, days):
    prices = defaultdict(list)
    for key, p in days[0].items():
        prices[catalog[key][0]].append(p)
    middle = {k: int(median(v)) for k, v in prices.items()}
    shops = defaultdict(list)
    stats = table()
    for batch in prior.prior.wake.carry.groups.assign(month, catalog, days[0]):
        shop = catalog[batch[0][0]][0]
        require(len(batch) == 5 and all(catalog[j][0] == shop for j, _ in batch))
        selected = prior.selected(month, shop, [catalog[j][1] for j, _ in batch])[1]
        for index, (j, _) in enumerate(batch):
            values = tuple(d.get(j) for d in days[1:])
            target = prior.base.trace(middle[shop], days[0][j], values)[0]
            shops[shop].append((target, bool(selected & (1 << index))))
    for watches in shops.values():
        store(stats, watches)
    prior.base.trace.cache_clear()
    return stats


def summaries(cohorts):
    """Expose final request counts for every cap without losing raw histograms."""
    result = {}
    for key, devices in cohorts.items():
        result[key] = {}
        for width, stats in devices.items():
            table = {}
            result[key][width] = table
            for schedule, risks in stats["cases"].items():
                table[schedule] = {}
                for risk, item in risks.items():
                    hist = item["sizes"]
                    table[schedule][risk] = {
                        "calls": [calls(hist, k) for k in CAPS],
                        "separateCalls": [
                            calls(item["firstSizes"], k) + calls(item["retrySizes"], k)
                            for k in CAPS
                        ],
                        "requests25": request_hist(hist, 25),
                    }
    return result


def build():
    months = {}
    for month in sorted(prior.prior.wake.SOURCES):
        months[month] = measure(month, *prior.prior.wake.load(month))
        print(month, months[month]["registered"]["5"]["items"], flush=True)
    total = prior.prior.combine(list(months.values()))
    return {
        "plan": PLAN_PIN,
        "prior": prior.PIN,
        "sources": prior.prior.wake.SOURCES,
        "daysOnline": SCHEDULES,
        "months": months,
        "total": total,
        "caps": list(CAPS),
        "summary": summaries(total),
    }


def check_hist(hist, n, total):
    require(len(hist) == n + 1 and not hist[0])
    require(all(type(x) is int and x >= 0 for x in hist))
    require(sum(i * count for i, count in enumerate(hist)) == total)


def verify(data):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == data["plan"] == PLAN_PIN)
    require(
        hashlib.sha256(prior.OUT.read_bytes()).hexdigest() == data["prior"] == prior.PIN
    )
    require(
        data["sources"] == prior.prior.wake.SOURCES
        and set(data["months"]) == set(data["sources"])
    )
    require(data["daysOnline"] == SCHEDULES)
    ref = json.loads(prior.OUT.read_bytes(), object_pairs_hook=unique)
    require(data["total"] == prior.prior.combine(list(data["months"].values())))
    require(data["caps"] == list(CAPS) and data["summary"] == summaries(data["total"]))
    for month, cohorts in data["months"].items():
        old = ref["months"][month]
        require(set(cohorts) == set(COHORTS))
        for name, widths in COHORTS.items():
            bins = cohorts[name]
            require(set(bins) == {str(n) for n in widths})
            previous = None
            for n in widths:
                stats = bins[str(n)]
                items = stats["items"]
                devices = stats["devices"]
                require(0 <= stats["full"] <= devices <= items <= devices * n)
                require(
                    items == bins["1"]["items"]
                    and set(stats["cases"]) == set(SCHEDULES)
                )
                if name != "registered" or n <= 5:
                    require(devices == stats["full"] and items == n * devices)
                if name == "registered":
                    require(items == old["groups"] * 5)
                for key, risks in stats["cases"].items():
                    require(set(risks) == set(RISKS))
                    for risk, v in risks.items():
                        first, failed, retry = v["first"], v["failed"], v["retry"]
                        check_hist(v["sizes"], n, first + retry)
                        check_hist(v["firstSizes"], n, first)
                        check_hist(v["retrySizes"], n, retry)
                        require(0 <= retry <= failed <= first <= items)
                        require(0 <= v["active"] <= min(devices, first))
                        require(
                            devices
                            <= v["sessions"]
                            <= (1 if key == "always" else 2) * devices
                        )
                        require(sum(v["successDays"]) == first - failed + retry)
                        require(
                            len(v["successDays"]) == 14
                            and all(
                                type(q) is int
                                and q >= 0
                                and (not q or SCHEDULES[key] & (1 << i))
                                for i, q in enumerate(v["successDays"])
                            )
                        )
                        require(
                            sum(v["firstSizes"]) + sum(v["retrySizes"])
                            == sum(v["sizes"]) + v["mixed"]
                        )
                        require(
                            0
                            <= v["mixed"]
                            <= min(sum(v["firstSizes"]), sum(v["retrySizes"]))
                        )
                        if previous is not None:
                            compare = previous["cases"][key][risk]
                            for field in ("first", "failed", "retry", "successDays"):
                                require(v[field] == compare[field])
                            require(sum(v["sizes"]) <= sum(compare["sizes"]))
                        if name == "registered" and n == 5:
                            ref_case = old["cases"][key][risk]
                            arm = ref_case["methods"]["repeat"]
                            require(
                                first == ref_case["eligible"]
                                and failed == ref_case["failed"]
                            )
                            require(
                                first + retry == arm["attempts"]
                                and v["successDays"] == arm["days"]
                            )
                            require(v["sessions"] == arm["shared"][0])
                previous = stats
        require(
            cohorts["full100"]["1"]["items"]
            <= cohorts["full25"]["1"]["items"]
            <= cohorts["registered"]["1"]["items"]
        )
        for width, cohort in (("25", "full25"), ("100", "full100")):
            require(
                cohorts["registered"][width]["full"]
                == cohorts[cohort][width]["devices"]
            )
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--record", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.record:
        buf = prior.base.encode(verify(build()))
        with OUT.open("xb") as out:
            out.write(buf)
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    require(args.record or digest == PIN)
    verify(json.loads(raw, object_pairs_hook=unique))
    if args.replay:
        require(prior.base.encode(build()) == raw)
    print("Tray history", digest)


if __name__ == "__main__":
    main()
