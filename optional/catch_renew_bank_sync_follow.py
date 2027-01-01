"""Retry only unresolved notices on two historically observed weekdays."""

import argparse
import json
from collections import Counter
from pathlib import Path

from . import catch_renew_bank_sync as first

bank, need = first.bank, first.need
PLAN = bank.ROOT / "research/catch-renew-bank-sync-follow-plan.ko.md"
PLAN_HASH = "99842b75ef2338883a0759399fe01d68b3dd2b4412955181f58ddcff2d0ca14b"
RESULT = bank.ROOT / "results/measured/catch-renew-bank-sync-follow.json"
PIN = "315f72a9f7084500b47b04d6bfd546c777c593b8676272d59cc829b0b5b6424d"
RULES = {f"{k}_{n}": (k, n) for k in ("enrolled", "origin", "either") for n in (7, 21)}


def paid(prices, events, mode, keep):
    # No new grants in a partial week. A new trigger cancels older reminders.
    need(mode in ("origin", "either", "enrolled") and keep in (7, 21))
    n = len(prices)
    visits = []
    balance = 0
    granted = -1
    for j, (arrival, origin) in enumerate(events):
        stop = min(
            events[j + 1][0] if j + 1 < len(events) else n, n, arrival + keep + 1
        )
        for t in range(arrival, stop):
            if t != arrival and not (
                mode != "origin"
                and t % 7 == 6
                or mode != "enrolled"
                and (t - origin) % 7 == 0
            ):
                continue
            # Accumulate unused grants only through today.
            latest = min(t // 7, n // 7 - 1)
            balance = min(2, balance + latest - granted)
            granted = latest
            if balance:
                balance -= 1
                visits.append((t, origin))
                if prices[t] > 0:
                    break
    return visits


def replay(panel, dates):
    stats = {
        s: {k: Counter(hit=0, checks=0, same=0, plus=0, minus=0) for k in RULES}
        for s in bank.SCENES
    }
    load = {s: {k: [0] * len(dates) for k in RULES} for s in bank.SCENES}
    for key, prices in panel.items():
        start = next((i for i, p in enumerate(prices) if p > 0), None)
        if start is None:
            continue
        cap = prices[start] * 95 // 100
        mark = next(
            (i for i in range(start + 7, len(prices), 7) if 0 < prices[i] <= cap), None
        )
        if mark is None or mark + 8 > len(prices):
            continue
        offset = mark + 1
        raw = prices[offset:]
        truth, drops, total = bank.trace(raw, prices[mark], cap)
        if not total:
            continue
        phase = 131 * key[0] + key[1] + offset
        feeds = {
            b: first.publish(
                raw,
                drops,
                cap,
                key,
                dates,
                offset,
                lambda t, active=b, x=phase: not active or (x + t) % 15 >= 3,
            )[0]["range"]
            for b in (True, False)
        }
        for s, (lag, burst) in bank.SCENES.items():
            events = [(day + lag, origin) for day, origin in feeds[burst]]
            prior = first.paid(raw, events, "weekday")
            base = bank.evaluate(raw, truth, [(d, o) for d, o, _ in prior])[0]
            for k, args in RULES.items():
                choices = paid(raw, events, *args)
                hit, _, _, same, _, peak, _ = bank.evaluate(raw, truth, choices)
                need(len(choices) <= len(raw) // 7 and peak <= 2)
                stats[s][k].update(
                    hit=hit.bit_count(),
                    checks=len(choices),
                    same=same.bit_count(),
                    plus=(hit & ~base).bit_count(),
                    minus=(base & ~hit).bit_count(),
                )
                for t, _ in choices:
                    load[s][k][offset + t] += 1
    for s, rows in stats.items():
        for k, row in rows.items():
            row["max_daily"] = max(load[s][k])
    return stats


def collect(cache):
    out = {"plan": bank.digest(PLAN)}
    for year in (2024, 2025):
        panel, dates, meta, _ = bank.read(cache, year, 3)
        out[str(year)] = {"meta": meta, "runs": replay(panel, dates)}
        del panel
    return json.loads(json.dumps(out))


def verify(data):
    need(data["plan"] == PLAN_HASH == bank.digest(PLAN))
    need(bank.digest(first.RESULT) == first.PIN)
    prior = json.loads(first.RESULT.read_bytes())
    first.verify(prior)
    for y in ("2024", "2025"):
        need(data[y]["meta"] == prior[y]["meta"])
        need(set(data[y]["runs"]) == set(bank.SCENES))
        for s, rows in data[y]["runs"].items():
            ref = prior[y]["runs"][s]["weekday"]["hit"]
            need(set(rows) == set(RULES))
            for r in rows.values():
                need(set(r) == {"hit", "checks", "same", "plus", "minus", "max_daily"})
                need(all(type(v) is int and v >= 0 for v in r.values()))
                need(r["hit"] == ref + r["plus"] - r["minus"])
                need(
                    r["same"] <= r["hit"] <= r["checks"] <= prior[y]["counts"]["grants"]
                )
                need(
                    r["max_daily"] <= r["checks"]
                    and r["hit"] <= prior[y]["counts"]["episodes"]
                )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, default=bank.CACHE)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.write:
        doc = collect(args.cache)
        verify(doc)
        RESULT.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
        print(bank.digest(RESULT))
        return
    need(bank.digest(RESULT) == PIN)
    doc = json.loads(RESULT.read_bytes())
    verify(doc)
    if args.replay:
        need(collect(args.cache) == doc)
    print("Unresolved notice reminder schedules verified")


if __name__ == "__main__":
    main()
