"""Score timely *candidates*, never retroactive notifications, on a fixed timeline."""

import argparse
import hashlib
import json
import tempfile
from collections import Counter
from pathlib import Path

from tools import lantern_bell as agent

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "results/measured/lantern-bell.json"
PLAN = ROOT / "research/lantern-bell-gap-plan.ko.md"
OUT = ROOT / "results/lantern-bell-gap.json"
PIN = "b625e765a3009b941bfa828394ea7617e6a5b6adec1770ee6319f590c4f56284"
SOURCE_PIN = "58a967bccd7dbe7b8343c7d091585dc6b9c3e142aa09d3d0a16a69ffa7929b74"
HISTORY = (0, 1, 2, 3, 5, 27)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(ok):
    if not ok:
        raise ValueError("Inconsistent Bell candidate replay")


def encode(o):
    return (json.dumps(o, sort_keys=True, separators=(",", ":")) + "\n").encode()


def source():
    require(digest(SOURCE) == SOURCE_PIN)
    doc = json.loads(SOURCE.read_bytes())
    require(doc["sources"]["tools/lantern_bell.py"] == digest(Path(agent.__file__)))
    case = doc["cases"][0]
    require(len(case["reads"]) == 28 and case["revoked"] < case["epoch"])
    raw = None
    result = []
    for i, r in enumerate(case["reads"], -1):
        feed = r["snapshot"][1]["list"]
        if feed["code"] == 304:
            require(not feed["raw"] and raw)
        else:
            require(feed["code"] == 200)
            raw = feed["raw"].encode()
        rows = agent.parse(raw, feed["tag"])
        require(set(rows) == {f"LOC{x:02d}" for x in range(1, 27)})
        candidates = [k for k, p in rows.items() if k != "LOC04" and sum(p) <= 100000]
        require(len(candidates) <= 1)
        sku = candidates[0] if candidates else None
        receipt = None
        if i < 0:
            require(not sku)
        else:
            lo = case["epoch"] + 6500 * i
            require(
                lo
                <= r["truth"][0]
                <= r["truth"][2]
                <= r["snapshot"][0]
                <= r["snapshot"][2]
                < lo + 6500
            )
            receipt = r["truth"][1]["after"]
            quote = agent.cart.receipt(receipt)
            require(rows[quote["sku"]] == [quote["unit"], quote["shipping"]])
            require(sku is None or (quote["sku"] == sku and quote["total"] == 100000))
        result.append((raw, sku, receipt))
    return result


def schedules(n):
    for k in range(1, n + 1):
        for start in range(n - k + 1):
            yield (
                ("outage", k, start),
                [i for i in range(n) if not start <= i < start + k],
            )
        for phase in range(k):
            yield ("period", k, phase), list(range(phase, n, k))


def sqlite_run(path, samples, online):
    raw = samples[0][0]
    shop = "demo"
    agent.initial(path, shop, {s: 100000 for s in agent.parse(raw, agent.etag(raw))})
    require(not agent.advance(path, shop, 1, 200, agent.etag(raw), raw))
    agent.withdraw(path, shop, "LOC04")
    picks = []
    hits = 0
    for i in online:
        body, sku, cart = samples[i + 1]
        same = body == raw
        hits += int(same)
        tasks = agent.advance(
            path,
            shop,
            i + 2,
            304 if same else 200,
            agent.etag(body),
            b"" if same else body,
        )
        if tasks:
            require(tasks == [sku])
            require(agent.confirm(path, shop, i + 2, sku, cart) == 100000)
            picks.append(i)
        raw = body
    return picks, hits


def replay():
    s = source()
    rows = []
    with tempfile.TemporaryDirectory() as d:
        for j, ((kind, k, offset), online) in enumerate(schedules(len(s) - 1)):
            picks, hits = sqlite_run(Path(d) / str(j), s, online)
            rows.append([kind, k, offset, picks, hits])
    return rows


def opportunity(timeline):
    return [t for t, x in enumerate(timeline) if x and (t == 0 or x != timeline[t - 1])]


def span(timeline, t):
    x = timeline[t]
    while t > 0 and timeline[t - 1] == x:
        t -= 1
    return t


