"""One-week public Amazon drop batches on recorded observations, offline only."""

import argparse
import json
import subprocess
from bisect import bisect_left
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_retail as retail

source = retail.source
STEM = "lantern-latch-pulse-gap-market"
PLAN = source.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = source.ROOT / "results/measured" / f"{STEM}.json"
REDUCER = Path(__file__).with_suffix(".cpp")
PLAN_SHA = "a704122afb0f299b05cf314ca28bd773dcdd297c287a326fa4c6f7b3b4731fc5"
CPP_SHA = "6f49ce19476b5370ebf22f088be791e2110e4ea65208f87803a8e2b7f85c07a0"
PIN = "9b012198555c3904f637c2aaf15cfbdd5b2d16dc3debb95913cee13c097bfedb"
CREDIT = {
    "source": source.SOURCE,
    "archive": source.SHA,
    "members": ["crawl1.txt", "crawl2.txt"],
    "credit": retail.CREDIT["credit"],
    "changes": "Simulated weekly public drop batching at the first observed UTC product-hour quote. Includes shipping, missing-hour censoring and interval sensitivity. No individual listings or real alerts.",
}
WEEK = retail.WEEK
YEARS = ("2014", "2015")
SIZES = ("one", "few", "many")
WINDOWS = (0, 15, 60, 120)
DELAYS = (0, 10, 60)
PERIODIC = {f"hours_{k}": (*range(1800, WEEK, 3600 * k), WEEK) for k in (1, 3)}
COUNTS = (
    "registered",
    "catalogs",
    "complete",
    "missing",
    "test_pairs",
    "no_pairs",
    "silent",
    "frames",
    "episodes",
    "after_gap",
    "censored",
    "close",
)
FIELDS = (
    "requests",
    "sent",
    "frames",
    "bytes",
    "found",
    "within3h",
    "both_within3h",
    "bracketed3h",
    "both_bracketed3h",
)


def name(window, delay):
    return f"w{window}_d{delay}"


ARMS = (*PERIODIC, *(name(w, d) for w in WINDOWS for d in DELAYS))


def compile_reducer(folder):
    """Reuse enrollment, terms and intervals verbatim, adding the evaluation drops."""
    require(source.digest(source.REDUCER) == retail.BASE_SHA)
    require(source.digest(retail.REDUCER) == retail.CPP_SHA)
    require(source.digest(REDUCER) == CPP_SHA)
    base = source.REDUCER.read_text().split("int main(", 1)[0]
    original = retail.REDUCER.read_text().split("int main(", 1)[0]
    newline = r"cout<<'\n';"
    require(original.split("void report()", 1)[0].count(newline) == 1)
    first = original.replace(
        newline, "market(slots,p,TRAIN,STOP,MONDAY,cap);" + newline, 1
    )
    second = first.replace("TRAIN = 28*24", "TRAIN = 14*24").replace(
        "16377*24-1", "16659*24-1"
    )
    both = "namespace panel1 {\n" + first + "}\nnamespace panel2 {\n" + second + "}\n"
    unit = base + REDUCER.read_text().replace("// INSERT RETAIL HERE", both)
    binary = Path(folder) / "market"
    subprocess.run(
        [
            "g++",
            "-O3",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-std=c++17",
            "-x",
            "c++",
            "-",
            "-o",
            binary,
        ],
        input=unit.encode(),
        check=True,
    )
    return binary


def parse(text, verify_prior=False):
    """Join the independent public drops to previously reported private entries."""
    extra = defaultdict(list)
    rows = []
    for line in text.splitlines():
        if line.startswith("w "):
            line, records = line.split(" ~ ")
            shop = int(line.split()[1])
            pairs, after_gap, censored, cap, *changes = map(int, records.split())
            triples = iter(changes)
            drops = list(zip(triples, triples, triples, strict=True))
            require(0 <= pairs <= 168 and len(drops) <= pairs and cap >= 0)
            require(all(0 <= t < WEEK and 0 < b < a < 2**40 for t, a, b in drops))
            extra[shop].append((pairs, after_gap, censored, cap, drops))
        rows.append(line)
    meta, bins, shops = retail.parse("\n".join(rows))
    if verify_prior:
        previous = retail.read()
        counts, schedules = retail.panel(shops)
        require(meta | counts == previous["counts"] and bins == previous["half_hours"])
        require(schedules == previous["rows"])
    groups = []
    for shop, watches in shops.items():
        items = []
        for (_, gaps, spans), (pairs, after_gap, censored, cap, drops) in zip(
            watches, extra[shop], strict=True
        ):
            require([s[1] for s in spans] == [t for t, a, b in drops if b <= cap < a])
            items.append((gaps, spans, pairs, after_gap, censored, cap, drops))
        groups.extend(items[i : i + 20] for i in range(0, len(items), 20))
    return meta, groups


