"""Independent audit of actual Woo sessions and a counterfactual missing-row replay."""

import json

from . import catch_renew_landed as history
from . import catch_renew_pocket_cases as scenarios

ROOT, sha, need = history.ROOT, history.sha, history.need
f = scenarios.f
OUT = history.OUT.with_name("catch-renew-pocket.json")
PIN = "8a8fb612e8b7ef5247702d745824726e9842d5a36df51ecd88a2c4332b1382b1"
MODES = ("current", "strict", "split", "partial", "one", "backfill", "exhaustive")


def sources():
    files = ["tools/offerwatch_renew_pocket" + s + ".py" for s in ("", "_woo")]
    files += [
        "optional/catch_renew_pocket" + s for s in ("_cases.py", "_live.py", "_run.sh")
    ]
    files += [
        "research/catch-renew-pocket-plan.ko.md",
        "tools/offerwatch_renew_postage.py",
        "optional/catch_renew_quote_wire.py",
        "optional/catch_renew_native_wire.py",
        "optional/woo/turns_batch.php",
    ]
    return {**history.sources(), **{k: sha((ROOT / k).read_bytes()) for k in files}}


def capture(folder):
    main = json.loads((folder / "trial.json").read_bytes())
    for c in main["cases"]:
        need(c == json.loads((folder / f"{c['j']}.json").read_bytes()))
    return {"inputs": sources(), "main": main}


def replay(rows, consent, mask, mode):
    need(mode in MODES and mask in range(4))
    seen = [0] + [i + 1 for i in range(2) if mask & (1 << i)]
    price = [r[3] for r in rows]

    def high(indices):
        return any(price[i] > f.CAP for i in indices)

    target = high([0, 1, 2]) and max(price[3:]) <= f.CAP and consent
    more = 0
    selected = high(seen)
    if mode == "current":
        selected = high([0])
    if mode == "strict":
        selected = selected and mask == 3
    if mode == "split":
        selected = sum(max(rows[i][k] for i in seen) for k in (1, 2)) > f.CAP
    if mode in ("one", "backfill", "exhaustive"):
        for i in (1, 2):
            if i in seen:
                continue
            if selected and mode != "exhaustive":
                break
            if mode == "one" and more == 1:
                break
            more += 1
            selected = selected or high([i])
    requested = selected and price[3] <= f.CAP and consent
    accepted = requested and price[4] <= f.CAP and rows[3][1:3] == rows[4][1:3]
    return {
        "hit": int(accepted and target),
        "false": int(accepted and not target),
        "miss": int(not accepted and target),
        "more": more,
        "carts": int(requested),
    }


def wire(data):
    need(len(data) == 3 and data[0][1] == 0 and data[1][1] > 0 and data[2][1] > 0)
    need(
        all(
            len(line) == 4
            and all(type(n) is int and 0 <= n < 2**20 for n in line)
            and min(line[0], line[2], line[3]) > 0
            for line in data
        )
    )


