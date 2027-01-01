"""Post hoc replay. Compare original change packets with separately read Store API rows."""

from collections import Counter

from tools.lantern_catchup_local import confirm

from . import lantern_catchup_trial as trial
from .lantern_catchup_cost import cost
from .lantern_catchup_run import FAULTS, WATCH, issue, mirror, normalize


def inputs(doc):
    case = doc["cases"][0]
    history = [case["initial"][1]["editions"][0]["rows"]]
    older = {}
    for t, s in enumerate(case["stages"]):
        src = s["catalog"][1]
        previous = history[-1]
        notices, seq = issue(history, s, older)
        if FAULTS[t] != "stale":
            older = notices
        raw = notices[3]
        pages = [normalize(src[name]["rows"]) for name in ("one", "two")]
        now = sorted(pages[0] + pages[1])
        # Model the edition the seller used to compute its packet metadata.
        published = [r for r in history[-1] if FAULTS[t] != "shared" or r[0] != t + 10]
        if FAULTS[t] != "stale":
            packet = mirror.decode(raw)
            trial.exact(
                [len(published), mirror.digest(published)],
                [packet["total"], packet["hash"]],
            )
        trial.exact(now, history[-1])
        yield (s, seq, raw, previous, now, published, [mirror.encode(p) for p in pages])


def replay(doc, *, every=0, phase=0, audit=False, correlated=False):
    messages = []
    result = Counter({"candidates": 0, "full": 0, "blocked": 0, "wrong": 0})
    state = None
    for i, (s, seq, raw, initial, now, submitted, pages) in enumerate(inputs(doc)):
        if i == 0:
            state = initial
        old = state
        start = s["prior"][0]
        messages.append(raw)
        stamp = s["receipts"]["resume"][0]
        try:
            packet = mirror.parse(raw, shop="demo", now=stamp, age=6000)
            _, state = mirror.restore(old, start, packet)
        except ValueError:
            state = None
        # Charge even the rejected packet. A real seller could stop it before serving.
        if audit and not confirm(submitted, submitted if correlated else now):
            result["blocked"] += 1
            state = None
        if state is None or (every and i % every == phase):
            messages.extend(pages)
            state = now
            result["full"] += 1
        found = mirror.pick(mirror.difference(old, state), WATCH)
        expected = mirror.pick(mirror.difference(initial, now), WATCH)
        if i >= 4 and expected and found == expected:
            result["candidates"] += 1
        if found and found != expected:
            result["wrong"] += 1
    return dict(result) | cost(messages)


def sweep(doc):
    # One omission at a time, applied to a complete publication with full coverage.
    outcomes = Counter()
    for i, (_, _, _, old, now, _, _) in enumerate(inputs(doc)):
        if i < 4:
            continue
        bad = [r for r in now if r[0] != i + 10]
        trial.need(len(now) == len(bad) + 1)
        trial.need(mirror.pick(mirror.difference(old, now), WATCH))
        trial.need(not mirror.pick(mirror.difference(old, bad), WATCH))
        outcomes["tested"] += 1
        outcomes["separate"] += int(not confirm(bad, now))
        outcomes["correlated"] += int(not confirm(bad, bad))
        changed = [r if r[0] != i + 10 else [r[0], r[1], r[2] + 1] for r in now]
        outcomes["price_only"] += int(not confirm(changed, now))
        for period in (2, 4, 8):
            for phase in range(period):
                outcomes[f"cycle_{period}_{phase}"] += int(i % period == phase)
    return dict(outcomes)


if __name__ == "__main__":
    doc = trial.load()
    trial.verify(doc)
    for every in (0, 1, 2, 4, 8):
        for phase in range(max(1, every)):
            print(every, phase, replay(doc, every=every, phase=phase))
    for correlated in (False, True):
        print(
            "shared" if correlated else "separate",
            replay(doc, audit=True, correlated=correlated),
        )
    print(sweep(doc))
