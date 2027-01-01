"""Exercise the real pure public history guard using frozen MX timestamps."""

import argparse
import json
from collections import Counter
from pathlib import Path

from tools import ledger_sale as sale

from . import ledger_history as h

OUT = h.OUT.with_name("ledger-history-probe.json")


def project(state, since):
    packet = {"instance": "synthetic", "regular_at": state.regular}
    pairs = [(at, low) for at, low, _ in state.closed if at >= since]
    book = {
        "v": 1,
        "instance": "synthetic",
        "since": since,
        "closed": [list(x) for x in h.compress(pairs)],
    }
    return sale.validate(book, packet)


def compare(counter, book, saved, cap, exact):
    guard = sale.prior(book, saved * 1000, cap)
    counter[guard or "allow"] += 1
    if (guard is None) != exact:
        counter["lost" if exact else "wrong"] += 1


def run(path):
    raw, stamps = h.mx.read_steam(path)
    last = max(stamps)
    totals = {
        str(42 - i): {
            str(c): Counter(
                dict.fromkeys(("allow", "missed", "edge", "gap", "lost", "wrong"), 0)
            )
            for c in h.CUTS
        }
        for i in h.LATE_MX
    }
    for seq in raw.values():
        t = seq[0][0]
        end = t + 42 * h.DAY
        if end > last:
            continue
        rows = [r for r in seq if r[0] <= end]
        if any(p == 0 for _, p, _ in rows):
            continue
        state = h.State()
        for r in rows:
            state.read(*r)
        if state.current is None:
            continue
        since = end - 30 * h.DAY
        # The guard is needed only where post-registration regular evidence exists.
        if state.regular <= t + 14 * h.DAY + 1:
            continue
        book = project(state, since)
        for i in h.LATE_MX:
            saved = t + i * h.DAY
            if state.regular <= saved + 1:
                continue
            base = next(b for d, _, b in reversed(rows) if d <= saved)
            for c in h.CUTS:
                cap = base * (100 - c) // 100
                if state.price > cap:
                    continue
                compare(
                    totals[str(42 - i)][str(c)],
                    book,
                    saved,
                    cap,
                    h.guard(state, saved, cap),
                )
    return totals


def verify(report):
    panels = json.loads(h.OUT.read_bytes())["mx"]["panels"]
    h.require(set(report) == {str(42 - i) for i in h.LATE_MX})
    for d, caps in report.items():
        h.require(set(caps) == set(map(str, h.CUTS)))
        for k, x in caps.items():
            known = panels[str(42 - int(d))][d]["caps"][k]
            h.require(all(type(v) is int and v >= 0 for v in x.values()))
            h.require(
                sum(x[j] for j in ("allow", "missed", "edge", "gap"))
                == known["proof_live"]
            )
            h.require(
                x["allow"] + x["lost"] - x["wrong"] == known["proof_first_in_cap"]
            )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", type=Path)
    cli.add_argument("--write", action="store_true")
    args = cli.parse_args()
    raw = run(args.replay) if args.replay else json.loads(OUT.read_bytes())
    verify(raw)
    if args.write and args.replay:
        OUT.write_text(json.dumps(raw, sort_keys=True, indent=2) + "\n")
    else:
        h.require(raw == json.loads(OUT.read_bytes()))
    for d, data in raw.items():
        print(d, data["20"])


if __name__ == "__main__":
    main()