def analyze(c, user, end):
    j, g = c["j"], user["g"]
    rows = user["rows"]
    consent = j % 8 != 6
    actions = user["actions"]
    t = 0
    for i, (step, r) in enumerate(zip(c["phases"], rows, strict=True)):
        done, u, fee, total, until, begin, stats = r
        need(t <= step[0] <= step[1] <= begin <= done < until == end)
        need([u, fee, total] == [step[3], step[4][g], step[3] + step[4][g]])
        wire(stats)
        t = done
        if i == 0:
            need(t <= actions[0][2] <= actions[0][3] <= c["phases"][1][0])
        if i == 3:
            need(t <= actions[1][2] <= actions[1][3] <= c["phases"][4][0])
    evidence = any(r[3] > f.CAP for r in rows[:3])
    shown = evidence and consent and rows[-1][3] <= f.CAP
    next_seen = 1 + j % 2
    direct = rows[next_seen][3] > f.CAP
    need(rows[0][3] <= f.CAP and rows[3][3] <= f.CAP)
    picks = [["start", [0], {"status": "watching", "revision": 1}]]
    choice = {"status": "ask", "revision": 4} if evidence else {"status": "skip"}
    picks.append(
        [
            "sync",
            [0, next_seen, 3],
            choice
            if direct
            else {"status": "incomplete", "missing": 1, "next": 4 - next_seen},
        ]
    )
    if not direct:
        picks.append(["sync", [3 - next_seen, 3], choice])
    if not consent:
        picks.append(["revoke", None, {"status": "revoked"}])
    need(actions[len(picks) - 1][3] <= c["phases"][4][0])
    empty = {"status": "empty"}
    received = {
        "status": "ready",
        "revision": 4,
        "sku": f.KEY,
        "currency": "KRW",
        "total": rows[4][3],
        "until": min(end, rows[3][0] + 30001),
    }
    need(("check" in user) == (consent and evidence))
    if "check" in user:
        begin, done, amounts, result, stats = user["check"]
        need(t <= begin <= done <= actions[len(picks)][2] and amounts == rows[4][1:4])
        wire(stats)
        need(result == (received if shown else {"status": "skip"}))
    need(t <= actions[len(picks)][2])
    for op in ("read", "take"):
        picks.append([op, None, received if shown else empty])
    picks.append(["take", None, empty])
    if consent:
        picks.extend(
            [
                ["sync", [0, 1, 2, 3], {"status": "skip"} if shown else choice],
                ["read", None, empty],
            ]
        )
    t = 0
    for (op, indices, a, b, result), (expected, ix, value) in zip(
        actions, picks, strict=True
    ):
        need(t <= a <= b < min(end, rows[3][0] + 30001))
        need([op, indices, result] == [expected, ix, value])
        t = b
    return {
        "j": j,
        "g": g,
        "rows": [r[1:4] for r in rows],
        "consent": consent,
        "first": next_seen,
        "asked": evidence and consent,
        "valid": shown,
        "more": int(not direct),
        "actions": len(actions),
        "tests": [
            {m: replay(rows, consent, mask, m) for m in MODES} for mask in range(4)
        ],
    }


def audit(record):
    need(record["inputs"] == sources())
    d = record["main"]
    need(
        d["versions"]["woocommerce"] == "11.4.1" and d["versions"]["wordpress"] == "7.2"
    )
    need(d["after"] == 0 and d["seed"][2:] == [[0, 0, 0], []])
    need(len(d["cases"]) == 16 and d["end"] % 1000 == 0)
    anchor = d["initial"]
    need(anchor[0] <= anchor[1] <= d["seed"][0] <= d["seed"][1])
    need(anchor[2][0][:3] == [f.KEY, 95000, True] and anchor[2][0][4] == d["end"])
    results = []
    t = d["seed"][1]
    for j, c in enumerate(d["cases"]):
        need(j == c["j"] and t <= c["phases"][0][0])
        for r, (price, u, v, h) in zip(c["phases"], scenarios.scenario(j), strict=True):
            need(r[2:] == [f.KEY, price, [u, v], not h, d["end"], [0, 0, 0]])
        need([u["g"] for u in c["buyers"]] == [0, 1])
        for x, y in zip(*[u["rows"] for u in c["buyers"]], strict=True):
            need(x[0] <= y[5])
        results.extend(analyze(c, user, d["end"]) for user in c["buyers"])
        t = max(user["actions"][-1][3] for user in c["buyers"])
    need(
        d["sessions"] == 160 + sum(x["asked"] for x in results)
        and d["count"] == 3 * d["sessions"]
    )
    return results


def totals(items):
    return {
        "live": {
            k: sum(x[k] for x in items) for k in ("valid", "asked", "more", "actions")
        },
        "masks": {
            m: {
                k: sum(row[m][k] for x in items for row in x["tests"])
                for k in ("hit", "false", "miss", "more", "carts")
            }
            for m in MODES
        },
    }


def verified():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return audit(json.loads(raw))


if __name__ == "__main__":
    print(json.dumps(totals(verified())))
