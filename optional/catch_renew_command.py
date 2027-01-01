"""Audit the isolated gateway, one-shop price records and actual desktop pixels."""

import base64
import hashlib
import json
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/measured/catch-renew-command.json"
PIN = "54ff22216d7db8f3ba8bd90b7b798d1a8e249bf4831b82b287b726fd9d4b6961"
PLANS = [
    "64c39b662f6d4a19c065478681a9d93ed097c00c72ea88fcf6406a447a5635c6",
    "8f12bd338ae0aeee5b701e1aa0292b140642e1500f0ed5076baf6c4c689c7cac",
]
NAMES = [f"WX-{i}" for i in range(101, 109)]


def need(value):
    if not value:
        raise ValueError("Invalid scheduled replay")


def encode(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False).encode("ascii")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def sources():
    names = [
        "research/catch-renew-command-plan.ko.md",
        "research/catch-renew-command-launch-plan.ko.md",
        "optional/catch_renew_command_live.py",
        "optional/catch_renew_command_run.sh",
        "tools/offerwatch_renew_command.cjs",
        "optional/catch_renew_saves.php",
        "optional/catch_renew_saves_live.py",
        "optional/catch_renew_relabel.py",
        "optional/catch_renew_wake.php",
        "optional/catch_renew_shelf_live.py",
        "optional/catch_renew_native_wire.py",
        "optional/catch_renew_quote_wire.py",
        "optional/native_display.py",
        *[f"tools/offerwatch_renew_{k}.js" for k in ("saves", "wake", "inbox")],
    ]
    result = {name: sha((ROOT / name).read_bytes()) for name in names}
    need(list(result.values())[:2] == PLANS)
    return result


def capture(folders):
    frames = {}
    runs = []
    for folder in folders:
        d = json.loads((folder / "trial.json").read_bytes())
        for k in ("initial", "restarted"):
            raw = (folder / (k + ".bgra")).read_bytes()
            frame = next(e["panel"][2] for e in d["events"] if e["case"] == k)
            need(sha(raw) == frame)
            frames[frame] = base64.b64encode(zlib.compress(raw, 9)).decode()
        runs.append(d)
    return {"sources": sources(), "runs": runs, "frames": frames}


def validate_page(issue, i, last, ttl):
    number, before, normal, current, proof, page, patch, source, length = issue
    rev = page[1]
    need(number == i and before == last and len(current) == 8)
    pending = (
        [] if i == 1 else [k for k in NAMES if k not in ("WX-101", "WX-102", "WX-106")]
    )
    need(page[:4] == ["obs1", rev, rev + ttl, pending])
    expected = []
    changed = []
    truth = []
    for n, (k, old, at, sale, obs) in enumerate(
        zip(NAMES, before, normal, current, proof, strict=True)
    ):
        unit = 95000 - 100 * n
        need(
            k == old[0] == at[0] == sale[0] == obs[0]
            and sale[1:3] == [unit, True]
            and sale[3] < rev < page[2] < sale[4]
        )
        if (n - 2 * i) % 8 < 5:
            need(
                at[1:] == [120000, False, 0, 0]
                and old[1] < obs[1] <= rev
                and obs[2] == 120000
            )
            truth.append(k)
        else:
            need(at[1:3] == [unit, True] and obs == old)
        expected.append([k, unit, sale[4], *(old if k in pending else obs)[1:]])
        if k in pending:
            changed.append(obs)
    need(
        page[4] == expected
        and patch == (["amend1", rev, rev + ttl, changed] if pending else None)
    )
    need(
        source == sha(encode([page, patch]))
        and length == len(encode([page, patch, source]))
    )
    return sorted(truth, reverse=True)


