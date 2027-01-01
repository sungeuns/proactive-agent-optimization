"""Replay the age of a SteamCozy batch at commit, without assuming any price changed."""

import json
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/catch-renew-proof-delay.json"
SOURCE = "https://github.com/scos-lab/steamcozy-prices/tree/110aaa2de166c1a62a1256f44dd756ae51ce1b54/data"
INPUTS = {
    "calendar": (
        140,
        "2760e5737feba4b6f85836bf88f63b7318ce7aaa36fe10e7cc0c6d28c2b0189c",
    ),
    "spacing": (66, "c2a93c6dad7feed3e3df6bc65fbb0f39889d9387880b832042a56e3b35915eaf"),
}
CAP_MINUTES = (15, 20, 30, 45, 60, 80, 90)
WAITS = (0, 600, 1800, 3600)


def need(valid):
    if not valid:
        raise ValueError("Inconsistent SteamCozy batch evidence")


def gaps(rows):
    """UTC filename minute to UTC commit second. No product observation timestamps."""
    result = []
    last = None
    seen = set()
    for row in rows:
        a, b = row["start"], row["end"]
        start, end = datetime.fromisoformat(a), datetime.fromisoformat(b)
        need(start.strftime("%Y-%m-%dT%H:%M:00Z") == a)
        need(end.strftime("%Y-%m-%dT%H:%M:%SZ") == b)
        need(start.strftime("data/%Y-%m/%Y-%m-%d_%H%M.csv") == row["path"])
        need(start < end and (last is None or last < start))
        need(row["commit"] not in seen)
        seen.add(row["commit"])
        result.append(int((end - start).total_seconds()))
        last = end
    return result


def eligible(ages, cap_seconds, wait_seconds):
    """Ages in whole seconds. Expire at equality. 'Receipt' restarts only on arrival."""
    need(type(cap_seconds) is int and cap_seconds > 0)
    need(type(wait_seconds) is int and wait_seconds >= 0)
    need(ages and all(type(a) is int and a >= 0 for a in ages))
    room = cap_seconds - wait_seconds
    return {
        "minute_start": sum(age < room for age in ages),
        "minute_last_second": sum(max(0, age - 59) < room for age in ages),
        "commit": len(ages) if room > 0 else 0,
        "receipt": len(ages),
    }


def cohort(name, count, pin):
    path = ROOT / f"results/measured/catch-renew-{name}-inputs.json"
    raw = path.read_bytes()
    need(sha256(raw).hexdigest() == pin)
    rows = json.loads(raw)
    need(len(rows) == count)
    ages = gaps(rows)
    return {
        "input": path.relative_to(ROOT).as_posix(),
        "sha256": pin,
        "files": len(rows),
        "first_start": rows[0]["start"],
        "last_commit": rows[-1]["end"],
        "start_to_commit_seconds": {
            "min": min(ages),
            "median": median(ages),
            "max": max(ages),
        },
        "caps_minutes": {str(cap): eligible(ages, cap * 60, 0) for cap in CAP_MINUTES},
        "cap_60_minutes_wait_seconds": {
            str(wait): eligible(ages, 3600, wait) for wait in WAITS
        },
    }


def report():
    sections = {name: cohort(name, *spec) for name, spec in INPUTS.items()}
    need(sections["calendar"]["last_commit"] < sections["spacing"]["first_start"])
    return {
        "source": SOURCE,
        "unit": "one batch, not an individual item or a delivered alert",
        "eligible": "assumed age at receipt strictly below cap, no wait unless specified",
        "cohorts": sections,
    }


def main():
    result = report()
    need(result == json.loads(OUT.read_bytes()))
    for name, data in result["cohorts"].items():
        print(
            name,
            "batch-start cap 60 min",
            data["caps_minutes"]["60"]["minute_start"],
            "/",
            data["files"],
        )


if __name__ == "__main__":
    main()