def publish(drops, window):
    """Never consult a cap. Include drops on the deadline and preserve second zero."""
    body = bytearray()
    end = 0
    for t, i, a, b in drops:
        if body and t > end:
            yield end, bytes(body)
            body.clear()
        if not body:
            end = min(WEEK, t + window * 60)
        body.extend(i.to_bytes(2) + t.to_bytes(4) + a.to_bytes(5) + b.to_bytes(5))
    if body:
        yield end, bytes(body)


def unpack(messages, caps):
    """Private thresholds are consulted only after a complete batch exists."""
    for at, body in messages:
        require(body and len(body) % 16 == 0)
        qualifies = False
        for j in range(0, len(body), 16):
            i = int.from_bytes(body[j : j + 2])
            t = int.from_bytes(body[j + 2 : j + 6])
            a = int.from_bytes(body[j + 6 : j + 11])
            b = int.from_bytes(body[j + 11 : j + 16])
            require(i < len(caps) and t <= at <= WEEK and 0 < b < a)
            qualifies |= b <= caps[i] < a
        yield at, qualifies


def schedule(arrivals, delay):
    visits = []
    for issued, qualifies in arrivals:
        t = issued + delay * 60
        if t >= WEEK or len(visits) == 14:
            break
        if qualifies:
            visits.append(t)
    return (*visits, WEEK)


def hits(spans, ticks):
    """Episode indices preserve coincident entries from separate products."""
    found = 0
    quick = set()
    bracket = set()
    for i, (prev, start, last, end) in enumerate(spans):
        t = ticks[bisect_left(ticks, start)]
        if t < end:
            found += 1
            if t - start <= 10800:
                quick.add(i)
            if t <= last and t - prev <= 10800:
                bracket.add(i)
    return found, quick, bracket


def blank():
    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "arms": {k: dict.fromkeys(FIELDS, 0) for k in ARMS},
    }


def batch(panel, group):
    """One catalog, including inactive watches. Missing data never triggers a visit."""
    require(1 <= len(group) <= 20)
    spans = []
    caps = []
    drops = []
    c = panel["counts"]
    c["catalogs"] += 1
    c["registered"] += len(group)
    c["no_pairs"] += not any(row[2] for row in group)
    for i, (gaps, entries, pairs, after_gap, censored, cap, edits) in enumerate(group):
        c["complete"] += not gaps
        c["missing"] += gaps
        c["test_pairs"] += pairs
        c["after_gap"] += after_gap
        c["censored"] += censored
        caps.append(cap)
        spans.extend(entries)
        drops.extend((t, i, a, b) for t, a, b in edits)
    drops.sort()
    c["silent"] += not drops
    c["frames"] += len(drops)
    c["episodes"] += len(spans)
    c["close"] += sum(end > WEEK for _, _, _, end in spans)
    _, hourly, strict = hits(spans, PERIODIC["hours_1"])

    def add(key, ticks):
        row = panel["arms"][key]
        found, quick, bracket = hits(spans, ticks)
        row["requests"] += len(ticks)
        row["found"] += found
        row["within3h"] += len(quick)
        row["bracketed3h"] += len(bracket)
        row["both_within3h"] += len(hourly & quick)
        row["both_bracketed3h"] += len(strict & bracket)
        return row

    for key, ticks in PERIODIC.items():
        add(key, ticks)
    for window in WINDOWS:
        messages = list(publish(drops, window))
        arrivals = list(unpack(messages, caps))
        size = sum(len(body) for _, body in messages)
        require(size == 16 * len(drops))
        for delay in DELAYS:
            row = add(name(window, delay), schedule(arrivals, delay))
            row["sent"] += len(messages)
            row["frames"] += len(drops)
            row["bytes"] += size


def panel(text, year):
    meta, groups = parse(text, verify_prior=year == "2014")
    parts = {s: blank() for s in SIZES}
    for group in groups:
        size = "one" if len(group) == 1 else "few" if len(group) <= 5 else "many"
        batch(parts[size], group)
    return {"source": meta, "parts": parts}


def totals(doc, year="2014", size="all"):
    """Catalog-size bands: one, few (2–5), many (6–20). Never pool years."""
    require(year in YEARS and size in (*SIZES, "all"))
    group = doc["panels"][year]["parts"]
    parts = list(group.values()) if size == "all" else [group[size]]
    counts = {key: sum(p["counts"][key] for p in parts) for key in COUNTS}
    arms = {}
    for key in ARMS:
        row = {f: sum(p["arms"][key][f] for p in parts) for f in FIELDS}
        row["late"] = row["found"] - row["within3h"]
        row["missed"] = counts["episodes"] - row["found"]
        row["operations"] = row["sent"] + row["requests"]
        arms[key] = row
    return counts | {"arms": arms}


