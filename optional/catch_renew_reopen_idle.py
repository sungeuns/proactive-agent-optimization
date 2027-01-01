"""Audit recorded SQLite opens, thread CPU and latency without live subscribers."""

import argparse
import hashlib
import json
from pathlib import Path

from . import catch_renew_sentry_app as build

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-reopen-idle.json"
TRIAL = "ae70e6f699edc1f192acfd59644cfa1e8981c4b4f22690e68586583d2b158af4"
PIN = "c12dfcb38c367c70c9f20c77a81fd5f2150f77e06f16b6bc0545c1c968277087"
SCENES = ("quiet", "same", "higher", "revoke", "miss", "race")
MODES = ("demo", "paced", "wait", "wake")
PLAN = "research/catch-renew-reopen-idle-plan.ko.md"
PERIOD = {"demo": 15, "paced": 100}


def need(condition):
    if not condition:
        raise ValueError("Inconsistent idle measurement")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def sources():
    names = (
        *build.FILES,
        PLAN,
        "optional/catch_renew_reopen_idle_live.py",
        "optional/catch_renew_reopen_idle_run.sh",
        "optional/catch_renew_show_live.py",
        "optional/catch_renew_sentry_app.py",
        "tools/offerwatch_renew_reopen.py",
        "tools/offerwatch_renew_reopen_watch.py",
        "examples/renew-reopen/wait_for_offer.py",
    )
    return {name: sha((ROOT / name).read_bytes()) for name in names}


def encode(data):
    # Preserve execution order (dict insertion order) from the live recorder.
    return json.dumps(data).encode("ascii")


def capture(folder):
    root = Path(folder)
    raw = (root / "trial.json").read_bytes()
    need(sha(raw) == TRIAL)
    trial = json.loads(raw)
    need(raw == encode(trial))
    hashes = []
    for i, case in enumerate(trial["cases"]):
        data = (root / f"{i}.json").read_bytes()
        need(data == encode(case))
        hashes.append(sha(data))
    return {
        "inputs": sources(),
        "trial_sha256": TRIAL,
        "case_sha256": hashes,
        "main": trial,
    }


def event_at(c, mode, last):
    """Verify the seller's sequential writes and choose one decision reference."""
    scene = c["scene"]
    cut = c["cut"]
    event = c["events"].get(mode, {})
    keys = set()
    revoke = scene in ("revoke", "miss", "race")
    publish = scene in ("same", "higher", "race")
    wake = scene in ("revoke", "race") and mode == "wake"
    if revoke:
        keys.add("revoked")
    if wake:
        keys.add("wake")
    if publish:
        keys.update(("row", "at"))
    need(set(event) == keys)
    timeline = []
    if revoke:
        timeline.append(event["revoked"])
    if wake:
        timeline.append(event["wake"])
    if publish:
        revision, t, unit, fee, stock, expires = event["row"]
        need(all(type(x) is int for x in (revision, t, unit, fee, expires)))
        need(
            (revision, unit, fee, expires)
            == (4, 96000, 4000 + int(scene == "higher"), cut + 5000)
        )
        need(stock is True)
        timeline.extend([t, event["at"]])
    if timeline:
        need(all(type(t) is int for t in timeline))
        need(last <= timeline[0] and timeline == sorted(timeline))
        need(
            cut + (1050 if revoke else 1200) <= timeline[0]
            and timeline[-1] < cut + 5000
        )
        last = timeline[-1]
    if revoke:
        return last, event["revoked"], "revoked", wake
    if publish:
        return last, event["at"], "ask" if unit + fee <= 100000 else "skip", wake
    return last, cut + 5000, "closed", wake


def observation(c, index, mode, reference, status, wake):
    x = c["results"][mode]
    fields = ("begin", "end", "cpu", "opens", "reads", "updates")
    need(set(x) == {*fields, "status", "inbox"})
    need(all(type(x[k]) is int for k in fields))
    begin, end, cpu, opens, reads, updates = (x[k] for k in fields)
    cut = c["cut"]
    need(cut <= begin < reference <= end and begin < cut + 5000)
    need(x["status"] == status and x["inbox"] == "empty")
    if status != "closed":
        need(end < cut + 5000)
    if wake:
        need(c["events"][mode]["wake"] <= end)

    # In the recorded race all four workers stop on revocation before taking
    # another public body. A consumed notification is different from a write.
    fresh = int(status in ("ask", "skip"))
    need((reads, updates) == (1 + fresh, fresh))
    duration = end - begin
    # thread_time_ns excludes waiting, and timestamps are truncated to ms.
    need(0 < cpu <= (duration + 1) * 1_000_000)
    # Each public read opens the watch once. A newly published decision needs
    # one more transaction, and both blocking workers check due once up front.
    decisions = opens - reads - fresh - int(mode not in PERIOD)
    need(decisions >= 2)
    if mode in PERIOD:
        need((decisions - 1) * PERIOD[mode] <= duration + 1)
    return {
        "index": index,
        "rep": index // len(SCENES),
        "scene": c["scene"],
        "mode": mode,
        "cut": cut,
        "reference": reference,
        "latency": end - reference,
        "wake": int(wake),
        **x,
    }


def analyze(trial):
    """Check the execution design independently of file integrity checks."""
    need(set(trial) == {"app", "cases"} and trial["app"] == sha(build.package()))
    plan = SCENES + SCENES[::-1]
    need(len(trial["cases"]) == len(plan))
    rows = []
    last = 0
    for index, c in enumerate(trial["cases"]):
        need(set(c) == {"scene", "cut", "rows", "events", "results"})
        scene = plan[index]
        cut = c["cut"]
        need(c["scene"] == scene and type(cut) is int)
        t = cut - 930
        need(t >= last)
        originals = [
            [1, t - 3000, 95000, 4000, True, t + 20000],
            [2, t - 2000, 100000, 4000, True, t + 20000],
            [3, t - 1000, 96000, 4000, True, cut],
        ]
        need(encode(c["rows"]) == encode(originals))
        modes = MODES[index % 4 :] + MODES[: index % 4]
        need(tuple(c["results"]) == modes)
        need(tuple(c["events"]) == (() if scene == "quiet" else modes))
        previous = cut
        for mode in modes:
            previous, reference, status, wake = event_at(c, mode, previous)
            row = observation(c, index, mode, reference, status, wake)
            rows.append(row)
            last = max(last, row["end"], previous)
    return rows


def audit(record):
    need(set(record) == {"inputs", "main", "case_sha256", "trial_sha256"})
    need(record["inputs"] == sources())
    trial = record["main"]
    need(sha(encode(trial)) == record["trial_sha256"] == TRIAL)
    need(record["case_sha256"] == [sha(encode(c)) for c in trial["cases"]])
    return analyze(trial)


def verified():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return audit(json.loads(raw))


def totals(rows):
    return {
        mode: {
            field: sum(row[field] for row in rows if row["mode"] == mode)
            for field in ("opens", "cpu", "reads", "updates", "latency", "wake")
        }
        for mode in MODES
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--compare", type=Path, help="Check original trial.json and 12 case files"
    )
    args = parser.parse_args()
    rows = verified()
    if args.compare:
        need(capture(args.compare) == json.loads(OUT.read_bytes()))
    print(json.dumps(totals(rows)))


if __name__ == "__main__":
    main()
