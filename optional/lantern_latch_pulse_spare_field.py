"""Second-route choices under identical attempt ceilings and explicit outages."""

import argparse
import json
import sys

from tools import lantern_latch_pulse_pace_direct as sparse
from tools import lantern_latch_pulse_spare as schedule
from tools import lantern_latch_pulse_spare_policy as policy
from tools import lantern_latch_pulse_tail as tail
from tools import lantern_latch_pulse_tail_resume as resume
from tools.sale_times import require, unique

from . import lantern_latch_pulse_tail_field as field

q = field.q
STEM = "lantern-latch-pulse-spare"
PLAN = q.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = q.BASE / f"{STEM}.json"
PLAN_SHA = "f236101da23cb00967d6796a1c34ff939ded548e3e2cf0c8860d6d060abf8a18"
PIN = "df2dee9b4fa5b1e7728895b409a13ef1dc976550e8ab64575f04cefe77924eda"
PANELS = {
    "jun25": (
        "2025-06",
        "6259b1f46096d8622830b24e2897e3016dddb028971e306d74666809db9b7218",
    ),
    "sep25": (
        "2025-09",
        "652455bd4ea79b89c0ffb09f679dfb543cf5d88791732ee93ed7fc22c7687ee5",
    ),
}
CREDIT = field.CREDIT | {
    "sha256": dict((field.PANELS | PANELS).values()),
    "changes": "Fitted and tested simulated second contacts on synchronized price observations. No user data, actual sales or alerts.",
}
MASKS = {
    "open": (),
    "third": schedule.OPTIONAL[2::3],
    "burst": tuple(range(10, 15)),
    "gap": tuple(range(8, 17)),
    "closed": schedule.OPTIONAL,
}
BUDGETS = (1, 2, 4, 6, 8, 15)
COUNTS = ("groups", "episodes", "oracle_found", "full_bytes", "drop_bytes", "signals")
METRICS = (
    *policy.METRICS,
    "bytes",
    "with64",
    "signal_bytes",
    "vs_fixed_wins",
    "vs_fixed_losses",
    "vs_first_wins",
    "vs_first_losses",
    "vs_primary_wins",
)


def blocks(month, sha, days):
    raw = field.field.d.daily(month, sha, days)
    support, paths = field.field.panel.cohorts(raw, 25)
    samples = []
    for rows in paths.values():
        for j in range(0, len(rows) - 9, 10):
            block = [tuple(s) for s in rows[j : j + 10]]
            samples.append(
                (tuple(zip(*block, strict=True)), field.single.limits("all", 0, block))
            )
    print(month, support["source_prices"], len(samples), file=sys.stderr, flush=True)
    return support | {"groups": len(samples)}, samples


def fit():
    samples = []
    for month, sha in field.PANELS.values():
        samples.extend(blocks(month, sha, 31)[1])
    truth = [policy.Catalog(*sample) for sample in samples]
    require(
        (len(samples), sum(len(c.ends) for c in truth), sum(len(c.base) for c in truth))
        == (3658, 20987, 14703)
    )
    return schedule.train(samples)


