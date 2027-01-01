"""Two fresh checks, reserved for an announced event or spent on delayed leads."""

import argparse
import json
from collections import Counter, defaultdict
from datetime import date
from functools import lru_cache
from itertools import combinations
from pathlib import Path

from tools.sale_times import require, unique

from . import carry_market as market
from . import when_notice as notice

ROOT = market.source.ROOT
PLAN = ROOT / "research/wake-early-plan.ko.md"
OUT = ROOT / "results/wake-early.json"
PIN = "3473bb62d5d226fd4d3eeb4383ccb21891565c5285da6c94ec63a189d8affa72"
PAIRS = tuple(combinations(range(1, 9), 2))
SCORES = ("first", "episode", "ever")


def bit(t):
    return 1 << (t - 1) if t else 0


def mask(slots):
    return sum(map(bit, set(slots)))


def due(starts, threshold):
    """Use only the first observed tick meeting the target, or no check."""
    return next((i for i, t in enumerate(starts, 1) if t >= threshold), 0)


def measures(frequency, chosen):
    stats = Counter(dict.fromkeys(SCORES, 0))
    for goal, n in frequency.items():
        stats["first"] += n * bool(chosen & (goal & -goal))
        stats["episode"] += n * bool(chosen & market.first_run(goal))
        stats["ever"] += n * bool(chosen & goal)
    return stats


def horizons(frequency, horizon):
    result = Counter(
        registered=sum(frequency.values()),
        matches=0,
        last=0,
        next_lost=0,
        next_valid=0,
        single=0,
        censored=0,
    )
    for goal, n in frequency.items():
        if not goal:
            continue
        result["matches"] += n
        first = goal & -goal
        run = market.first_run(goal)
        result["single"] += n * (run == first)
        result["censored"] += n * bool(run & bit(horizon))
        if first == bit(horizon):
            result["last"] += n
        elif (first << 1) & goal:
            result["next_valid"] += n
        else:
            result["next_lost"] += n
    return result


def short_score(rows):
    """Each input is one watch, sequence of offsets, known lead and weight."""
    result = defaultdict(Counter)
    frequency = Counter()
    for goal, elapsed, lead, n in rows:
        frequency[goal] += n
        choices = {
            "fixed12": 3,
            "fixed13": 5,
            "fixed23": 6,
            "days3_7": mask(notice.consume((3, 7), elapsed)),
            "late": ((goal & -goal) << 1) & 7,
        }
        for lag in range(3):
            # A lag of one means the announcement arrives in time to use
            # the first subsequent release. No forced reads before the start.
            opening = due(elapsed, lead) if lead else 0
            hit = max(opening, lag) if opening else 0
            choices[f"advance{lag}"] = (bit(hit) * 3) & 7
        for name, selected in choices.items():
            result[name].update(measures({goal: n}, selected))
            result[name]["reads"] += n * selected.bit_count()
    return {"windows": horizons(frequency, 3), "policies": dict(result)}


def known(data):
    days = list(map(date.fromisoformat, data["campaigns"]["autumn"]["dates"]))
    output = {}
    for column, kind in enumerate(("price", "strict"), 1):
        rows = []
        for i, lead, codes, n in data["units"]["patterns"]:
            goal = mask(j for j, c in enumerate(codes, 1) if c[column])
            elapsed = [(d - days[i]).days for d in days[i + 1 : i + 4]]
            rows.append((goal, elapsed, lead, n))
        output[kind] = short_score(rows)
    return output


def active(page):
    by_product = defaultdict(set)
    for (branch, item, start), prices in page.products.items():
        if start <= page.day:
            by_product[branch, item].update(prices.values())
    return {k: next(iter(s)) for k, s in by_product.items() if len(s) == 1}


