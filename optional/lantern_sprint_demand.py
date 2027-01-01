"""Compare seller evidence against hosts that also share one cart per edit."""

from collections import Counter
from math import expm1, log1p

from . import lantern_sprint_trial as trial
from .lantern_flash_run import ROOT, SAMPLES, canonical, need, roster
from .lantern_route_trial import exact

OUT = ROOT / "results/lantern-sprint-demand.json"
SERVICES = (1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024)
PUBLIC = (14, 52)


def groups(record):
    members = roster()
    events = []
    previous = {}
    for row in record["rows"]:
        observed = {}
        for code, sample in zip(SAMPLES, row["truth"], strict=True):
            proof = sample[1]
            observed[code] = (
                proof["zone"],
                int(proof["cart"]["totals"]["total_price"]),
            )
        requests = []
        for member in members:
            code, cap = member["code"], member["cap"]
            zone, total = observed[code]
            if previous and total <= cap < previous[code][1]:
                requests.append((zone, code, cap, member["slot"]))
        actual = row["host"][1]["ready"] if "host" in row else []
        exact(sorted(r[3] for r in requests), sorted(r["slot"] for r in actual))
        if requests:
            events.append(requests)
        previous = observed
    return events


def by_field(events, field):
    # Within a service the first address costs 3 calls, further zones cost 1.
    adds = calls = 0
    for requests in events:
        hosts = {r[field] for r in requests}
        adds += len(hosts)
        calls += 2 * len(hosts) + len({(r[field], r[0]) for r in requests})
    return adds, calls


def occupied(n, hosts, share):
    need(n > 0 and hosts > 0 and 0 <= share <= 1)
    if hosts == 1 or share == 1:
        return 1
    if share == 0:
        return -hosts * expm1(n * log1p(-1 / hosts))
    return -expm1(n * log1p(-share)) - (hosts - 1) * expm1(
        n * log1p(-(1 - share) / (hosts - 1))
    )


def forecast(events, hosts, copies, share=0):
    adds = sum(occupied(len(e) * copies, hosts, share) for e in events)
    zones = sum(
        occupied(k * copies, hosts, share)
        for e in events
        for k in Counter(r[0] for r in e).values()
    )
    return adds, 2 * adds + zones


def threshold(events, copies, ratio, index, share):
    limit = sum(len(e) for e in events) * copies
    bound = ratio * PUBLIC[index]
    if bound >= limit * (1 if index == 0 else 3):
        return None
    lo, hi = 1, 1 << 20
    if forecast(events, hi, copies, share)[index] < bound:
        return None
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if forecast(events, mid, copies, share)[index] < bound:
            lo = mid
        else:
            hi = mid
    return hi


def model():
    record = trial.load("repeat")["record"]
    events = groups(record)
    exact([len(events), sum(map(len, events))], [13, 250])
    all_checks = [
        info for row in record["rows"] for info in row["full"][1][1]["checks"]
    ]
    exact(
        [sum(x["adds"] for x in all_checks), sum(len(x["sizes"]) for x in all_checks)],
        list(PUBLIC),
    )

    def view(values):
        return [round(v, 3) for v in values] + [
            round(v / p, 3) for v, p in zip(values, PUBLIC, strict=True)
        ]

    result = {
        "public": list(PUBLIC),
        "per_postcode": view(by_field(events, 1)),
        "per_budget": view(by_field(events, 2)),
        "per_watch": view(by_field(events, 3)),
    }
    for copies in (1, 10):
        for share in (0, 0.8):
            result[f"{copies}x-{share}"] = {
                "hosts": {
                    str(n): view(forecast(events, n, copies, share)) for n in SERVICES
                },
                "first": {
                    str(x): [threshold(events, copies, x, i, share) for i in range(2)]
                    for x in (10, 100)
                },
            }
    return result


if __name__ == "__main__":
    data = model()
    need(canonical(data) == OUT.read_bytes())
    print(data["per_postcode"], data["per_budget"], data["per_watch"])
    for k in ("1x-0", "1x-0.8", "10x-0", "10x-0.8"):
        print(k, data[k]["first"], data[k]["hosts"]["64"])
