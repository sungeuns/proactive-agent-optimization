"""Replay equal-text price and shipping watches across two tools and four themes."""

import argparse
import json
from collections import Counter
from hashlib import sha256

from . import markup_channel as channel
from . import markup_live as live
from . import markup_shape as shape
from .markup_live import END, LIMIT, RUNS, exact, fields, need, parse

PLAN = channel.PLAN.with_name("markup-theme-plan.ko.md")
OUT = channel.OUT.with_name("markup-theme.json")
THEMES = ("ipsum", "twentytwentythree", "twentytwentyfour", "twentytwentyfive")
HERMES = "3158e0779add50282a6fa69e16e4eb2a26a9a623"
MODES = ("markdown", "hermes")
VARIANTS = "ABFD"
METHODS = tuple(mode + v for mode in MODES for v in VARIANTS)
PRIMARY = {
    "short-sale": "HHP",
    "long-sale": "HHP",
    "brief-sale": "HPH",
    "long-postage": "HHL",
    "brief-postage": "HLH",
}
CONTROLS = {"never": "HHH", "revoke": "HHP", "expiry": "HHP", "stale": "HHL"}
CASES = PRIMARY | CONTROLS


def measured(theme, run):
    need(theme in THEMES and run in RUNS)
    return OUT.parent / "measured" / f"markup-theme-{theme}-{run}.json"


def publications(row, name, cart, html, index):
    # A, B and F are text-matched. D is a separate small document.
    need(row["paired"] is True and row["sameText"] is True)
    sizes, hashes = row["bytes"], row["hashes"]
    fields(sizes, VARIANTS)
    fields(hashes, VARIANTS)
    for v in VARIANTS:
        need(type(sizes[v]) is int and 0 < sizes[v] <= 800 * 1024)
        channel.digest(hashes[v])
        if v != "D":
            scope = (cart["unit"], cart["shipping"], name == "short-sale", v)
            channel.remember(index, ("size", scope), sizes[v])
            channel.remember(index, ("html", hashes[v]), scope)
    need(len(set(hashes.values())) == len(VARIANTS))
    need(sizes["D"] == len(html) < sizes["A"] < sizes["F"])
    need(sizes["F"] == sizes["B"] - len("<article></article>"))
    need(hashes["D"] == sha256(html).hexdigest())


def read(row, name, step, cart, index, _):
    disclosed, html, text = shape.notice(name, step, cart)
    publications(row, name, cart, html, index)
    active = () if row["revoked"] else METHODS
    fields(row["seen"], active)
    fields(row["extract"], active)
    need(isinstance(row["carts"], dict))
    expected, samples = {}, {}
    for method in active:
        mode, v = method[:-1], method[-1]
        record = row["extract"][method]
        if v == "D":
            if mode == "markdown":
                shape.short_read(record, mode, text)
            else:
                # Chromium's innerText inserts a blank line after the heading.
                body = text.replace("\n", "\n\n").encode()
                exact(
                    record,
                    {
                        "bytes": len(body),
                        "sha256": sha256(body).hexdigest(),
                        "quotes": 1,
                        "gets": 1,
                        "ld": False,
                        "truncated": False,
                        "extractor": "browser_exec",
                    },
                )
            expected[method] = channel.quote("line", disclosed)
        else:
            value = channel.extracted(
                mode,
                record,
                row["seen"][method],
                cart,
                index,
                extractor="browser_exec" if mode == "hermes" else "readability",
            )
            if record["truncated"]:
                need(value["source"] == "unknown")
                if mode == "hermes":
                    need(record["bytes"] == 0)
            props = record if mode == "hermes" else shape.comparable(mode, record)
            channel.remember(index, (mode, "input", row["hashes"][v]), (props, value))
            expected[method] = value
        samples[method] = dict(
            record, html_bytes=row["bytes"][v], checked=method in row["carts"]
        )
    exact(row["seen"], expected)
    return expected, samples


def audit(theme, run, data):
    check = channel.replay(
        run,
        data,
        plan=PLAN,
        cases=CASES,
        methods=METHODS,
        read=read,
        extra=("theme", "hermes"),
    )
    need(theme in THEMES and data["theme"] == theme)
    short, long = (case["phases"][0]["bytes"] for case in data["cases"][:2])
    need(all(short[v] < long[v] for v in "ABF"))
    requests = Counter(
        method[:-1]
        for rows in check[2].values()
        for samples, _ in rows
        for method in samples
    )
    exact(data["openclaw"], {"version": channel.VERSION, "gets": requests["markdown"]})
    exact(data["hermes"], {"version": HERMES, "gets": requests["hermes"]})
    return check


def mechanism(audits, mode):
    """Trace discordant F/B displays without making the hypothesis an audit rule."""
    b, f = mode + "B", mode + "F"
    result = {
        "early": Counter(gained=0, lost=0),
        "late": Counter(gained=0, lost=0),
        "gained": Counter(supported=0, violations=0),
        "lost": Counter(supported=0, violations=0),
    }
    high = channel.quote("line", live.offer("H"))
    for trials, _, observations in audits:
        for name, schedule in PRIMARY.items():
            case = trials[name]
            if case[b]["hits"] == case[f]["hits"]:
                continue
            winner, missed = (f, b) if case[f]["hits"] else (b, f)
            outcome = "gained" if winner == f else "lost"
            late = schedule in ("HHP", "HHL")
            result["late" if late else "early"][outcome] += 1
            first, seen = observations[name][1]
            second, _ = observations[name][2]
            supports = (
                late
                and seen[missed]["source"] in ("unknown", "conflict")
                and first[missed]["checked"]
                and not second[missed]["checked"]
                and seen[winner] == high
                and not first[winner]["checked"]
                and second[winner]["checked"]
            )
            result[outcome]["supported" if supports else "violations"] += 1
    return result


