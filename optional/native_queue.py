"""Compare submitting to a paused renderer with rechecking a host-held candidate."""

import time

from optional.native_display import ms, must
from optional.native_trials import GAP, check_drift, clear, observe, rotate
from optional.native_worker import now
from pilot.display import grade

# Milliseconds relative to start. Consent is checked independently of the price.
SCENARIOS = {
    "expiry": (500, None, 680),
    "revocation": (950, 300, 500),
    "valid": (950, None, 500),
    "reprice": (950, None, 500),
    "controls": (950, None, 500),
}
POLICIES = ("enqueue", "recall", "recheck", "available")


def gate(*, at, deadline, approved, total, available):
    """At the last controllable instant, fail closed on unknown or changed terms."""
    if type(at) is not int or type(deadline) is not int or not 0 <= at < deadline:
        return "expired"
    if approved is not True:
        return "revoked"
    if available is not True or type(total) is not int or total != 700000:
        return "changed"
    return "submit"


def block(screens, scenario):
    end, revoked, resume = SCENARIOS[scenario]
    controls = scenario == "controls"
    labels = ("wrong", "twice", "no_consent", "no_stock") if controls else POLICIES
    rows = [{"policy": name, "requests": [], "accepted": []} for name in labels]
    traces = [[] for _ in rows]
    ids = {}
    clear(screens)
    if not controls:
        for screen in screens[:3]:
            screen.pause(True)
    epoch, monotonic = now(), ms()
    zero = epoch + 120

    def send(i, name="exact", timeout=200):
        rows[i]["requests"].append(now() - zero)
        ids[i] = screens[i].send(name, timeout=timeout)
        rows[i]["accepted"].append(now() - zero)

    def release(i, approved, total, available):
        at = now() - zero
        reason = gate(
            at=at, deadline=end, approved=approved, total=total, available=available
        )
        rows[i].update(
            checked=at, decision=reason, total=total, approved=approved, stock=available
        )
        if reason == "submit" and now() - zero < end:
            send(i)

    sent = recalled = resumed = False
    while now() - zero < 1250:
        observe(screens, traces, zero)
        t = now() - zero
        if not sent and t >= 80:
            sent = True
            if controls:
                send(0, "wrong")
                send(1)
                release(2, False, 700000, True)
                release(3, True, 700000, False)
            else:
                send(0)
                send(1)
                send(3, timeout=130)
        if not recalled and t >= (530 if scenario == "expiry" else 350):
            recalled = True
            if scenario in ("expiry", "revocation", "reprice"):
                screens[1].close(ids[1])
                rows[1]["closed"] = now() - zero
        if not resumed and t >= resume:
            resumed = True
            if controls:
                send(1)
            else:
                for i in range(3):
                    screens[i].pause(False)
                    rows[i]["resumed"] = now() - zero
                release(
                    2,
                    revoked is None or now() - zero < revoked,
                    700001 if scenario == "reprice" else 700000,
                    True,
                )
        time.sleep(0.005)
    check_drift(epoch, monotonic)
    must(sent and resumed and recalled, "incomplete queue control")
    for i, row in enumerate(rows):
        # Under reprice, first discount validity ends at 300. Its message after
        # that point is stale even if the original announced sale continues.
        window = {
            "start": 0,
            "end": 300 if scenario == "reprice" else end,
            "revoked": 0 if row["policy"] == "no_consent" else revoked,
            "eligible": row["policy"] != "no_stock",
            "max_gap": GAP,
        }
        row.update(
            window=window,
            samples=traces[i],
            evidence=grade(samples=traces[i], **window),
        )
    clear(screens)
    return {"scenario": scenario, "announced_end": end, "cases": rows}


def run(screens, rounds):
    blocks = []
    for n, scenario in enumerate(tuple(SCENARIOS) * rounds):
        result = block(rotate(screens, n), scenario)
        print(
            n + 1,
            scenario,
            *(c["evidence"]["outcome"] for c in result["cases"]),
            flush=True,
        )
        blocks.append(result)
    return {"blocks": blocks}
