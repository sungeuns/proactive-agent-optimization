"""Verify the second, independent deadline experiment, including short first flashes."""

import json

from optional import catch_renew_gate as gate

need, ROOT = gate.need, gate.ROOT
OUT = ROOT / "results/measured/catch-renew-grace.json"
PIN = "ba07439ba15d56307d4364908a5cd146e5345ba9e64a22bc5775e2fbfe47c93c"
MODES = ("seen", "arm", "grace", "withdraw")
SCENES = ("normal", "blind", "crash", "slow", "short", "edge", "drift", "crash_drift")


def sources():
    extra = (
        "optional/catch_renew_grace_live.py",
        "optional/catch_renew_grace_run.sh",
        "research/catch-renew-grace-plan.ko.md",
    )
    return gate.sources() | {k: gate.digest((ROOT / k).read_bytes()) for k in extra}


def capture(folder):
    data = gate.capture(folder)
    data["inputs"] = sources()
    return data


def lane(row, mode, scene, mapping):
    end = {"edge": 3150, "short": 2470}.get(scene, 3550)
    late = scene in ("drift", "crash_drift")
    # The policy knows only the deadline and scheduled second try. Do not
    # supply the observed wake time to the first decision.
    planned = 250 if end >= 3150 else 0
    budgets = {
        "arm": (120, 120),
        "grace": (planned, 0),
        "withdraw": (planned, 0),
        "seen": (0, 0),
    }[mode]
    need(set(row) == {"meter", "steps", "pending"} and len(row["steps"]) == 2)
    trace = gate.trace(row["meter"], mapping)
    result = gate.outcome(trace, end)
    approved = refused = killed = count = withdrawn = 0
    windows = []
    for i, (step, budget) in enumerate(zip(row["steps"], budgets, strict=True)):
        target = (2700 if late else 1900) if i else 100
        start, request = step["start"], step["request"]
        need(
            type(start) is int
            and type(request) is int
            and target <= start <= request < target + 200
        )
        fields = {"start", "state", "request", "exit"}
        status = "late" if end - start <= 1000 else "empty" if approved else "claimed"
        need(step["state"] == status)
        if status != "claimed":
            need(step["exit"] == 0 and set(step) == fields)
            continue
        missing = not i and scene in ("blind", "short", "drift", "edge")
        crash = not i and scene in ("crash", "crash_drift")
        slow = not i and scene == "slow"
        reply = step.get("reply")
        if missing:
            need(reply is None and step["exit"] is None)
        else:
            ready, arrived, label, live = reply
            fields.add("reply")
            need(request + (200 if slow else 0) <= ready <= arrived < end)
            need(label in ("a", "blank", "unknown") and type(live) is bool)
        ok = reply and reply[3] and reply[2] == "blank" and reply[1] - request <= budget
        post = step.get("sent")
        if not budget or ok:
            need(post and "closed" in step)
            fields.update(("sent", "closed"))
            a, b, ref = post
            need(type(ref) is int and ref > 0 and request <= a <= b < end - 1000)
            if budget:
                need(reply[1] <= a <= request + budget + 10)
            else:
                need(a - request < 120)
            close = step["closed"]
            if crash and mode == "withdraw":
                fields.add("exit_seen")
                need(step["kill"] <= step["exit_seen"] <= close < step["kill"] + 150)
                withdrawn += 1
            else:
                when = min(end - 100, 3310) if i else 1460
                need(b < when <= close < min(end, when + 180))
            windows.append((a, close))
        else:
            fields.add("release")
            need(
                "release" in step
                and request + budget <= step["release"] < request + budget + 150
            )
            refused += 1
        if crash:
            fields.add("kill")
            need(step["exit"] == -9 and post and reply)
            latest = max(post[1], reply[1])
            need(latest <= step["kill"] < latest + 150)
            killed += 1
        elif not missing:
            fields.add("observer")
            need(step["exit"] == 0)
            checked, size = gate.witness(step["observer"], mapping, reply, post, end)
            if checked:
                _, _, first, last, _, _ = step["observer"]["receipt"]
                need(
                    any(
                        a - 50 <= first <= last <= b + 50 for a, b in result["segments"]
                    )
                )
            count += size
            approved += checked
        need(set(step) == fields)
    for a, b in result["segments"]:
        need(any(x <= a <= b <= y + 150 for x, y in windows))
    need(approved <= 1 and row["pending"] == (None if approved else 4))
    return result | {
        "sent": len(windows),
        "confirmed": approved,
        "declined": refused,
        "kills": killed,
        "pending": int(row["pending"] == 4),
        "observer_frames": count,
        "uncertain": len(row["meter"]["uncertain"]),
        "withdrawn": withdrawn,
        "any_repeat": int(len(result["segments"]) > 1),
        "clean": int(result["success"] and not result["partial"]),
        "clean_with_receipt": int(
            result["success"] and not result["partial"] and approved
        ),
    }


def audit(record):
    need(set(record) == {"main", "inputs"} and record["inputs"] == sources())
    main = record["main"]
    need(main["binaries"] == gate.BINARIES and len(main["screens"]) == 4)
    for mapping in main["screens"]:
        need(
            sorted(mapping.values()) == ["a", "b", "blank", "sku", "won"]
            and all(map(gate.token, mapping))
        )
    need(len(main["cases"]) == 4 * len(SCENES))
    cases = []
    for n, row in enumerate(main["cases"]):
        turn, j = divmod(n, len(SCENES))
        scene = SCENES[(j + 2 * turn) % len(SCENES)]
        need(
            row["turn"] == turn
            and row["scene"] == scene
            and set(row["by"]) == set(MODES)
        )
        by = {
            mode: lane(row["by"][mode], mode, scene, main["screens"][(turn + i) % 4])
            for i, mode in enumerate(MODES)
        }
        cases.append({"turn": turn, "scene": scene, "by": by})
    return cases


def totals(rows):
    keys = (
        "sent",
        "confirmed",
        "success",
        "duplicate",
        "miss",
        "partial",
        "any_repeat",
        "clean",
        "clean_with_receipt",
        "wrong",
        "late",
        "pending",
        "declined",
        "kills",
        "withdrawn",
        "frames",
        "observer_frames",
        "unknown",
        "uncertain",
        "invalid",
    )
    return {
        mode: {k: sum(row["by"][mode][k] for row in rows) for k in keys}
        for mode in MODES
    }


def sensitivity(rows, minimum):
    """Regrade the saved screen intervals only. Receipts and scheduling stay fixed."""
    need(type(minimum) is int and minimum > 0)
    by_mode = {}
    for mode in MODES:
        results = [r["by"][mode] for r in rows]
        valid = [v for v in results if not (v["invalid"] or v["wrong"] or v["late"])]
        segments = [v["segments"] for v in valid]
        counts = [sum(b - a >= minimum for a, b in spans) for spans in segments]
        by_mode[mode] = {
            "one": counts.count(1),
            "none": counts.count(0),
            "several": sum(n >= 2 for n in counts),
            "only_one_visible": sum(
                n == 1 and len(spans) == 1
                for n, spans in zip(counts, segments, strict=True)
            ),
            "excluded": len(results) - len(valid),
        }
    return by_mode


def verified():
    raw = OUT.read_bytes()
    need(gate.digest(raw) == PIN)
    return audit(json.loads(raw))


if __name__ == "__main__":
    print(json.dumps(totals(verified()), sort_keys=True))
