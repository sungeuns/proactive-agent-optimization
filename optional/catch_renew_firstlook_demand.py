"""How many first observed cart-price entries outlive a delayed seller signal?"""

import argparse
import json
from collections import Counter, defaultdict, deque
from datetime import date
from hashlib import sha256
from pathlib import Path

from . import catch_renew_dropwave_demand as source

ROOT = source.ROOT
PLAN = ROOT / "research/catch-renew-firstlook-demand-plan.ko.md"
OUT = ROOT / "results/catch-renew-firstlook-demand.json"
PLAN_PIN = "36be3d283c9e10f873b89866d0c05776a57e7365829e8906f40afd9c8af51ac7"
EXT = ROOT / "research/catch-renew-firstlook-demand-extension.ko.md"
EXT_PIN = "a1bac1959734c70ba3a0c3ec04e35326f8b5b96c7bdaed8ae8fe603aaa75bae4"
PIN = "79acb3d3cb703eb8b56470f15926f3263ac9d7a366d24d83f5a8e008df942537"
MAIN_PIN = "53f8c2fd2bb405d91c59702904f988dbe71b62ba48652f3e2d457f2551c9f2c2"
DAY = source.DAY
WEEK = 7 * DAY
HOUR = 3600
POLL = (300, HOUR, 6 * HOUR, DAY, 3 * DAY)
PUSH = (5, 60, 600, HOUR)
END = ((date(2020, 3, 1) - date(2019, 10, 1)).days) * DAY
EVENTS = ("action", "expiry", "price", "stale", "end")


def need(ok):
    if not ok:
        raise ValueError("invalid first opportunity replay")


def tally(row, age, short, long, reason):
    """Both durations are lengths of half-open intervals in whole seconds."""
    need(0 < age < WEEK and 0 < short <= long <= WEEK - age and reason in EVENTS)
    row["opportunities"] += 1
    row["end_" + reason] += 1
    row["single"] += short == 1
    delays = {f"poll{x}": -age % x for x in POLL}
    delays.update({f"signal{x}": x for x in PUSH})
    wait = delays[f"poll{DAY}"]
    for suffix, span in (("Short", short), ("Long", long)):
        for key, delay in delays.items():
            row[key + suffix] += delay < span
        for h in range(24):
            row[f"phase{h}{suffix}"] += (wait + h * HOUR) % DAY < span
        row["dailyFirstHour" + suffix] += wait < span and wait <= HOUR
        row["add" + suffix] += 60 < span <= wait
        row["lose" + suffix] += wait < span <= 60
        row["both" + suffix] += max(wait, 60) < span
        row["neither" + suffix] += min(wait, 60) >= span
    row["addEither"] += 60 < short <= long <= wait
    row["loseEither"] += wait < short <= long <= 60


def coarse(span, wait):
    need(1 < span and 0 <= wait < DAY)
    length = min(DAY, span) // 300 * 300 or (1 if span <= 60 else 61)
    delay = 60 if 0 < wait <= 60 else (wait + 299) // 300 * 300
    return [length * 1000, delay * 1000, 60000]