def registered(pages):
    """Free chain-wide mode of announced dates is computed at registration."""
    first = pages[0]
    prices = list(map(active, pages))
    calendar = Counter()
    future = set()
    for (b, k, t), values in first.products.items():
        if t > first.day and len(set(values.values())) == 1:
            calendar[t] += 1
            future.add((b, k))
    chosen = min(calendar, key=lambda t: (-calendar[t], t)) if calendar else None
    lead = (chosen - first.day).days if chosen else None
    elapsed = [(p.day - first.day).days for p in pages[1:]]
    goals = Counter()
    overlap = matches = 0
    for key, p in prices[0].items():
        goal = mask(
            j
            for j, later in enumerate(prices[1:], 1)
            if key in later and later[key] < p
        )
        goals[goal] += 1
        overlap += int(key in future)
        matches += int(key in future and bool(goal))
    return {
        "shared_date": str(chosen) if chosen else None,
        "promised": len(future),
        "enrolled_with_preview": overlap,
        "drop_with_preview": matches,
        "paths": sorted([k, n] for k, n in goals.items()),
        **short_score((k, elapsed, lead, n) for k, n in goals.items()),
    }


def autumn(folder, reference):
    pages = []
    for name in notice.launch.FILES:
        snap, prices = notice.launch.agenda.bulletin(folder / name)
        offers = {k: v for k, v in snap.offers.items() if k not in snap.blocked}
        pages.append(notice.page(snap.day, offers, prices))
    require(reference["units"] == notice.collect(pages))
    return {str(p.day): registered(pages[i : i + 4]) for i, p in enumerate(pages[:3])}


@lru_cache(maxsize=32768)
def choose(rows, missing, opening):
    """Rows carry (eligible, first or later eligible cut) masks per item.
    A reserved read is independent of stale leads. Combine coincident triggers.
    """
    selected = 0
    for t in range(1, 9):
        if selected.bit_count() == 2:
            break
        tick = bit(t)
        if tick == opening:
            selected |= tick
            continue
        if tick < opening and selected:
            continue
        prior = tick >> 1
        if prior & ~missing and any(
            eligible_cut & prior and not goal & selected for goal, eligible_cut in rows
        ):
            selected |= tick
    return selected


def choices(times, start):
    first = due(times, start)
    early = due(times, start - 86400)
    return {
        "before_open": mask((early, first)),
        "open_next": (bit(first) * 3) & 255,
        "even36": mask((3, 6)),
        "even48": mask((4, 8)),
    }


def aggregate(groups, opening, lost):
    out = Counter(reads=0, sent=0, lost=0, final=0, first=0, episode=0, ever=0)
    for (rows, sent, loss), n in groups.items():
        missing = loss if lost else 0
        attempts = choose(rows, missing, opening)
        out["reads"] += n * attempts.bit_count()
        out["sent"] += n * sent.bit_count()
        out["lost"] += n * (sent & missing).bit_count()
        out["final"] += n * bool(sent & 128 & ~missing)
        for goal, _ in rows:
            out.update(measures({goal: n}, attempts))
    return out


def sales(name, files):
    times, (start, _), _ = market.old.windows(name, files)
    fixed = choices([s for s, _ in times[1:]], start)
    opening = bit(due([s for s, _ in times[1:]], start))
    scans = [market.source.scan(ROOT / "artifacts/steam", f)[0] for f in files]
    markets = [[] for _ in market.source.MARKETS]
    frequency = Counter()
    for key in sorted(scans[0], key=lambda k: market.via_hash(f"carry-market/{k}")):
        _, cuts, goal = market.path([s.get(key) for s in scans])
        frequency[goal] += 1
        markets[key % len(markets)].append((goal, cuts))
    groups = Counter()
    for region, items in enumerate(markets):
        for pos in range(0, len(items), 5):
            label = f"carry-market/{name}/{region}/5/{pos}"
            missing = sum(
                1 << i
                for i in range(8)
                if int.from_bytes(market.via_hash(f"{label}/{i}"), "big") % 5 == 0
            )
            sent = 0
            for _, cuts in items[pos : pos + 5]:
                sent |= cuts
            r = tuple(sorted((g, g & c) for g, c in items[pos : pos + 5] if g))
            groups[r, sent, sent & missing] += 1
    total = sum(groups.values())
    constant = {
        k: {
            "slots": [t for t in range(1, 9) if bit(t) & s],
            "reads": total * s.bit_count(),
            **measures(frequency, s),
        }
        for k, s in fixed.items()
    }
    return {
        "groups": total,
        "windows": horizons(frequency, 8),
        "paths": sorted([k, n] for k, n in frequency.items()),
        "fixed": constant,
        "best": oracle(frequency),
        "alerts": {
            key: aggregate(groups, slot, loss)
            for key, slot, loss in (
                ("late", 0, False),
                ("hybrid", opening, False),
                ("late_loss", 0, True),
                ("hybrid_loss", opening, True),
            )
        },
    }