class Meter:
    """Reuse an encoded reply only for the exact same cursor and visit."""

    def __init__(self, catalog):
        self.catalog = catalog
        self.frames = {}
        self.cache = {}
        self.drop = self.full = self.signals = 0
        keys = field.KEYS
        w = tail.Window(10, 32)
        prev = {}
        for t, prices in enumerate(catalog.rows, 1):
            self.frames[t] = w.push(t, prices)
            now = dict(zip(keys, prices, strict=True))
            if t > 5:
                latest = sparse.totals(t, prices)
                current = sparse.unpack(t, keys, latest)
                self.full += len(latest) + len(sparse.stamp(t, t + 1))
                body = sparse.encode(t, t, t + 1, prev, now)
                self.drop += len(body)
                self.signals += bool(body)
                found = (
                    field.read_candidates("direct", body, t, t - 1, catalog.caps)
                    if body
                    else {}
                )
                require(bool(body) == (t in catalog.bells) and current == now)
                require(found == {i: (t, current[keys[i]]) for i in catalog.hits[t]})
            prev = now

    def reply(self, t, after):
        if (t, after) not in self.cache:
            body = resume.offer(t, 10, after, self.frames[t])
            found = resume.match(t, self.catalog.caps, body, after)
            expected = {
                i: (start, self.catalog.rows[t - 1][i])
                for i, start in self.catalog.active[t]
                if start > after
            }
            require(found == expected)
            self.cache[t, after] = len(body) + len(sparse.stamp(t, t + 1)), len(found)
        return self.cache[t, after]

    def cost(self, attempts, blocked):
        after = 5
        size = count = 0
        for t in sorted((*schedule.PRIMARY, *attempts)):
            size += len(resume.request(after))
            if t not in blocked:
                reply, n = self.reply(t, after)
                size += reply
                count += n
                after = t
        result = self.catalog.score(attempts, blocked)
        require(count == result["found"])
        return result | {"bytes": size, "with64": size + 64 * (5 + len(attempts))}


def arms(budget):
    return policy.ARMS if budget in BUDGETS else ("primary", "spread", "fixed")


def blank(budget):
    return dict.fromkeys(COUNTS, 0) | {
        "arms": {a: dict.fromkeys(METRICS, 0) for a in arms(budget)}
    }


def add(target, source):
    for k, v in source.items():
        target[k] += v


def replay(results, rows, caps, model):
    c = policy.Catalog(rows, caps)
    block = list(zip(*rows, strict=True))
    require(c.ends == field.truth(block, caps)[0])
    m = Meter(c)
    for budget in range(16):
        common = {
            a: c.trace(a, model, budget, ()) for a in arms(budget) if a != "retry"
        }
        for condition, blocked in MASKS.items():
            out = results[condition][str(budget)]
            upper = c.upper(budget, blocked)
            add(
                out,
                {
                    "groups": 1,
                    "episodes": len(c.ends),
                    "oracle_found": upper,
                    "full_bytes": m.full,
                    "drop_bytes": m.drop,
                    "signals": m.signals,
                },
            )
            visited = {}
            for a in arms(budget):
                times = (
                    common[a] if a != "retry" else c.trace(a, model, budget, blocked)
                )
                if times not in visited:
                    visited[times] = m.cost(times, blocked)
                stats = visited[times]
                require(len(c.base) <= stats["found"] <= upper and len(times) <= budget)
                dst = out["arms"][a]
                add(dst, stats)
                if a in ("bell", "first", "learned", "retry"):
                    sig = 17 * m.signals if a == "bell" else m.drop
                    add(
                        dst,
                        {
                            "signal_bytes": sig,
                            "bytes": sig,
                            "with64": sig + 64 * m.signals,
                        },
                    )
                n = stats["found"]
                dst["vs_primary_wins"] += n > len(c.base)
                for ref in ("fixed", "first"):
                    if ref in common:
                        other = visited.get(common[ref])
                        if other is None:
                            other = visited[common[ref]] = m.cost(common[ref], blocked)
                        dst[f"vs_{ref}_wins"] += n > other["found"]
                        dst[f"vs_{ref}_losses"] += n < other["found"]


def measure():
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA)
    model = fit()
    doc = {"plan": PLAN_SHA, "model": model, "credit": CREDIT, "panels": {}}
    for key, (month, sha) in PANELS.items():
        support, samples = blocks(month, sha, 30)
        results = {k: {str(b): blank(b) for b in range(16)} for k in MASKS}
        for rows, caps in samples:
            replay(results, rows, caps, model)
        doc["panels"][key] = {"support": support, "results": results}
    check(doc)
    return doc


