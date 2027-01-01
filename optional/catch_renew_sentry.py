"""Reconcile visible intervals with cart truth, publication times and close authority."""

import json
import re
from itertools import pairwise

from . import catch_renew_fanout as fan

lab, ROOT, need, sha = fan.earlier, fan.ROOT, fan.need, fan.sha
OUT = lab.OUT.with_name("catch-renew-sentry.json")
PIN = "da0a834d929c70c956ae2ba14264c9f91669ebc3d4590d7e65961b45cc9b8975"
MODES = ("once", "cart", "site", "zone", "read", "mixed")
SCENES = (
    "steady",
    "fee",
    "edge",
    "unit",
    "lost",
    "silent",
    "held",
    "restored",
    "visible",
    "dropped",
    "slow",
    "final",
)
ZONES = fan.ZONES
A, D, H, B, C = lab.plan.A, lab.plan.D, lab.plan.H, lab.plan.B, lab.plan.C
HELD = [96000, 4000, 4000, 1]
STEPS = ([], [B], [C], [H], [B], [B], [HELD], [B, D], [B], [B], [B], [B])


def sources():
    names = (
        "optional/catch_renew_sentry_live.py",
        "optional/catch_renew_sentry_run.sh",
        "tools/offerwatch_renew_sentry.py",
        "research/catch-renew-sentry-plan.ko.md",
    )
    return {**fan.sources(), **{n: sha((ROOT / n).read_bytes()) for n in names}}


def capture(folders):
    trials = []
    for i, folder in enumerate(folders):
        d = json.loads((folder / "trial.json").read_bytes())
        for j, c in enumerate(d["cases"]):
            need(c == json.loads((folder / (SCENES[i * 4 + j] + ".json")).read_bytes()))
        trials.append(d)
    return {"inputs": sources(), "main": trials}


def evidence(c, i, head, prev):
    scene = SCENES[i]
    rev = head + 3
    need(c["scene"] == scene and c["head"] == head)
    states = [A, H, D, *STEPS[i]]
    need(len(c["edits"]) == len(states))
    start, ready, opened, end = [c[k] for k in ("start", "ready", "open", "end")]
    need(start < ready < opened < end < start + 8000)
    need(
        set(c["latest"]) == set(ZONES) and len(c["templates"]) == len(c["lanes"]) == 12
    )
    expect = head + len(states) - int(scene == "silent")
    raw = {}
    for z, zone in enumerate(ZONES):
        latest = c["latest"][zone]
        need(latest.startswith(prev.get(zone, "")))
        key, rows = lab.agent.w.parse(latest)
        need(key == ["PocketLab", "CL-101", zone] and len(rows) == expect)
        for n, (edit, state) in enumerate(
            zip(c["edits"], states, strict=True), head + 1
        ):
            onset, changed, counts, finish = edit
            need(onset <= changed <= finish and counts == [1, 1, state[3]])
            if n <= rev:
                need(finish <= start)
            else:
                need(ready <= onset and finish < end)
                if i >= 8:
                    need(onset >= opened + (900 if scene == "final" else 100))
                else:
                    need(finish <= opened)
            if n > expect:
                continue
            row = rows[n - 1]
            t = row[1]
            need(
                changed <= t <= finish
                and row == [n, t, state[0], state[1 + z], not state[3], t + 30000]
            )
            published = [n, t, state[0], state[1:3], not state[3], t + 30000]
            need(raw.setdefault(n, published) == published)
        prev[zone] = latest
    need(c["first"] == raw[rev])
    dropped = scene in ("lost", "dropped")
    need(len(c["notices"]) == expect - rev)
    signals = []
    for n, event in enumerate(c["notices"], rev + 1):
        need(event["row"] == raw[n] and raw[n][1] <= event["observed"] <= end)
        if i < 8:
            need(c["edits"][n - head - 1][3] <= event["observed"])
        need(("delivered" in event) != dropped)
        if not dropped:
            need(
                event["observed"] + (400 if scene == "slow" else 0)
                <= event["delivered"]
                <= end
            )
            signals.append(event["delivered"])
    if scene == "restored":
        need(signals[0] >= c["notices"][1]["observed"])
    scheduled = []
    matched = []
    need(all(a[1] <= b[0] for a, b in pairwise(c["reads"])))
    for t, u, reason, row in c["reads"]:
        need(ready <= t <= u <= end and reason in ("signal", "scheduled"))
        expected = max(
            [rev] + [v["row"][0] for v in c["notices"] if v["observed"] <= t]
        )
        need(row == raw[expected])
        (scheduled if reason == "scheduled" else matched).append(t)
    need(len(matched) == len(signals) and len(scheduled) == len(c["spots"]) == 2)
    need(all(a <= b for a, b in zip(signals, matched, strict=True)))
    need(ready <= scheduled[0] < opened and opened + 600 <= scheduled[1] < end)
    for j, spot in enumerate(c["spots"]):
        need(spot["begin"] <= scheduled[j] and set(spot["checks"]) == set(ZONES))
        for z, zone in enumerate(ZONES):
            at, g = spot["checks"][zone]
            need(scheduled[j] <= g["begin"] <= g["finish"] <= at <= end)
            state = states[2]
            for edit, changed_state in zip(c["edits"][3:], states[3:], strict=True):
                if edit[1] <= g["begin"]:
                    state = changed_state
                else:
                    need(g["finish"] <= edit[1])
            lab.cart(g, state, z)
            if not j:
                need(at <= opened)
                if scene == "edge":
                    need(at <= c["edits"][-1][0])
    truth = {}
    for z, zone in enumerate(ZONES):
        first = c["initial"][zone]
        final = c["truth"][zone]
        need(
            start <= first["begin"] <= first["finish"] <= ready
            and end <= final["begin"]
        )
        need(lab.cart(first, D, z) == 100000)
        truth[zone] = lab.cart(final, states[-1], z)
    return truth, expect