def inner_text(audits):
    """Compare the three full pages on the separate Hermes browser surface."""
    counts = Counter(active=0, complete=0, identical=0)
    for _, _, observations in audits:
        for phases in observations.values():
            for records, _ in phases:
                if not records:
                    continue
                counts["active"] += 1
                full = [records["hermes" + v] for v in "ABF"]
                if not any(row["truncated"] for row in full):
                    counts["complete"] += 1
                    hashes = {row["sha256"] for row in full}
                    counts["identical"] += int(len(hashes) == 1)
    return counts


def aggregate(audits):
    def total(names):
        return {
            m: live.sum_counts(t[n][m] for t, _, _ in audits for n in names)
            for m in METHODS
        }

    def compare(names):
        paired = {}
        for mode in MODES:
            for left, right in ("BA", "FB", "DF"):
                new, old = mode + left, mode + right
                counts = Counter(both=0, gained=0, lost=0, neither=0)
                for trials, _, _ in audits:
                    for name in names:
                        case = trials[name]
                        counts[live.outcome(case[new]["hits"], case[old]["hits"])] += 1
                paired[f"{new}_vs_{old}"] = counts
        return {"totals": total(names), "paired": paired}

    def maxima(names, start):
        rows = [r for _, t, _ in audits for name in names for r in t[name][start:]]
        return {k: max(row[k] for row in rows) for k in rows[0]}

    # Compare the same store, reader, publication, timing and description length.
    # The one-paragraph sale has no matched postage arm.
    matched = {
        m: Counter(both=0, sale_only=0, postage_only=0, neither=0) for m in METHODS
    }
    for trials, _, _ in audits:
        for timing in ("long", "brief"):
            sale = trials[timing + "-sale"]
            postage = trials[timing + "-postage"]
            for m in METHODS:
                result = live.outcome(sale[m]["hits"], postage[m]["hits"])
                label = {"gained": "sale_only", "lost": "postage_only"}.get(
                    result, result
                )
                matched[m][label] += 1

    registration = {m: Counter() for m in METHODS}
    extraction = {m: Counter() for m in METHODS}
    for _, _, observations in audits:
        for name in PRIMARY:
            for step, (samples, seen) in enumerate(observations[name]):
                totals = registration if step == 0 else extraction
                for m, record in samples.items():
                    totals[m].update(
                        reads=1,
                        html_bytes=record["html_bytes"],
                        extracted_bytes=record["bytes"],
                        quotes=record["quotes"],
                        quotes_present=int(record["quotes"] > 0),
                        lines=int(seen[m]["source"] == "line"),
                        truncated=int(record["truncated"]),
                        ld=int(record["ld"]),
                    )

    probes = 3 * len(CASES) * len(audits)
    overall = total(CASES)
    checks = sum(c["with_registration"] for c in overall.values())
    reads = Counter()
    for method, scores in overall.items():
        reads[method[:-1]] += scores["reads"] + scores["watches"]
    return {
        **compare(PRIMARY),
        "by_change": {
            change: compare([n for n in PRIMARY if n.endswith("-" + change)])
            for change in ("sale", "postage")
        },
        "matched_change": matched,
        "mechanism": {mode: mechanism(audits, mode) for mode in MODES},
        "inner_text": inner_text(audits),
        "registration": registration,
        "extraction": extraction,
        "combined": {
            m: live.sum_counts([registration[m], extraction[m]]) for m in METHODS
        },
        "max_primary_us": maxima(PRIMARY, 1),
        "max_us": maxima(CASES, 0),
        "accounting": {
            "probes": probes,
            "agent_carts": checks,
            "all_carts": probes + checks,
            "orders": 0,
            "restarts": len(CASES) * len(audits),
            "page_reads": sum(reads.values()),
            "openclaw_gets": reads["markdown"],
            "hermes_gets": reads["hermes"],
        },
        "cases": {
            name: {
                m: {
                    k: c[k]
                    for k in (
                        "watches",
                        "checks",
                        "hits",
                        "first_hit",
                        "timely_receipts",
                    )
                }
                for m, c in total([name]).items()
            }
            for name in PRIMARY
        },
        "controls": {name: total([name]) for name in CONTROLS},
    }


def report():
    files, themes, all_runs = {}, {}, []
    # Do not count relabeled copies of one store or one theme as independent runs.
    inputs = {}
    for theme in THEMES:
        runs, files[theme] = [], {}
        for run in RUNS:
            raw = measured(theme, run).read_bytes()
            files[theme][run] = sha256(raw).hexdigest()
            data = parse(raw)
            runs.append(audit(theme, run, data))
            for case in data["cases"]:
                for row in case["phases"]:
                    for v in "ABF":
                        channel.remember(inputs, row["hashes"][v], theme)
        need(runs[0][1] != runs[1][1])
        themes[theme] = aggregate(runs)
        all_runs.extend(runs)
    return {
        "plan_sha256": sha256(PLAN.read_bytes()).hexdigest(),
        "measured_sha256": files,
        "deadline_us": END,
        "limit_krw": LIMIT,
        "themes": themes,
        "pooled": aggregate(all_runs),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    doc = report()
    if args.write:
        OUT.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    exact(parse(OUT.read_bytes()), doc)
    print("Theme and reader trials verified", doc["pooled"]["accounting"])


if __name__ == "__main__":
    main()