def audit_run(d, launch, frames):
    need(d["versions"]["woocommerce"] == "11.4.1" and d["openclaw"] == "2026.12.12")
    need(d["node"] == "v24.19.0" and d["orders"] == [0, 0] and d["requests"] == 11)
    need(d["schedule"]["kind"] == "every" and d["schedule"]["everyMs"] == 6000)
    need(d["differentProcess"] and d["sameJob"] and ("launcher" in d) == launch)
    events = d["events"]
    names = [
        "initial",
        "repeated",
        "restarted",
        *(["overdue"] if launch else []),
        "recovered",
        "withdraw",
        "disabled",
        "corrupt",
        "expired",
    ]
    need([e["case"] for e in events] == names)
    ticks = [e for e in events if not launch or e["case"] != "restarted"]
    hist = sorted(d["history"])
    need(len(hist) == len(ticks) == 8)
    for (a, ms, status, sent), e in zip(hist, ticks, strict=True):
        need(status == "ok" and sent is False and a <= e["view"]["at"] <= a + ms)
    need(len(d["issues"]) == 3 and len(d["screens"]) == 2)
    t = d["since"]
    first, second, third = [row[5][1] for row in d["issues"]]
    need(
        t
        < first
        < hist[0][0]
        < hist[1][0]
        < d["stopRequested"]
        <= d["stopped"]
        < second
        < d["restart"]
        < d["listening"]
        < third
    )
    need(5000 <= d["restart"] - second < 9600)
    if launch:
        need(
            d["restart"]
            <= d["launcher"]
            <= events[2]["view"]["at"]
            < second + 9600
            <= hist[2][0]
        )
    for e in events:
        v = e["view"]
        need(t < v["at"] <= e["arrived"])
        t = e["arrived"]
        case = e["case"]
        if case in ("initial", "restarted", "withdraw"):
            continue
        expected = (
            "review"
            if case == "repeated" or (case == "recovered" and not launch)
            else "hold"
        )
        need(
            v["mode"] == expected
            and not v["check"]
            and not e["quotes"]
            and "panel" not in e
        )
        if expected == "review":
            need(
                v["revision"] == (first if case == "repeated" else second)
                and v["at"] < v["until"]
            )
    need(t > first + 35000)
    previous = [[k, 0, 0] for k in NAMES]
    alert = {}
    scores = []
    for j, i in enumerate((1, 0, 2)):
        issue = d["issues"][j]
        keys = validate_page(issue, i, previous, 9600 if launch and i == 0 else 35000)
        previous = issue[4]
        page = issue[5]
        rev = page[1]
        case = ("initial", "restarted", "withdraw")[j]
        e = next(row for row in events if row["case"] == case)
        v = e["view"]
        need(
            v["mode"] == "review"
            and v["revision"] == rev
            and v["source"] == issue[7]
            and v["until"] == page[2]
            and rev <= v["at"] < page[2]
        )
        selected = [
            k for k, stamp, _ in reversed(previous) if stamp > alert.get(k, d["since"])
        ]
        need(selected == keys == v["check"])
        quotes = e["quotes"]
        need([r[0] for r in quotes] == (keys if j < 2 else keys[:1]))
        last = e["arrived"]
        for k, a, obs, b, unit, fee, total in quotes:
            need(
                unit == 95000 - 100 * NAMES.index(k)
                and fee == 4000
                and total == unit + fee <= 100000
            )
            need(last <= a <= obs <= b < min(a + 7000, page[2]))
            last = b
        if j == 2:
            need(last <= e["halt"] and "panel" not in e)
            continue
        panel, lines, frame = e["panel"]
        need(last <= panel < min(page[2], quotes[0][1] + 7000))
        reference = d["screens"][j]
        need(
            reference["text"] == lines
            and reference["expected"] == frame
            and frame in frames
        )
        alternatives = reference["altered"]
        need(
            len(alternatives) == 5
            and all(len(pair) == 2 and frame not in pair for pair in alternatives)
        )
        fields = [f"{q[0][3:]}/{q[-1]}" for q in quotes]
        need(lines == ["WX 배송포함₩ " + " ".join(fields[:2]), " ".join(fields[2:])])
        starts = [
            r[0] for r in reversed(issue[3]) if r[3] > alert.get(r[0], d["since"])
        ][:5]
        wait = [
            k
            for k, _, _, stamp, _ in reversed(page[4])
            if k not in page[3] and stamp > alert.get(k, d["since"])
        ][:5]

        def hits(picks, truth):
            return [len(set(picks) & set(truth)), len(set(picks) - set(truth))]

        shadow = [
            hits(group, keys) for group in (NAMES[::-1][:5], starts, wait, selected)
        ]
        scores.append(
            {
                "shadow": shadow,
                "pick": v["at"] - rev,
                "panel": panel - rev,
                "frame": frame,
                "ttl": page[2] - rev,
            }
        )
        alert.update(dict.fromkeys(keys, panel))
    s = scores[1]
    at = d["restart"] - second
    return {
        "scores": scores,
        "offline": at,
        "scheduled": ticks[2]["view"]["at"] - d["restart"],
        "pick": s["pick"] - at,
        "panel": s["panel"] - at,
        "result": events[2]["arrived"] - d["restart"],
        "ready": d["listening"] - d["restart"],
    }


def audit(data):
    need(data["sources"] == sources() and len(data["runs"]) == 4)
    frames = data["frames"]
    for key, raw in frames.items():
        frame = zlib.decompress(base64.b64decode(raw, validate=True))
        need(len(frame) == 620 * 170 * 4 and sha(frame) == key)
    return [audit_run(d, j > 0, frames) for j, d in enumerate(data["runs"])]


def read():
    raw = FILE.read_bytes()
    need(sha(raw) == PIN)
    return json.loads(raw)


if __name__ == "__main__":
    for row in audit(read()):
        print(
            {k: v for k, v in row.items() if k != "scores"},
            [s["shadow"] for s in row["scores"]],
        )
