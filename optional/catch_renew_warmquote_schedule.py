"""Local scheduled rule experiment. Replay uses only frozen observations."""

import hashlib
import json
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_quotepulse_plugin as lab

HERE = Path(__file__).resolve()
FIXTURE = HERE.with_suffix(".php")
ROOT = HERE.parents[1]
LAB = ROOT / "artifacts/ow-warmquote-schedule"
OUT = ROOT / "results/measured/catch-renew-warmquote-schedule.json"


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def need(ok):
    if not ok:
        raise ValueError("WarmQuote schedule observation mismatch")


def capture():
    LAB.mkdir(exist_ok=True)
    rows = []
    with patch.object(lab, "FIXTURE", FIXTURE), lab.shop() as run:
        need(run("configure", True))

        def call(name, role, args, target=None):
            if target is not None:
                time.sleep(max(0, target + 0.035 - time.time()))
            data = run(role, args)
            rows.append({"name": name, "target": target, "args": args, **data})
            print(
                name,
                data["events"],
                data["stored"],
                data["sql"],
                data.get("quote", {}).get("cart", {}).get("total"),
                flush=True,
                file=sys.stderr,
            )

        t = int(time.time()) + 5
        call("plan", "schedule", [1, 10, t, t + 4, False])
        for name, delta in [
            ("prior", -1),
            ("first", 0),
            ("middle", 2),
            ("last", 4),
            ("expired", 5),
        ]:
            call(name, "read", [0, None], t + delta)
        t = int(time.time()) + 5
        call("propose", "schedule", [1, 8, t, t + 10, False])
        call("revise", "schedule", [1, 8, t + 3, t + 10, False])
        call("old", "read", [1, None], t)
        call("new", "read", [1, None], t + 3)
        call("cancel", "schedule", [0, 8, t + 3, t + 10, False])
        call("withdrawn", "read", [1, None], t + 6)
        t = int(time.time()) + 4
        call("short", "schedule", [1, 10, t, t + 3, False])
        call("overrun", "read", [0, t + 4], t + 3)
        call("fresh", "read", [0, None], t + 5)
        t = int(time.time()) + 4
        call("naive", "schedule", [1, 10, t, t + 4, True])
        call("utc", "read", [0, None], t + 1)
    return {"zip": lab.ZIP, "rows": rows}


PIN = "4e035af2226d7e04058edb94eb21915f3f0c72b2836a3e13da65134626afff34"
SOURCES = {
    FIXTURE: "f007d5affb0e6adb49122d330c1e4b339b5e6932baa42bd86135877adf891014",
    HERE.with_name(
        "catch_renew_warmquote_schedule_observe.php"
    ): "1871c6e89538bdf08a301237f72f1c77b6abecbcb2f97ff394db5627c905ae3e",
    lab.FIXTURE: "265e4aae1d535ce5042353f2ee22f570f459c455bd9f9a99e2d7c7109cae3cfc",
    ROOT
    / "tools/offerwatch_renew_quotepulse_hook.php": "eae8774d1845572b404e40dc7bfaf00a012fe2527202953171e7f8ad85dea722",
    ROOT
    / "research/catch-renew-warmquote-schedule-plan.ko.md": "98a95c0f51b30100dbf2cb1198f70a2c0d7cd667dbb0893d5c868b4e85f57e75",
}
US = 1_000_000
OFFSET = 9 * 3600
NAMES = [
    "plan",
    "prior",
    "first",
    "middle",
    "last",
    "expired",
    "propose",
    "revise",
    "old",
    "new",
    "cancel",
    "withdrawn",
    "short",
    "overrun",
    "fresh",
    "naive",
    "utc",
]