def why(c, x):
    candidates = []
    z = ZONES.index(x["zone"])
    mode = x["mode"]

    def different(r):
        return not r[4] or (r[2], r[3][z]) != (96000, 4000)

    if mode in ("site", "zone"):
        for event in c["notices"]:
            if "delivered" in event and (mode == "site" or different(event["row"])):
                candidates.append(
                    (event["delivered"], "revision" if mode == "site" else "terms")
                )
    if mode in ("read", "mixed"):
        for _, stamp, _, row in c["reads"]:
            if different(row):
                candidates.append((stamp, "terms"))
    if mode in ("cart", "mixed"):
        for spot in c["spots"]:
            t, g = spot["checks"][x["zone"]]
            if g["cart"] != [201, 96000, 4000, 100000]:
                candidates.append((t, "cart"))
    return min(candidates, default=(None, None))


def score(c, x, truth):
    start, opened, end = c["start"], c["open"], c["end"]
    rev = c["head"] + 3
    scene = c["scene"]
    need(
        x["card"]
        == {
            "status": "ready",
            "revision": rev,
            "sku": "CL-101",
            "total": 100000,
            "currency": "KRW",
            "until": c["first"][-1],
        }
    )
    need(
        c["initial"][x["zone"]]["finish"]
        <= x["send"]
        <= c["ready"]
        <= opened
        <= x["opened"]
        < x["end"]
        <= end
    )
    need(x["queued"] == [1, 0, 1] and x["empty"] == [0, 0, 0] and x["after"] == "empty")
    trigger, reason = why(c, x)
    need(
        x.get("stopped") == reason
        and c["ready"] <= x["close"] <= x["closed"] <= x["end"]
    )
    need(x["paused"] == [1, 0, int(x["close"] >= opened)])
    valid, count, unknown, bad, segments = lab.frames(
        {**x, "received": c["ready"]}, start, end
    )
    need(not bad and not unknown and count == c["scans"])
    fs = x["frames"]
    stamps = [t for label, times in fs for t in times if label == "expected"]
    need(all(x["opened"] <= t <= x["close"] for t in stamps))
    need(fs[-1][1][-1] <= x["end"])
    ack = x["ack"] == "confirmed"
    if reason:
        need(trigger <= x["close"] and x["ack"] == "stale" and "evidence" not in x)
    else:
        need(
            ack
            and len(x["evidence"]) == 5
            and x["evidence"][4] == rev
            and x["evidence"][:4] in valid
        )
        need(x["evidence"][1] <= x["close"] and x["closed"] <= fs[-1][1][-1])
    ok = truth == 100000
    during = not ok and scene in SCENES[8:]
    change = c["edits"][-1][1] if not ok else None
    stale = [t for t in stamps if not ok and t >= change]
    empty = next(
        (
            t
            for label, times in fs
            if label == "blank"
            for t in times
            if stale and t > stale[-1]
        ),
        None,
    )
    need(not stale or empty is not None)
    before = [t for t in stamps if during and t < change]
    full_before = (
        segments == 1
        and len(before) > 1
        and before[-1] - before[0] >= 1000
        and max(b - a for a, b in pairwise(before)) <= 150
    )
    return {
        "scene": scene,
        "mode": x["mode"],
        "zone": x["zone"],
        "expected": int(ok),
        "hit": int(ok and ack and segments == len(valid) == 1),
        "count": count,
        "ack": int(ack),
        "queued_bad": int(not ok and not during),
        "blocked": int(not ok and not during and not stamps),
        "during": int(during),
        "pre_full": int(full_before),
        "wrong": int(bool(stale)),
        "wrong_ack": int(bool(stale) and ack),
        "first": stamps[0] - opened if stamps else None,
        "close": x["close"] - opened,
        "last": stale[-1] - change if stale else None,
        "blank": empty - change if stale else None,
        "first_change": change - opened if change else None,
        "stop": reason,
    }


