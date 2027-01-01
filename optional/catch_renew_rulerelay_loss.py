"""Move two interruptions through the recorded sequence without inventing cart values."""

import json
import statistics

from . import catch_renew_rulerelay as trial

ROOT = trial.ROOT
OUT = ROOT / "results/catch-renew-rulerelay-loss.json"
RETRIES = (0, 1000, 2000, 3000, 5000, 10000)
BUDGETS = (18, 24, 30, 36, 48)


def extract(data):
    result = []
    for row in data["records"]:
        t = row["t"]
        q = trial.codec.extract(row["quote"].encode(), "html" if t % 2 else "json")
        value = q["quote"]["basket_minor"]
        price, entry, _end = trial.fb.actual(t)
        trial.need(value == price)
        result.append((t, row["now"], row["packet"], value, entry))
    return result


def replay(trace, retry, shift=0):
    """Use only the observed clock and arrived announcements for the next decision."""
    plan = trial.relay.Watch(trial.CHANNEL, retry=retry)
    low = None
    reads = []
    hits = []
    for t, now, p, amount, entry in trace:
        blocked = t >= 0 and (
            t in trial.fb.HIDDEN
            or any(a <= (t - shift) % 150 < b for a, b in trial.OUTAGES)
        )
        state = plan.step(now, None if blocked else p)
        if state["why"]:
            if t >= 0:
                reads.append(t)
            if amount <= 280000 and low is False:
                trial.need(entry is not None and entry not in [h for _, h in hits])
                hits.append((len(reads), entry))
            low = amount <= 280000
    return reads, hits


def run(data):
    trace = extract(data)
    result = {}
    for retry in RETRIES:
        rows = [replay(trace, retry, j) for j in range(150)]
        if retry in (0, 2000):
            arm = "relay" if retry else "hold"
            trial.need(
                [r["t"] for r in data["records"][1:] if arm in r["chosen"]]
                == rows[0][0][:30]
            )
        result[retry] = {}
        for budget in BUDGETS:
            hits = [sum(n <= budget for n, _ in row) for _, row in rows]
            reads = [min(budget, len(a)) for a, _ in rows]
            result[retry][budget] = {
                "avg": round(statistics.mean(hits), 4),
                "worst": min(hits),
                "best": max(hits),
                "all": hits.count(13),
                "reads": round(statistics.mean(reads), 4),
                "over": sum(len(a) > budget for a, _ in rows),
                "first": hits[0],
                "scores": hits,
            }
    for budget in BUDGETS:
        base = result[0][budget]["scores"]
        for row in result.values():
            vals = list(zip(row[budget]["scores"], base, strict=True))
            row[budget]["win_draw_loss"] = [
                sum(a > b for a, b in vals),
                sum(a == b for a, b in vals),
                sum(a < b for a, b in vals),
            ]
    return result


def compact(out):
    return {
        k: {s: v for s, v in row[30].items() if s != "scores"} for k, row in out.items()
    }


if __name__ == "__main__":
    summary = run(trial.frozen())
    trial.need(json.loads(json.dumps(summary)) == json.loads(OUT.read_bytes()))
    print(json.dumps(compact(summary)))