def frozen():
    raw = OUT.read_bytes()
    need(hashlib.sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def review_at(stored, offset, selected):
    """Next unobserved edge in UTC seconds, fixed-offset fixture only."""
    _, enabled, start, end = stored
    if not enabled or selected > end:
        return None
    return (start if selected < start else end + 1) - offset


def usable(sample, now, *, same_revision):
    """Only a timing veto. Other eligibility, identity and freshness checks still apply."""
    [[_, stamp, _]] = sample["sql"]
    boundary = review_at(sample["stored"], sample["offset"], stamp)
    return (
        same_revision is True
        and type(now) is int
        and sample["finish"] <= now
        and (boundary is None or now < boundary * US)
    )


def expected(data):
    # Reconstruct relative order from only the four requested anchor instants.
    a, b, c, d = [data[k]["args"][2] for k in ("plan", "propose", "short", "naive")]
    return {
        "plan": [1, 10, a, a + 4, False],
        "propose": [1, 8, b, b + 10, False],
        "revise": [1, 8, b + 3, b + 10, False],
        "cancel": [0, 8, b + 3, b + 10, False],
        "short": [1, 10, c, c + 3, False],
        "naive": [1, 10, d, d + 4, True],
    }, {
        "prior": a - 1,
        "first": a,
        "middle": a + 2,
        "last": a + 4,
        "expired": a + 5,
        "old": b,
        "new": b + 3,
        "withdrawn": b + 6,
        "overrun": c + 3,
        "fresh": c + 5,
        "utc": d + 1,
    }


def check_cart(quote, reverse, rate):
    unit = 96000 - 960 * rate
    net = unit * 2
    total = net + 97000
    text = f"Title Range Discount Window 2 {rate}% &#8361;{unit:,}" if rate else ""
    need(quote["surface"] == quote["table"] == text)
    need(quote["units"] == [96000, 97000])
    need(
        quote["cart"]
        == {
            "raw": [[6, unit * 1_000_000], [6, 97000 * US]],
            "lines": [[2, unit, net], [1, 97000, 97000]],
            "steps": [97000 if reverse else net, total],
            "total": total,
        }
    )


def replay(data):
    need(data["zip"] == lab.ZIP and len(data["rows"]) == len(NAMES))
    rows = {r["name"]: r for r in data["rows"]}
    need(list(rows) == NAMES)
    writes, targets = expected(rows)
    rule_id = rows["plan"]["stored"][0]
    need(rule_id > 0)
    prev_end = 0
    rejected = []
    prices = {}
    for key, row in rows.items():
        need(row["versions"] == ["7.2", "11.4.1", "2.6.18", "8.5.4"])
        need(row["offset"] == OFFSET)
        [[instant, left, right]] = row["sql"]
        need(prev_end < row["mu"] <= instant <= row["entry"] <= row["end"])
        prev_end = row["end"]
        need(left == right == instant // US + OFFSET)
        writing = int(key in writes)
        need(row["events"] == {"rule": writing, "dirty": writing, "product": 0})
        if writing:
            enabled, pct, a, b, utc = writes[key]
            shift = 0 if utc else OFFSET
            need(row["target"] is None and row["args"] == writes[key])
            need("quote" not in row)
            if key == "cancel":
                need(a * US <= row["entry"] <= row["end"] < (b + 1) * US)
            else:
                need(row["end"] < a * US)
            stored = [rule_id, enabled, a + shift, b + shift]
        need(row["stored"] == stored)
        if writing:
            continue
        target = targets[key]
        reverse = int(key in ("old", "new", "withdrawn"))
        pause = target + 1 if key == "overrun" else None
        need(row["target"] == target == left - OFFSET)
        need(row["args"] == [reverse, pause])
        need(row["entry"] <= row["render"] < row["finish"] <= row["end"])
        if pause is None:
            need(row["end"] // US == target)
        else:
            need(row["entry"] < pause * US <= row["render"])
        rate = pct if enabled and stored[2] <= left <= stored[3] else 0
        quote = row["quote"]
        check_cart(quote, reverse, rate)
        need(quote["html"] == rows["prior"]["quote"]["html"])
        prices[key] = quote["cart"]["total"]
        if not usable(row, row["finish"], same_revision=True):
            rejected.append(key)
    need(rejected == ["overrun"])
    wake = rows["overrun"]
    expiry = (wake["stored"][3] + 1 - OFFSET) * US
    return {
        "reads": len(prices),
        "saves": len(writes),
        "totals": prices,
        "rejectedAtFinish": rejected,
        "sqlBeforeExpiryUs": expiry - wake["sql"][0][0],
        "renderAfterExpiryUs": wake["render"] - expiry,
        "finishAfterExpiryUs": wake["finish"] - expiry,
        "firstWindowReplay": policies(rows),
    }


def policies(rows):
    """Replay the five fixed observations with shared high-price registration."""
    steps = ["prior", "first", "middle", "last", "expired"]
    totals = [rows[k]["quote"]["cart"]["total"] for k in steps]
    first = {i for i in range(1, len(totals)) if totals[i] <= 280000 < totals[i - 1]}
    need(first == {1})
    out = {}
    for policy in ("saveOnly", "startOnly", "bothEdges", "eachSample"):
        reads = []
        carried = []
        next_at = None
        for i, key in enumerate(steps):
            sample = rows[key]
            due = next_at is not None and sample["target"] >= next_at
            if (
                i == 0
                or policy == "eachSample"
                or (policy == "bothEdges" and due)
                or (policy == "startOnly" and due and len(reads) == 1)
            ):
                reads.append(key)
                total = totals[i]
                next_at = review_at(sample["stored"], OFFSET, sample["sql"][0][1])
            carried.append(total)
        found = {
            i for i in range(1, len(totals)) if carried[i] <= 280000 < carried[i - 1]
        }
        out[policy] = {
            "reads": reads,
            "exact": len(first & found),
            "outdated": sum(p != q for p, q in zip(carried, totals, strict=True)),
        }
    return out


def main(args):
    need(all(digest(path) == pin for path, pin in SOURCES.items()))
    if not args:
        result = replay(frozen())
    elif args == ["--live"]:
        raw = capture()
        result = replay(raw)
        with tempfile.NamedTemporaryFile(
            "w", prefix="run-", suffix=".json", dir=LAB, delete=False
        ) as f:
            json.dump(raw, f, sort_keys=True, indent=2)
            f.write("\n")
        print(Path(f.name).name, file=sys.stderr)
    else:
        raise SystemExit(
            "usage: python3 -B -S -m optional.catch_renew_warmquote_schedule [--live]"
        )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main(sys.argv[1:])