def measure():
    require(source.digest(PLAN) == PLAN_SHA and source.digest(source.ZIP) == source.SHA)
    with TemporaryDirectory() as tmp:
        binary = compile_reducer(tmp)
        with subprocess.Popen(
            [
                "tar",
                "--use-compress-program=pigz",
                "-xOf",
                source.ZIP,
                *CREDIT["members"],
            ],
            stdout=subprocess.PIPE,
        ) as data:
            out = subprocess.run(
                [binary], stdin=data.stdout, stdout=subprocess.PIPE, check=True
            )
            require(data.wait() == 0)
    parts = out.stdout.decode("ascii").split("NEXT\n")
    panels = {year: panel(text, year) for year, text in zip(YEARS, parts, strict=True)}
    return check(
        {
            "credit": CREDIT,
            "plan": PLAN_SHA,
            "reducer": CPP_SHA,
            "reference": retail.PIN,
            "panels": panels,
        }
    )


def check(doc):
    require(set(doc) == {"credit", "plan", "reference", "reducer", "panels"})
    require(doc["credit"] == CREDIT and doc["plan"] == PLAN_SHA == source.digest(PLAN))
    require(
        doc["reducer"] == CPP_SHA == source.digest(REDUCER)
        and doc["reference"] == retail.PIN
    )
    require(set(doc["panels"]) == set(YEARS))
    for year in YEARS:
        p = doc["panels"][year]
        require(set(p) == {"source", "parts"} and set(p["parts"]) == set(SIZES))
        for part in p["parts"].values():
            require(
                set(part["counts"]) == set(COUNTS) and set(part["arms"]) == set(ARMS)
            )
            require(all(type(v) is int and v >= 0 for v in part["counts"].values()))
            for arm in part["arms"].values():
                require(
                    set(arm) == set(FIELDS)
                    and all(type(v) is int and v >= 0 for v in arm.values())
                )
        m = p["source"]
        require(set(m) == set(retail.META.split()))
        require(all(type(n) is int and n >= 0 for n in m.values()))
        require(m["rows"] == (188916712 if year == "2014" else 20740268))
        c = totals(doc, year)
        hours = 672 if year == "2014" else 336
        require(
            0
            < m["sellers"]
            <= c["catalogs"]
            <= m["registered"]
            <= m["valid"]
            <= m["anchors"]
        )
        require(
            hours * 3 // 4 * m["registered"]
            <= m["train_pairs"]
            <= hours * m["registered"]
        )
        require(all(c[k] == m[k] for k in ("registered", "missing", "test_pairs")))
        if year == "2014":
            prev = retail.read()["counts"]
            require(all(prev[k] == n for k, n in m.items()))
            require(all(prev[k] == c[k] for k in ("catalogs", "complete", "episodes")))
        for size in SIZES:
            s = totals(doc, year, size)
            n = s["catalogs"]
            require(s["complete"] <= s["registered"])
            require(s["after_gap"] <= s["missing"] and s["censored"] <= s["missing"])
            low, high = {"one": (1, 1), "few": (2, 5), "many": (6, 20)}[size]
            require(
                low * n <= s["registered"] <= high * n
                and s["no_pairs"] <= s["silent"] <= n
            )
            require(
                s["episodes"]
                <= s["frames"]
                <= s["test_pairs"]
                <= 168 * s["registered"] - s["missing"]
            )
            require(s["censored"] + s["close"] <= s["episodes"])
            hourly = s["arms"]["hours_1"]
            for key, a in s["arms"].items():
                require(s["close"] <= a["found"] <= s["episodes"])
                require(a["bracketed3h"] <= a["within3h"] <= a["found"])
                require(a["both_bracketed3h"] <= a["both_within3h"])
                for f in ("within3h", "bracketed3h"):
                    require(a["both_" + f] <= min(a[f], hourly[f]))
                    require(a[f] + hourly[f] - a["both_" + f] <= s["episodes"])
                if key in PERIODIC:
                    # The 3-hour checks are a subset of the hourly schedule.
                    require(a["both_within3h"] == a["within3h"])
                    require(a["both_bracketed3h"] == a["bracketed3h"])
                    require(
                        a["requests"] == n * len(PERIODIC[key])
                        and not (a["sent"] or a["frames"] or a["bytes"])
                    )
                else:
                    require(
                        n <= a["requests"] <= n + min(14 * n, s["episodes"])
                        and n - s["silent"] <= a["sent"] <= a["frames"] == s["frames"]
                    )
                    require(a["bytes"] == a["frames"] * 16)
                    require(a["sent"] == s["arms"][key.split("_")[0] + "_d0"]["sent"])
    return doc


def read():
    require(source.digest(FILE) == PIN)
    doc = json.loads(FILE.read_bytes(), object_pairs_hook=unique)
    require(retail.canonical(doc) == FILE.read_bytes())
    return check(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    for flag in ("measure", "replay", "verify"):
        actions.add_argument("--" + flag, action="store_true")
    args = parser.parse_args()
    if args.measure:
        result = measure()
        with FILE.open("xb") as sink:
            sink.write(retail.canonical(result))
        print(source.digest(FILE))
    else:
        result = read()
        if args.replay:
            require(measure() == result)
    for year in YEARS:
        r = totals(result, year)
        print(year, {k: r[k] for k in COUNTS}, r["arms"]["w60_d0"])
