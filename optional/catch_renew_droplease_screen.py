"""Read-only display timing sensitivity. No real clock changes or browser calls."""

import json
from hashlib import sha256
from pathlib import Path
from statistics import median

DATA = (
    Path(__file__).resolve().parents[1] / "results/measured/catch-renew-droplease.json"
)
PIN = "61283847949fa1f918fffb6a7a27043bf3b8663838983b203d18ef3a5f01c6eb"
MODES = ("quiet", "html", "t250", "t600", "t1000", "swap", "lease", "guard", "markup")
LAGS = (-100, 0, 25, 50, 100, 200, 250, 350)


def frozen():
    raw = DATA.read_bytes()
    if sha256(raw).hexdigest() != PIN:
        raise ValueError("Unexpected DropLease recording")
    return json.loads(raw)


def sample_amount(c, s, mode):
    """Observed display contract, including the connected and off phases."""
    phase = s["phase"]
    if phase in ("start", "off"):
        return None
    q = c["fresh" if phase == "fresh" else "quote"]
    at, amount = s["at"], q["amount"]
    if not q["end"] <= at < c["closed"] or amount is None or amount > 110000:
        return None
    if phase in ("first", "fresh"):
        return amount
    if phase not in ("down", "back"):
        raise ValueError("unexpected display phase")
    life = {
        "quiet": 0,
        "html": 1800,
        "t250": 250,
        "t600": 600,
        "t1000": 1000,
        "swap": c["swap"],
        "lease": c["span"],
        "guard": c["span"] - 50,
        "markup": c["updates"][0]["parsed"] - q["end"],
    }[mode]
    return amount if at - q["end"] < life else None


def check_frames(c):
    ticks = c["samples"]
    if not ticks or ticks[-1]["at"] > c["stop"]:
        raise ValueError("bad display stop")
    phase = "start"
    last = 0
    windows = []
    for update in c["updates"]:
        windows.append((last, update["at"], phase))
        phase = update["kind"]
        last = update["at"]
    windows.append((last, c["stop"], phase))
    previous = 0
    for s in ticks:
        t = s["at"]
        # A tick can precede or follow a phase transition in the same millisecond.
        if t <= previous or not any(
            a <= t <= b and s["phase"] == name for a, b, name in windows
        ):
            raise ValueError("bad display phase sequence")
        if s["values"] != [sample_amount(c, s, m) for m in MODES]:
            raise ValueError("display mismatch")
        previous = t


def extent(values):
    return [min(values), median(values), max(values)]


def simulate(cases, lag, guard):
    """Only move the expiry comparison after acceptance. No new quote or restart."""
    beyond = wrong = hits = mistakes = post_ticks = 0
    for c in cases:
        cutoff = c["until"] + lag - guard
        change = c["change"]
        over = stale = 0
        for frame, following in zip(
            c["samples"], c["samples"][1:] + [{"at": c["stop"]}], strict=True
        ):
            at = frame["at"]
            if frame["phase"] not in ("down", "back") or at >= cutoff:
                continue
            end = min(following["at"], at + 50, c["resume"])
            if at >= end:
                continue
            post_ticks += int(at >= c["until"])
            over += max(0, end - max(at, c["until"]))
            if c["fresh"]["amount"] != c["quote"]["amount"]:
                stale += max(0, end - max(at, change["end"]))
        beyond += over
        wrong += stale
        hits += int(over > 0)
        mistakes += int(stale > 0)
    return {
        "past_ms": beyond,
        "past_cases": hits,
        "post_ticks": post_ticks,
        "wrong_ms": wrong,
        "wrong_cases": mistakes,
    }


def reconnect(cases):
    live = hidden = retired = first_tail = 0
    for c in cases:
        # The old (event-end-only) display can persist after the listener reopens.
        # Count just actual samples until first fresh proof, not user impressions.
        before = [
            s for s in c["samples"] if s["at"] >= c["resume"] and s["phase"] != "fresh"
        ]
        if c["fresh"]["amount"] != c["quote"]["amount"]:
            retired += sum(s["values"][1] is not None for s in before)
        if c["span"] == 0:
            for s, n in zip(c["samples"], c["samples"][1:]):
                if s["phase"] == "first":
                    first_tail += max(
                        0, min(n["at"], s["at"] + 50) - max(c["cut"], s["at"])
                    )
        if c["fresh"]["amount"] in (105000, 110000):
            live += 1
        else:
            hidden += 1
    return {
        "fresh_live": live,
        "fresh_hidden": hidden,
        "old_event_ticks_after_resume": retired,
        "zero_term_first_tail_ms": first_tail,
    }


def report(doc):
    cases = [c for r in doc["runs"] for c in r["cases"]]
    rows = [c for c in cases if c["span"] and not c["breach"]]
    for c in cases:
        check_frames(c)
    first = [
        next(s["at"] for s in c["samples"] if s["phase"] == "fresh") for c in cases
    ]
    fresh = list(zip(first, cases, strict=True))
    budgets = [c["worker"][1]["watch"]["seen"] - c["quote"]["end"] for c in rows]
    return {
        "cases": len(cases),
        "ticks": sum(len(c["samples"]) for c in cases),
        "reconnect": reconnect(cases),
        "cut_to_update": extent([c["updates"][1]["at"] - c["cut"] for c in cases]),
        "fresh_after_resume": extent([t - c["resume"] for t, c in fresh]),
        "fresh_after_cart": extent([t - c["fresh"]["end"] for t, c in fresh]),
        "fresh_after_update": extent([t - c["updates"][-1]["at"] for t, c in fresh]),
        "offline_gap": extent(
            [c["restored"] - c["killed"] for c in cases if c["restart"]]
        ),
        "positive_unbroken": len(rows),
        "change_ends_after_until": extent(
            [c["change"]["end"] - c["until"] for c in rows]
        ),
        "first_seen_after_quote": extent(budgets),
        "future_quote_if_slow": {
            str(d): sum(a < d for a in budgets) for d in (5, 10, 15, 25, 50)
        },
        "zero_guard": simulate(rows, 0, 0),
        "shift_expiry_only_50ms_guard": {str(d): simulate(rows, d, 50) for d in LAGS},
    }


if __name__ == "__main__":
    print(json.dumps(report(frozen()), indent=2))