def oracle(frequency):
    scores = {slots: measures(frequency, mask(slots)) for slots in PAIRS}
    return {
        metric: max([s[metric], list(pair)] for pair, s in scores.items())
        for metric in SCORES
    }


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def source():
    require(notice.digest(notice.OUT) == notice.PIN)
    return notice.verify(read(notice.OUT))


def weekly(ticks, counts):
    clocks = {
        "wed_thu": (66, 90),
        "thu_sun": (90, 162),
        "even": (56, 112),
        "mon_thu_posthoc": (18, 90),
    }
    require(len(ticks) == len(counts) >= 6)
    require(ticks == sorted(set(ticks)) and 0 <= ticks[0] < ticks[-1] < 604800)
    slots = {
        name: sorted({due(ticks, h * 3600) for h in pair} - {0})
        for name, pair in clocks.items()
    }
    slots.update({"fixed34": [3, 4], "fixed36": [3, 6]})
    slots["best_posthoc"] = sorted(
        sorted(range(1, len(ticks) + 1), key=lambda k: -counts[k - 1])[:2]
    )
    return {
        key: {"slots": pair, "first": sum(counts[i - 1] for i in pair)}
        for key, pair in slots.items()
    }


def reservations(past, opening):
    """Prior public statistics and this week's announced opening only."""
    ticks = past["offsets"]
    first = past["first"]
    two = sorted(range(len(ticks)), key=lambda k: -first[k])[:2]
    targets = [(ticks[i] + (ticks[i - 1] if i else 0)) // 2 for i in two]
    return {
        "prior": targets,
        "prior_event": targets if opening is None else [targets[0], opening],
    }


def sequence(report):
    past = None
    trace = {}
    api = notice.launch
    announced = [market.old.seconds(s) for s, _ in market.source.EVENTS.values()]
    for at in range(api.FIRST, api.FIRST + 5 * api.WEEK, api.WEEK):
        key = api.raw.stamp(at)[:10]
        if past is not None:
            opening = next((s - at for s in announced if at <= s < at + api.WEEK), None)
            choices = reservations(past, opening)
            row = report[key]
            trace[key] = {}
            for mode, targets in choices.items():
                slots = sorted({due(row["offsets"], v) for v in targets} - {0})
                trace[key][mode] = {
                    "targets": targets,
                    "slots": slots,
                    "first": sum(row["first"][i - 1] for i in slots),
                }
        past = report[key]
    return trace


def mexico(archive):
    api = notice.launch
    table, counts = api.raw.read_steam(archive)
    report = {}
    for at in range(api.FIRST, api.FIRST + 5 * api.WEEK, api.WEEK):
        enrolled, _, _, _, first, _, _ = api.cohort(table, at, 80)
        ticks = sorted(t for t in counts if at <= t < at + api.WEEK)
        hist = Counter(first.values())
        paths = [hist[t] for t in ticks]
        offsets = [t - at for t in ticks]
        report[api.raw.stamp(at)[:10]] = {
            "registered": len(enrolled),
            "first": paths,
            "offsets": offsets,
            "policies": weekly(offsets, paths),
        }
    return report


def build(folder, archive):
    files = market.old.manifest()
    data = source()
    mx = mexico(archive)
    return {
        "plan": notice.digest(PLAN),
        "manifest": market.old.MANIFEST_HASH,
        "announced": known(data),
        "mx": mx,
        "sequence": sequence(mx),
        "prior": autumn(folder, data),
        "sales": {
            name: sales(name, files[i * 9 : i * 9 + 9])
            for i, name in enumerate(market.source.EVENTS)
        },
    }


def validate(data):
    require(data["plan"] == notice.digest(PLAN))
    require(data["manifest"] == market.old.MANIFEST_HASH)
    files = market.old.manifest()
    ref = source()
    require(data["announced"] == known(ref))
    mx = read(notice.launch.OUT)["weeks"]["80"]
    require(sorted(data["mx"]) == sorted(mx))
    require(data["sequence"] == sequence(data["mx"]))
    for k, row in data["mx"].items():
        baseline = mx[k]
        require(row["registered"] == baseline["enrolled"])
        require(sum(row["first"]) == baseline["first"])
        require(row["policies"] == weekly(row["offsets"], row["first"]))
    days = list(map(date.fromisoformat, ref["campaigns"]["autumn"]["dates"]))
    require(sorted(data["prior"]) == [str(t) for t in days[:3]])
    for i, day in enumerate(days[:3]):
        entry = data["prior"][str(day)]
        elapsed = [(d - day).days for d in days[i + 1 : i + 4]]
        lead = (date.fromisoformat(entry["shared_date"]) - day).days
        check = short_score((g, elapsed, lead, n) for g, n in entry["paths"])
        require(all(entry[k] == v for k, v in check.items()))
        require(
            0
            <= entry["drop_with_preview"]
            <= entry["enrolled_with_preview"]
            <= entry["promised"]
        )
    require(notice.digest(market.OUT) == market.PIN)
    old = read(market.OUT)["panels"]
    require(sorted(data["sales"]) == sorted(old))
    for i, name in enumerate(market.source.EVENTS):
        panel = data["sales"][name]
        first = old[name]
        base = first["data"]["5"]
        require(panel["groups"] == base["groups"])
        f = dict(panel["paths"])
        require(panel["windows"] == horizons(f, 8))
        require(panel["windows"]["registered"] == sum(first["enrolled"]))
        require(panel["windows"]["matches"] == sum(first["first"]))
        require(panel["best"] == oracle(f))
        times, (start, _), _ = market.old.windows(name, files[i * 9 : i * 9 + 9])
        for key, s in choices([s for s, _ in times[1:]], start).items():
            result = panel["fixed"][key]
            require(
                mask(result["slots"]) == s
                and result["reads"] == s.bit_count() * panel["groups"]
            )
            require(all(result[k] == v for k, v in measures(f, s).items()))
        require(
            sorted(panel["alerts"]) == ["hybrid", "hybrid_loss", "late", "late_loss"]
        )
        for mode, report in panel["alerts"].items():
            require(report["sent"] == base["methods"]["cut"]["sent"])
            require(
                report["lost"]
                == (base["methods"]["cut"]["lost"] if mode.endswith("loss") else 0)
            )
            require(report["reads"] <= 2 * panel["groups"])
            require(
                0
                <= report["first"]
                <= report["episode"]
                <= report["ever"]
                <= panel["windows"]["matches"]
            )
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    for flag in ("record", "replay"):
        group.add_argument(
            "--" + flag, type=Path, nargs=2, metavar=("AUTUMN", "MEXICO")
        )
    args = parser.parse_args()
    if args.record:
        OUT.write_text(
            json.dumps(validate(build(*args.record)), sort_keys=True, indent=2) + "\n"
        )
    else:
        require(notice.digest(OUT) == PIN)
    data = validate(read(OUT))
    if args.replay:
        require(data == build(*args.replay))
    print("Wake early", notice.digest(OUT), data["announced"]["price"]["windows"])


if __name__ == "__main__":
    main()