def step(timeline, j, t):
    """An observation is current. History can only prove that a prior run ended."""
    x = timeline[t]
    same = x is not None and j >= 0 and timeline[j] == x
    new = x is not None and j < span(timeline, t)
    row = {
        "reads": 1,
        "reachable": int(new),
        "second": int(new and t > span(timeline, t)),
    }
    for h in HISTORY:
        count = min(t - j - 1, h) if same else 0
        proof = any(timeline[i] != x for i in range(t - count, t))
        row[f"hits{h}"] = int(x is not None and (not same or proof))
        row[f"history{h}"] = count
        require(row[f"hits{h}"] <= int(new))
    require(row["hits27"] == int(new))
    return row


def finish(total, n):
    for key in ("reads", "reachable", "second"):
        total.setdefault(key, 0)
    for h in HISTORY:
        total.setdefault(f"hits{h}", 0)
        total.setdefault(f"history{h}", 0)
    total["missed_all"] = n - total["reachable"]
    total["merged"] = total["reachable"] - total["hits0"]
    return {k: round(v, 8) for k, v in total.items()}


def score(timeline, online):
    c = Counter()
    picks = []
    previous = -1
    for t in online:
        require(previous < t < len(timeline))
        row = step(timeline, previous, t)
        if row["hits0"]:
            picks.append(t)
        c.update(row)
        previous = t
    return picks, finish(c, len(opportunity(timeline)))


def expected(timeline, p, duration):
    # Group all paths by the last observed round. -1 is the enrolment baseline.
    require(0 < p < 1)
    off_after_on = p if not duration else p / (1 - p) / duration
    off_after_off = p if not duration else 1 - 1 / duration
    require(0 <= off_after_on <= 1 and 0 <= off_after_off <= 1)
    weights = {-1: 1.0}
    c = Counter()
    for t in range(len(timeline)):
        nxt = Counter()
        for j, weight in weights.items():
            skip = p if t == 0 else off_after_on if j == t - 1 else off_after_off
            online = weight * (1 - skip)
            nxt[j] += weight * skip
            nxt[t] += online
            for k, v in step(timeline, j, t).items():
                c[k] += online * v
        require(abs(sum(nxt.values()) - 1) < 1e-10)
        weights = nxt
    require(abs(c["reads"] - len(timeline) * (1 - p)) < 1e-9)
    return finish(c, len(opportunity(timeline)))


def package(rows):
    samples = source()
    timeline = [x[1] for x in samples[1:]]
    count = len(opportunity(timeline))
    always, _ = score(timeline, range(len(timeline)))
    require(
        always
        == [
            t
            for t, r in enumerate(
                json.loads(SOURCE.read_bytes())["cases"][0]["reads"][1:]
            )
            if r["local"]
        ]
    )
    groups = {"outage": {}, "period": {}}
    for item, ((kind, k, offset), online) in zip(
        rows, schedules(len(timeline)), strict=True
    ):
        require(item[:3] == [kind, k, offset])
        picks, res = score(timeline, online)
        hits = sum(
            samples[t + 1][0] == samples[j + 1][0]
            for j, t in zip([-1] + online, online)
        )
        require(encode(item[3:]) == encode([picks, hits]))
        entry = groups[kind].setdefault(str(k), Counter())
        entry.update(res)
        entry.update(
            {"trials": 1, "revalidated": hits, "affected": int(res["merged"] > 0)}
        )
    probs = {
        f"{pct}-{d}": expected(timeline, pct / 100, d)
        for pct in (10, 25, 50, 75)
        for d in (0, 4, 8)
    }
    return {
        "source_sha256": SOURCE_PIN,
        "plan_sha256": digest(PLAN),
        "timeline": timeline,
        "events": count,
        "sqlite": rows,
        "summary": groups,
        "expected": probs,
    }


def verify():
    require(digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    require(encode(package(doc["sqlite"])) == OUT.read_bytes())
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    doc = verify()
    if args.replay:
        require(encode(package(replay())) == OUT.read_bytes())
    print("windows", doc["events"], "schedules", len(doc["sqlite"]))
    for mode, groups in doc["summary"].items():
        for k in ("1", "2", "3", "5", "9", "27"):
            q = groups[k]
            print(
                mode,
                k,
                "latest",
                q["hits0"],
                "with_prior",
                q["hits1"],
                "possible",
                q["trials"] * doc["events"],
            )