def totals(doc, condition="open", budget=4, keys=tuple(PANELS)):
    result = blank(budget)
    for key in keys:
        row = doc["panels"][key]["results"][condition][str(budget)]
        add(result, {k: row[k] for k in COUNTS})
        for a, data in row["arms"].items():
            add(result["arms"][a], data)
    return result


def matched(doc, limit, metric="bytes", condition="open", keys=tuple(PANELS)):
    """Best observed common clock within an aggregate cost limit, with hindsight."""
    candidates = []
    for b in range(16):
        group = totals(doc, condition, b, keys)["arms"]
        for a in ("fixed", "spread"):
            if group[a][metric] <= limit:
                candidates.append((group[a]["missed"], group[a][metric], b, a))
    return min(candidates, default=None)


def check(doc):
    require(
        doc["credit"] == CREDIT
        and doc["plan"] == PLAN_SHA == q.digest(PLAN.read_bytes())
    )
    require(doc["panels"].keys() == PANELS.keys() and doc["model"]["samples"] == 3658)
    for b in range(16):
        plan = schedule.fixed(doc["model"], b)
        require(
            len(plan) == b
            and set(plan) <= set(schedule.OPTIONAL)
            and sorted(set(plan)) == list(plan)
        )
    for panel in doc["panels"].values():
        support, results = panel["support"], panel["results"]
        n = support["groups"]
        require(support["ticks"] == 30 and support["observations_per_watch"] == 25)
        require(0 < 10 * n <= support["selected_watches"] <= support["source_watches"])
        require(results.keys() == MASKS.keys())
        reference = results["open"]["0"]
        for name, table in results.items():
            require(table.keys() == set(map(str, range(16))))
            last = 0
            for b in range(16):
                row = table[str(b)]
                require(row.keys() == blank(b).keys() and row["groups"] == n)
                require(all(type(row[k]) is int and row[k] >= 0 for k in COUNTS))
                require(
                    all(row[k] == reference[k] for k in COUNTS if k != "oracle_found")
                )
                upper = row["oracle_found"]
                base = reference["arms"]["primary"]["found"]
                require(last <= upper <= row["episodes"] and base <= upper)
                last = upper
                require(row["arms"].keys() == set(arms(b)))
                for arm, data in row["arms"].items():
                    require(
                        data.keys() == set(METRICS)
                        and all(type(v) is int and v >= 0 for v in data.values())
                    )
                    found = data["found"]
                    require(data["early"] <= found <= upper and base <= found)
                    require(data["missed"] + found == row["episodes"])
                    require(found - data["early"] <= data["delay_sum"] <= 9 * found)
                    require(data["failures"] <= data["attempts"] <= b * n)
                    if arm in ("fixed", "spread"):
                        require(data["attempts"] == b * n)
                    if arm == "primary":
                        require(data["attempts"] == 0 and found == base)
                    if name == "closed":
                        require(data["failures"] == data["attempts"] and upper == base)
                    if name == "open":
                        require(data["failures"] == 0)
                        if b == 15:
                            require(
                                upper == row["episodes"]
                                and (arm == "primary" or found == upper)
                            )
                    require(data["vs_primary_wins"] <= n)
                    for ref in ("first", "fixed"):
                        require(data[f"vs_{ref}_wins"] + data[f"vs_{ref}_losses"] <= n)
                    events = (
                        row["signals"]
                        if arm in ("first", "learned", "retry", "bell")
                        else 0
                    )
                    require(
                        data["signal_bytes"]
                        == (
                            17 * events
                            if arm == "bell"
                            else row["drop_bytes"]
                            if events
                            else 0
                        )
                    )
                    require(
                        data["with64"]
                        == data["bytes"] + 64 * (5 * n + data["attempts"] + events)
                    )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(q.digest(raw) == PIN and raw == q.canonical(doc))
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    doc = read()
    if parser.parse_args().replay:
        require(measure() == doc)
    result = totals(doc)
    print(result["episodes"], {a: v["missed"] for a, v in result["arms"].items()})