def audit(record):
    need(record["inputs"] == sources() and len(record["main"]) == 3)
    app = sha(lab.plan.package())
    rows = []
    by_card = {}
    by_hash = {}
    for part, d in enumerate(record["main"]):
        need(
            d["part"] == part
            and d["app"] == app
            and d["versions"]["woocommerce"] == "11.4.1"
        )
        need(
            len(d["cases"]) == 4 and d["initial"] == [1, 1, 0] and d["end"] == [0, 0, 0]
        )
        head = 0
        prev = {}
        for j, c in enumerate(d["cases"]):
            i = 4 * part + j
            truth, head = evidence(c, i, head, prev)
            for k, x in enumerate(c["lanes"]):
                need(x["zone"] == ZONES[k % 2] and x["mode"] == MODES[(k // 2 + i) % 6])
                cal = c["templates"][(k + i) % 12]
                need(
                    sorted(cal.values())
                    == ["blank", "expected", "item", "old", "wrong"]
                    and all(re.fullmatch("[a-f0-9]{64}", key) for key in cal)
                )
                for token, name in cal.items():
                    card = (
                        ("expected", c["head"] + 2)
                        if name == "old"
                        else (name, 0 if name == "blank" else c["head"] + 3)
                    )
                    need(
                        by_card.setdefault(card, token) == token
                        and by_hash.setdefault(token, card) == card
                    )
                rows.append(score(c, x, truth[x["zone"]]))
    return rows


def totals(rows):
    fields = (
        "expected",
        "hit",
        "queued_bad",
        "blocked",
        "during",
        "pre_full",
        "wrong",
        "wrong_ack",
        "ack",
        "count",
    )
    return {
        m: {k: sum(r[k] for r in rows if r["mode"] == m) for k in fields} for m in MODES
    }


def verified():
    data = OUT.read_bytes()
    need(sha(data) == PIN)
    return audit(json.loads(data))


if __name__ == "__main__":
    print(totals(verified()))