class Work:
    def __init__(self):
        self.active = defaultdict(dict)
        self.usage = Counter()
        self.candidates = {}

    def finish(self, item, who, now):
        start = self.active[item].pop(who, None)
        if start is None or now <= WEEK:
            return
        self.usage["watches"] += 1
        for period in POLL:
            before = max(0, (WEEK - 1 - start) // period)
            self.usage[f"poll{period}"] += (now - 1 - start) // period - before

    def drop(self, item, now):
        sent = sum(start < now for start in self.active[item].values())
        self.usage["notices"] += sent
        self.usage["broadcasts"] += bool(sent)

    def offer(self, item, t, start, span):
        k = item, t // DAY
        choice = t, start, span
        self.candidates[k] = min(self.candidates.get(k, choice), choice)

    def export(self):
        ranked = []
        for (item, day), (t, start, span) in self.candidates.items():
            if span > 1:
                ranked.append(
                    (sha256(f"{item}/{day}".encode()).digest(), span, (start - t) % DAY)
                )
        chosen = sorted(ranked)[:5000]
        rounded = sorted(coarse(span, wait) for _, span, wait in chosen)
        meta = {
            "skuDays": len(self.candidates),
            "single": len(self.candidates) - len(ranked),
            "skipped": len(ranked) - len(chosen),
            "capped": sum(span > DAY for _, span, _ in chosen),
            "daily": sum(wait < span for _, span, wait in chosen),
            "signal": sum(60 < span for _, span, wait in chosen),
            "roundedDaily": sum(wait < span for span, wait, _ in rounded),
            "roundedSignal": sum(delay < span for span, _, delay in rounded),
        }
        return {
            "extension": EXT_PIN,
            "work": self.usage,
            "sample": meta,
            "calculator": rounded,
        }


def replay(seq, end=END, work=None):
    groups = {"november": Counter(), "other": Counter()}
    audit = Counter()
    cohort = source.cohort("cosmetics")
    waiting = defaultdict(dict)
    opened = defaultdict(dict)
    queue = deque()
    prev = {}

    def close(item, who, at, reason):
        entered = opened[item].pop(who, None)
        if not entered:
            return
        start, t = entered
        if t < WEEK:
            return
        last = prev[item][0]
        need(t <= last < at)
        if last + DAY < at:
            at, reason = last + DAY, "stale"
        if work:
            work.offer(item, t, start, last + 1 - t)
        tally(groups[cohort(t)], t - start, last + 1 - t, at - t, reason)

    def expire(now):
        while queue and queue[0][0] + WEEK <= now:
            start, item, who = queue.popleft()
            if work and work.active[item].get(who) == start:
                work.finish(item, who, start + WEEK)
            if who in waiting[item] and waiting[item][who][0] == start:
                del waiting[item][who]
            if who in opened[item] and opened[item][who][0] == start:
                close(item, who, start + WEEK, "expiry")

    for now, views, actions in seq:
        need(0 <= now < end)
        expire(now)
        if actions:
            batch = {}
            for item, who, price in actions:
                k = item, who
                if batch.setdefault(k, price) != price:
                    batch[k] = None
            for (item, who), price in batch.items():
                if work:
                    work.finish(item, who, now)
                    if price:
                        work.active[item][who] = now
                close(item, who, now, "action")
                waiting[item].pop(who, None)
                if price:
                    waiting[item][who] = (now, price * 95 // 100)
                    queue.append((now, item, who))
                    audit["registrations"] += 1
        for item, price in views.items():
            last, old = prev.get(item, (-DAY - 1, 0))
            if price != old or now - last > DAY:
                for who in list(opened[item]):
                    close(item, who, now, "price")
            prev[item] = now, price
            if not (0 < price < old and now - last <= DAY):
                continue
            if now >= WEEK:
                audit["drops"] += 1
                if work:
                    work.drop(item, now)
            matched = 0
            for who, (start, cap) in list(waiting[item].items()):
                if start < now and old > cap >= price:
                    del waiting[item][who]
                    opened[item][who] = start, now
                    if now >= WEEK:
                        matched += 1
                    else:
                        audit["warmup"] += 1
            if matched:
                audit["usedDrops"] += 1
                audit["entries"] += matched
    expire(end)
    for item, people in opened.items():
        for who in list(people):
            close(item, who, end, "end")
    if work:
        for item, people in work.active.items():
            for who in list(people):
                work.finish(item, who, end)
    groups["all"] = Counter(groups["november"])
    groups["all"].update(groups["other"])
    return audit, groups


def capture(folder):
    need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    rows = {}
    work = Work()
    audit, groups = replay(source.timeline(folder, "cosmetics", rows), work=work)
    result = {
        "base": source.PIN,
        "plan": PLAN_PIN,
        "rows": rows,
        "audit": audit,
        "groups": groups,
    }
    need(
        sha256(
            (json.dumps(result, sort_keys=True, indent=2) + "\n").encode()
        ).hexdigest()
        == MAIN_PIN
    )
    return {**result, **work.export()}


def extension(data):
    need(data["extension"] == EXT_PIN)
    if EXT.is_file():
        need(sha256(EXT.read_bytes()).hexdigest() == EXT_PIN)
    a = data["audit"]
    r = source.nonnegative(data["work"])
    need(a["usedDrops"] <= r["broadcasts"] <= a["drops"])
    need(r["watches"] <= a["registrations"])
    need(r["notices"] >= max(r["broadcasts"], a["entries"]))
    counts = [r[f"poll{x}"] for x in POLL]
    need(counts == sorted(counts, reverse=True))
    sample = data["calculator"]
    meta = source.nonnegative(data["sample"])
    need(sample == sorted(sample) and 0 < len(sample) <= 5000)
    need(meta["skuDays"] <= a["usedDrops"])
    need(meta["single"] + meta["skipped"] + len(sample) == meta["skuDays"])
    need(not meta["skipped"] or len(sample) == 5000)
    need(meta["capped"] <= len(sample))
    for span, wait, delay in sample:
        need(all(type(x) is int for x in (span, wait, delay)))
        need(delay == 60000 and 0 < span <= DAY * 1000 and 0 <= wait <= DAY * 1000)
        need(
            (span in (1000, 61000) or span % 300000 == 0)
            and (wait == 60000 or wait % 300000 == 0)
        )
    need(meta["daily"] <= len(sample) and meta["roundedDaily"] <= meta["daily"])
    need(meta["roundedSignal"] == meta["signal"])
    need(sum(wait < span for span, wait, _ in sample) == meta["roundedDaily"])
    need(sum(delay < span for span, _, delay in sample) == meta["roundedSignal"])


def validate(data):
    extension(data)
    need(data["plan"] == PLAN_PIN and data["base"] == source.PIN)
    if PLAN.exists():
        need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    earlier = source.frozen()
    need(data["rows"] == {k: earlier["audit"][k] for k in source.FILES["cosmetics"]})
    a = source.nonnegative(data["audit"])
    g = data["groups"]
    need(set(g) == {"all", "november", "other"})
    need(a["drops"] == earlier["markets"]["cosmetics"]["base"]["down"])
    need(0 < a["usedDrops"] <= min(a["drops"], a["entries"]))
    need(a["entries"] + a["warmup"] <= a["registrations"])
    need(g["all"]["opportunities"] == a["entries"])
    check = Counter()
    tally(check, 1, 1, 2, "expiry")
    keys = set(check) | {"end_" + event for event in EVENTS}
    for raw in g.values():
        need(set(raw) <= keys)
        r = source.nonnegative(raw)
        n = r["opportunities"]
        need(n == sum(r["end_" + why] for why in EVENTS))
        need(all(x <= n for x in r.values()))
        for suffix in ("Short", "Long"):
            d = r[f"poll{DAY}{suffix}"]
            s = r["signal60" + suffix]
            need(d == r["phase0" + suffix])
            need(d == r["both" + suffix] + r["lose" + suffix])
            need(s == r["both" + suffix] + r["add" + suffix])
            need(s + r["lose" + suffix] + r["neither" + suffix] == n)
            need(r["addEither"] <= r["add" + suffix])
            need(r["loseEither"] <= r["lose" + suffix])
            need(r["dailyFirstHour" + suffix] <= min(d, r[f"poll{HOUR}{suffix}"]))
            for label, choices in (("poll", POLL), ("signal", PUSH)):
                hits = [r[f"{label}{x}{suffix}"] for x in choices]
                need(hits == sorted(hits, reverse=True))
        need(r["signal5Short"] <= n - r["single"])
        for k in keys:
            if k.endswith("Short") and not k.startswith(("add", "lose", "neither")):
                need(r[k] <= r[k[:-5] + "Long"])
            need(g["all"].get(k, 0) == g["november"].get(k, 0) + g["other"].get(k, 0))
    return data


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return validate(json.loads(raw))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, metavar="COSMETICS_FOLDER")
    args = p.parse_args()
    data = frozen()
    if args.raw:
        need(capture(args.raw) == data)
    print("group interval n daily signal60 gained lost both neither")
    for name, g in data["groups"].items():
        for span in ("Short", "Long"):
            print(
                name,
                span,
                g["opportunities"],
                *(
                    g[k + span]
                    for k in ("poll86400", "signal60", "add", "lose", "both", "neither")
                ),
            )


if __name__ == "__main__":
    main()
