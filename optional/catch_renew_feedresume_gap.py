"""Offline replay of interrupted, unprocessed crossings on fixed local guest carts."""

import json
import sys
from collections import Counter

from . import catch_renew_nowfeed_drop as source

OUT = source.DATA.parents[1] / "catch-renew-feedresume-gap.json"
PRIMARY = 280000


def frames(rows):
    """Check independent public revisions, peak construction, and paired guest carts."""
    history = []
    out = []
    for step, row in enumerate(rows):
        price = json.loads(row["source"])["quote"]["basket_minor"]
        current = row["published"]
        old = history[-1] if history else None
        if price != old:
            top = price
            peaks = []
            for rev, past in reversed(list(enumerate(history, 1))):
                if past > top:
                    peaks.append([rev, past])
                    top = past
            history.append(price)
            if not current or (current["rev"], current["amount"], current["peaks"]) != (
                len(history),
                price,
                peaks,
            ):
                raise ValueError("publication")
            last = current
        elif current is not None:
            raise ValueError("unchanged")
        note = None
        if old is not None and price < old:
            note = {k: last[k] for k in ("at", "channel", "rev", "amount")}
            note["previous"] = old
        if row["note"] != note:
            raise ValueError("hint")
        check = (
            json.loads(row["verify"])["quote"]["basket_minor"]
            if row["verify"]
            else None
        )
        if check != (price if step < len(rows) - 1 else None):
            raise ValueError("cart")
        out.append((last, check, note))
    return out, history


def decide(note, latest, cart, cap, depth):
    """Trusted same-scope publications. No proof means no recovery claim."""
    start = note["rev"]
    if (
        latest["channel"] != note["channel"]
        or latest["rev"] < start
        or cart != latest["amount"]
        or cart is None
        or cart > cap
        or not note["amount"] <= cap < note["previous"]
    ):
        return "hold"
    if latest["rev"] == start:
        return "same" if note["amount"] == cart else "hold"
    if latest["rev"] == start + 1:
        return "same"
    for rev, amount in latest["peaks"][:depth]:
        if amount > cap:
            if rev > start:
                return "later"
            if rev == start - 1 and amount == note["previous"]:
                return "same"
            break
    return "hold"


def replay(seq, history, cap):
    counts = Counter()
    methods = {}
    classified = {}
    for a, (_, _, note) in enumerate(seq):
        if not note or not note["amount"] <= cap < note["previous"]:
            continue
        counts["starts"] += 1
        start = note["rev"]
        for j in range(a, len(seq)):
            now, cart, _ = seq[j]
            rest = now["amount"]
            end = now["rev"]
            cheap = cart is not None and cart <= cap
            state = (
                "closed"
                if rest > cap
                else (
                    "same"
                    if all(r["amount"] <= cap for r, _, _ in seq[a : j + 1])
                    else "later"
                )
            )
            counts[state] += 1
            counts["pairs"] += 1
            if rest == note["amount"]:
                counts[state + "_equal"] += 1

            def record(name, claimed, shown=cart, state=state, rest=rest):
                m = methods.setdefault(
                    name, Counter(correct=0, wrong_amount=0, later=0, closed=0, hold=0)
                )
                label = "hold"
                if claimed:
                    if state == "same":
                        label = "correct" if shown == rest else "wrong_amount"
                    else:
                        label = state
                m[label] += 1

            record("original", True, note["amount"])
            record("fresh_equal", cheap and cart == note["amount"])
            record("fresh_under", cheap)
            record("exact_revision", cheap and start == end)
            record("adjacent", cheap and end - start <= 1)
            # Ideal retained contiguous revision archive. Stop on the first disproof.
            clear = cheap
            if cheap:
                for k in range(end - 1, start, -1):
                    counts["archive_reads"] += 1
                    if history[k - 1] > cap:
                        clear = False
                        break
            record("archive", clear)
            for d in (1, 2, 3, 4):
                record(
                    f"assume_{d}",
                    cheap
                    and not any(
                        v > start and amount > cap for v, amount in now["peaks"][:d]
                    ),
                )
                verdict = decide(note, now, cart, cap, d)
                record(f"proof_{d}", verdict == "same")
                # A suffix maximum at start+1 or earlier bounds every
                # intervening price, even when the preceding high was pruned.
                kept = now["peaks"][:d]
                covered = bool(
                    cheap and kept and kept[-1][0] <= start + 1 and kept[-1][1] <= cap
                )
                if covered and state != "same":
                    raise ValueError("coverage")
                record(f"covered_{d}", verdict == "same" or covered)
                if verdict != "hold" and verdict != state:
                    raise ValueError("bad certificate")
                classified.setdefault(str(d), Counter())[verdict] += 1
    for m in methods.values():
        m["miss"] = counts["same"] - m["correct"]
    return {"counts": counts, "methods": methods, "proof": classified}


def compute():
    seq, history = frames(source.frozen()["trial"])
    if (
        len(seq) != 131
        or len(history) != 104
        or max(len(e[0]["peaks"]) for e in seq) != 4
    ):
        raise ValueError("study structure")
    # Each price is the left edge of a distinct nonempty budget interval.
    caps = (set(history) - {max(history)}) | {260000, 270000, PRIMARY, 285000}
    scores = {str(c): replay(seq, history, c) for c in sorted(caps)}
    return {
        "source": source.PIN,
        "rows": len(seq),
        "revisions": len(history),
        "caps": scores,
    }


def frozen():
    data = compute()
    if json.loads(OUT.read_bytes()) != data:
        raise ValueError("replay mismatch")
    return data


if __name__ == "__main__":
    if sys.argv[1:] == ["--capture"]:
        with OUT.open("x", encoding="utf-8") as f:
            json.dump(compute(), f, sort_keys=True, indent=2)
            f.write("\n")
    elif len(sys.argv) == 1:
        print(json.dumps(frozen()["caps"][str(PRIMARY)], sort_keys=True))
    else:
        raise SystemExit("optional --capture")
