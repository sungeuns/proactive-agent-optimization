"""Recompute the HTTP replay outcomes using independently verified guest carts."""

import json
from collections import Counter

from . import lantern_latch_wire as wire
from .lantern_latch_trial import canonical, exact, frames, timed
from .lantern_latch_wire import ARMS, FOCUS, PANELS, ROOT, base, need, prior

FILE = ROOT / "results/measured/lantern-latch-reconnect.json"
PIN = "bcb98b0e923d1229c269fd79a08da495b3074257eec3d1805dd69aad85128f58"


def read():
    raw = FILE.read_bytes()
    need(base.digest(raw) == PIN)
    data = json.loads(raw)
    need(raw == canonical(data))
    return data


def timeline(reference, row):
    edits = row["edits"]
    zero = edits[1]["full"][2]
    timeline = []
    for s in edits[1:]:
        packet = s["full"][1][0]
        control = reference[packet["seq"] - 1]
        exact(control["snapshot"], packet["state"])
        c = control["truth"][prior.lab.SAMPLES.index(FOCUS)][1]
        exact(c["sample"], FOCUS)
        timeline.append(
            (s["edit"][1]["done"] - zero, c["cart"]["totals"]["total_price"])
        )
    need(timeline[0][1] == "99000" and 0 < timeline[1][0] < 200)
    return [(t, int(amount)) for t, amount in timeline[1:]]


def exposure(path, cap, duration):
    """Charge time while either amount differs or the original episode has ended."""
    ended = False
    wrong = expired_same = 0
    for i, (at, value) in enumerate(path):
        stop = path[i + 1][0] if i + 1 < len(path) else duration
        span = max(0, min(stop, duration) - at)
        ended = ended or value > cap
        if value != 99000:
            wrong += span
        elif ended:
            expired_same += span
    return wrong, expired_same


def verify(data):
    exact(data["sources"], wire.sources())
    original = prior.load()
    prior.verify(original)
    exact(len(data["templates"]), 4)
    for template in data["templates"]:
        exact(sorted(template.values()), sorted([*PANELS, "blank"]))
    summary = {mode: {k: Counter() for k in ARMS} for mode in wire.CONDITIONS}
    seen = Counter()
    elapsed = {mode: [] for mode in wire.CONDITIONS}
    latest = 0
    gap = 0
    for i, (obs, (row, cap, mode)) in enumerate(
        zip(data["rows"], wire.cases(original), strict=True)
    ):
        start = obs["start"]
        need(start >= latest)
        exact([obs["case"], obs["cap"], obs["mode"]], [row["case"], cap, mode])
        path = timeline(original["reference"], row)
        wrong_now = path[-1][1] != 99000
        ended = any(amount > cap for _, amount in path)
        stop = wrong_now or ended
        active, events = wire.program(row, mode)
        req = obs["requests"]
        exact(sorted(req), sorted(events))
        exact(sorted(obs["arms"]), sorted(ARMS))
        for key, (offset, deliver, delay, raw) in events.items():
            begin, receive, response, end, handle, size, digest = req[key]
            need(
                start + offset
                <= begin
                <= receive
                <= response
                <= end
                <= handle
                <= start + offset + delay + 80
            )
            need(delay - 1 <= response - receive <= delay + 50)
            exact(
                [size, digest], [len(raw), base.digest(raw)] if deliver else [0, None]
            )
            seen["ok" if deliver else "disconnected"] += 1
            if not key.startswith("/live/") and deliver:
                elapsed[mode].append(end - begin)
        for j, k in enumerate(ARMS):
            arm = obs["arms"][k]
            exact(arm["screen"], (j - i) % 4)
            sent = arm["sent"]
            need(start <= sent <= start + 40)
            samples = [
                [a, "exact" if tag == "99000" else tag, b]
                for a, tag, b in arm["samples"]
            ]
            pixel = frames([sent, samples], sent, sent + 1200)
            gap = max(gap, pixel["gap"])
            need(pixel["first"] < start + path[0][0] and gap <= 50)
            last = max(a for a, tag, b in samples if tag == "exact")
            end = pixel["cleared"]
            need(end is not None and last <= end < sent + 1200)
            trigger = None
            if mode == "online" and path[0][1] != 99000:
                trigger = f"/live/{active['seq'] + 1}/0"
            if (
                mode in ("short", "long")
                and k != "none"
                and (wrong_now if k == "current" else stop)
            ):
                trigger = "/" + k
            exact(arm.get("trigger"), trigger)
            if trigger is None:
                need("close" not in arm and last >= sent + 1000)
            else:
                need(timed(arm["close"], req[trigger][4], end + 5) is None)
                need(arm["close"][0] <= end < start + 950)
            # A connected receiver can have closed during a real earlier mismatch.
            # Check the desired state at recovery separately from continuous delivery.
            desired = path[0][1] != 99000 if mode == "online" else stop
            actual = any(
                a >= start + 950 and b <= start + 1000 and tag == "exact"
                for a, tag, b in samples
            )
            need(
                any(
                    a >= start + 950
                    and b <= start + 1000
                    and tag == ("exact" if actual else "blank")
                    for a, tag, b in samples
                )
            )
            exact(actual, trigger is None)
            price, old = exposure(path, cap, end - start)
            lower = sum(exposure(path, cap, last - start))
            summary[mode][k].update(
                cases=1,
                expected_close=int(desired),
                closed=int(not actual),
                errors=int(actual == desired),
                early=int(not actual and not desired),
                wrong_price_ms=price,
                ended_same_ms=old,
                total_ms=price + old,
                lower_ms=lower,
                body=req.get("/" + k, [0, None])[-2],
            )
            latest = max(latest, samples[-1][2])
    return {
        "gap": gap,
        "requests": dict(seen),
        "elapsed": {k: [min(v), max(v)] for k, v in elapsed.items() if v},
        "summary": {
            mode: {a: dict(v) for a, v in arms.items()}
            for mode, arms in summary.items()
        },
    }


if __name__ == "__main__":
    print(verify(read()))
