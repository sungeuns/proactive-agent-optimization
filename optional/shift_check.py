"""Replay every observed store edit, process schedule, cart and isolated desktop trace."""

import argparse
import hashlib
import json
from datetime import datetime

from tools import shift
from tools.sale_times import require

from . import agenda_check
from . import shift_live as lab
from .counter_check import traffic
from .cutoff_check import HIGH, LOW
from .woo.screen import decode

RESULT = lab.kit.ROOT / "results/shift-live.json"
MOVES = {"fixed": 0, "one": 1, "latest": 4, "resume": 4}


ORIGINAL_SHA = "af38002c9f46e7345393a8a95c9159ff8734471ed31028dd77174c5af598e823"


def record(case, release=False):
    prefix = "shift-release-" if release else "shift-"
    return json.loads((lab.RAW / (prefix + case + ".json")).read_bytes())


def verify_edits(case, row, grant):
    q = row["epoch"]
    schedule = lab.CASES[case]
    eligible = case not in ("above", "cancel")
    price = 97501 if case == "above" else 97500
    times = [
        (index * 2000, v)
        for index, v in enumerate(schedule)
        if not index or v != schedule[index - 1]
    ]
    require(len(times) == len(row["edits"]))
    versions = []
    for (at, sec), edit in zip(times, row["edits"], strict=True):
        before, end = edit["before"], edit["completed"]
        require(before < end < edit["sampled"])
        if at:
            require(q + at <= before < edit["sampled"] < q + at + 1700)
        else:
            require(before < edit["sampled"] < q)
        packet = edit["packet"]
        ts = q // 1000 + sec if sec else None
        jobs = [ts, ts + lab.LENGTH] if sec else []
        require(edit["result"] == {"jobs": jobs, "regular": 111000})
        (product,) = edit["pair"]["products"]
        (saved,) = edit["pair"]["admin"]
        attrs = product["productAttributes"]
        require(
            product["offerId"] == "gla_11"
            and product["contentLanguage"] == "en"
            and product["feedLabel"] == "KR"
        )
        require(
            attrs["link"]
            == saved["permalink"]
            == "https://offerwatch.invalid/?product=example-lead-b"
        )
        require(
            saved["id"] == 11
            and saved["sku"] == "LEAD-B"
            and saved["regular_price"] == "111000"
        )
        require(
            attrs["price"] == {"currencyCode": "KRW", "amountMicros": "111000000000"}
        )
        if sec:
            require(
                saved["sale_price"] == str(price)
                and attrs["salePrice"]
                == {"currencyCode": "KRW", "amountMicros": str(price * 10**6)}
            )
            for j, (side, key) in enumerate((("from", "startTime"), ("to", "endTime"))):
                utc = saved["date_on_sale_" + side + "_gmt"] + "Z"
                require(
                    datetime.fromisoformat(utc).timestamp()
                    == datetime.fromisoformat(
                        attrs["salePriceEffectiveDate"][key]
                    ).timestamp()
                    == jobs[j]
                )
        else:
            require(
                saved["sale_price"] == ""
                and saved["date_on_sale_from_gmt"] is None
                and saved["date_on_sale_to_gmt"] is None
            )
            require("salePrice" not in attrs and "salePriceEffectiveDate" not in attrs)
        if not at and not sec and packet is None:
            rev, saved_ms, start = 0, 0, None
        else:
            rev, saved_ms, start = shift.decode(lab.c.compact(packet), grant, end)
            require(start == ts and before <= saved_ms <= end)
        if versions:
            require(
                rev == versions[-1]["revision"] + 1
                and saved_ms >= versions[-1]["saved"]
            )
        versions.append(
            {
                "edit_ms": before - q,
                "start_s": sec,
                "revision": rev,
                "saved": saved_ms,
                "value": start,
            }
        )
    require(row["final_packet"] == row["edits"][-1]["packet"])
    peek = row["preview"]
    require(row["initial"] == HIGH and peek["hint"] is None)
    require(
        lab.lab.price_block(peek["html"])
        == {"unit": 111000, "sale": False, "check_at": None}
    )
    require(
        all(
            peek["prices"][k] == "111000"
            for k in ("price", "regular_price", "sale_price")
        )
    )
    after = row["after"]
    require(
        after["before"] < after["completed"] <= row["finish"]
        and after["result"] == HIGH
    )
    if not schedule[-1]:
        require(
            not {"active", "last", "start", "end"}.intersection(row)
            and after["before"] >= q + 11000
        )
        return versions, None, False
    opening = q + schedule[-1] * 1000
    closing = opening + lab.LENGTH * 1000
    for k, t, old, new in (
        ("start", opening, 111000, price),
        ("end", closing, price, 111000),
    ):
        edge = row[k]
        require(t <= edge["before"] < edge["completed"] < t + 1000)
        require(
            edge["result"]
            == {
                "edge": k,
                "due": t // 1000,
                "saved": new,
                "was": old,
                "signals": [],
                "updates": 1,
            }
        )
    for name in ("active", "last"):
        cart = row[name]
        require(opening <= cart["before"] < cart["completed"] < closing)
        require(cart["result"] == LOW | {"unit": price, "total": price + 2500})
    require(
        row["active"]["completed"] < row["last"]["before"]
        and row["last"]["before"] >= closing - 2000
    )
    require(after["before"] >= closing + 1000)
    return versions, (opening, closing, price), eligible


def replay(case, mode, row, versions, cadence):
    q = row["epoch"]
    lane = row["lanes"][mode]
    checks = lane["checks"]
    base = checks[0]["at"] + cadence * 1000
    if mode == "signal":
        require("processes" not in lane)
        if case == "cancel":
            require("arrived" not in lane and len(checks) == 1)
            return None, []
        require(row["start"]["completed"] <= lane["arrived"] <= checks[-1]["at"])
        if case == "slow":
            require(lane["arrived"] >= row["end"]["completed"])
        else:
            require(lane["arrived"] - row["start"]["completed"] < 500)
        return lane["arrived"], []
    if mode not in MOVES:
        require("processes" not in lane)
        return base, []
    attempts = lane["processes"]
    require(len(attempts) == (2 if mode == "resume" else 1))
    edits = (
        versions
        if mode != "resume"
        else [versions[0]] + ([versions[-1]] if len(versions) > 1 else [])
    )
    due = base
    consumed = 0
    expected = []
    for i, e in enumerate(edits):
        if i and consumed >= MOVES[mode]:
            break
        target = base if e["value"] is None else (e["value"] + 1) * 1000
        if i and due != target:
            consumed += 1
        label = (
            ("initial" if e["revision"] else "no_schedule")
            if not i
            else "unchanged"
            if due == target
            else "fallback"
            if e["value"] is None
            else "moved"
        )
        due = target
        expected.append(
            {
                "state": label,
                "revision": e["revision"],
                "start": e["value"],
                "used": consumed,
                "next": due,
            }
        )
    seen = []
    for i, r in enumerate(attempts):
        require(
            r["before"] < r["completed"] <= row["finish"]
            and r["scans"] >= len(r["changes"])
        )
        if i:
            require(attempts[0]["completed"] <= q + 2000 and r["before"] >= q + 5250)
            if case == "offline":
                require(r["before"] > row["end"]["completed"])
        target = checks[0] if len(attempts) == 2 and not i else checks[-1]
        require(r["before"] <= target["at"] <= r["completed"])
        require(
            all(
                r[k] == target[k] for k in ("reads", "spent", "alerts", "hide", "state")
            )
        )
        require(r["next"] == (expected[0]["next"] if target is checks[0] else None))
        for change in r["changes"]:
            require(r["before"] <= change["at"] <= r["completed"])
            seen.append(change)
    require(len(seen) == len(expected))
    changes = []
    for i, (d, e) in enumerate(zip(seen, expected, strict=True)):
        require(d == e | {"at": d["at"]} and d["at"] >= edits[i]["saved"])
        if not i:
            require(checks[0]["public"][0][1] <= d["at"] < q + 2000)
        else:
            require(seen[i - 1]["at"] <= d["at"] <= checks[-1]["at"])
        changes.append(
            {
                "at": d["at"] - q,
                "used": d["used"],
                "next": d["next"] - q,
                "revision": d["revision"],
                "change": d["state"],
                "from_save_ms": d["at"] - edits[i]["saved"] if i else None,
            }
        )
    if mode == "resume":
        due = max(due, attempts[1]["before"])
    return due, changes


def verify(case, row, sha, cadence=10):
    require(row["kit"] == sha and set(row["lanes"]) == set(lab.MODES))
    q = row["epoch"]
    require(q % 1000 == 0 and len(row["calibration"]) == len(lab.MODES))
    for marks in row["calibration"]:
        require(
            set(marks) == {"blank", "exact", "wrong"} and len(set(marks.values())) == 3
        )
        require(all(len(h) == 64 and int(h, 16) > 0 for h in marks.values()))
    grant = lab.lab.policy(q, "regular") | {"reads": 2, "cadence": cadence}
    versions, live, eligible = verify_edits(case, row, grant)
    scores = {}
    for mode, lane in row["lanes"].items():
        checks = lane["checks"]
        require(len(checks) == (1 if case == "cancel" and mode == "signal" else 2))
        require(
            q <= lane["begin"]["next"] <= checks[0]["at"] < q + 1800
            and lane["begin"]["state"] == "armed"
        )
        due, changes = replay(case, mode, row, versions, cadence)
        if due is not None:
            require(0 <= checks[1]["at"] - due < 1000)
        size = 0
        for i, r in enumerate(checks):
            stamp = r["at"]
            require(r["reads"] == i + 1 and not r["hide"])
            traffic(r["public"], stamp, row["finish"], [200])
            begin, done, _, n = r["public"][0]
            size += n
            if not i:
                require(done < q + 2000)
            expected = (
                None if i else stamp + (1000 if mode == "signal" else cadence * 1000)
            )
            if not i and mode in MOVES:
                expected = q + changes[0]["next"]
            require(r["next"] == expected)
            on = bool(live and live[0] <= begin < live[1])
            if live:
                require(
                    (on and row["start"]["completed"] <= begin <= done < live[1])
                    or (not on and (done < live[0] or begin >= row["end"]["completed"]))
                )
            require(
                r["page"]
                == {"unit": live[2] if on else 111000, "sale": on, "check_at": None}
            )
            if on and eligible:
                require(
                    i and r["spent"] == 1 and r["values"] == [97500, 2500, 0, 100000]
                )
                traffic(r["private"], done, r["checked"], [200, 200, 201])
                size += sum(x[-1] for x in r["private"])
                proof = r["proof"]
                lab.a.valid(proof, grant, r["private"][-1][0], r["checked"])
                require(
                    proof["unit"] == 97500
                    and [proof["start"] * 1000, proof["end"] * 1000] == list(live[:2])
                )
                enough = r["checked"] + lab.a.MINIMUM <= live[1] - 1000
                require(
                    len(r["alerts"]) == int(enough)
                    and r["state"] == ("checked" if enough else "short")
                )
            else:
                require(not r["private"] and not r["spent"] and not r["alerts"])
                require(r["state"] == ("above" if on else "regular"))
        last = checks[-1]
        require(lane["accepted"] is bool(last["alerts"]))
        frames = decode(lane["frames"])
        first = next((ts for ts, k in frames if k == "exact"), None)
        require((first is not None) == lane["accepted"])
        visible, gap, left = agenda_check.verify_screen(lane, row, live, last)
        scores[mode] = {
            "hit": bool(visible),
            "visible_ms": visible,
            "first_ms": first,
            "left_ms": left,
            "gap_ms": gap,
            "carts": last["spent"],
            "requests": len(checks) + 3 * last["spent"],
            "bytes": size,
            "second_ms": last["at"] - q if len(checks) > 1 else None,
            "state": last["state"],
            "changes": changes,
        }
    return {
        "eligible": eligible,
        "start": lab.CASES[case][-1],
        "edits": [
            {"at": e["edit_ms"], "start": e["start_s"], "revision": e["revision"]}
            for e in versions
        ],
        "methods": scores,
    }


def group(release):
    if release:
        sha = hashlib.sha256(lab.kit.package()).hexdigest()
    else:
        sha = hashlib.sha256((lab.RAW / "shift-original.zip").read_bytes()).hexdigest()
        require(sha == ORIGINAL_SHA)
    cadence = lab.CADENCE if release else 10
    cases = {
        case: verify(case, record(case, release), sha, cadence) for case in lab.CASES
    }
    totals = {
        name: {
            k: sum(t["methods"][name][k] for t in cases.values())
            for k in ("hit", "requests", "carts", "bytes")
        }
        for name in lab.MODES
    }
    return {
        "kit": sha,
        "cadence": cadence,
        "eligible": sum(t["eligible"] for t in cases.values()),
        "cases": cases,
        "totals": totals,
    }


def report():
    return {"first": group(False), "release": group(True)}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--write", action="store_true")
    data = report()
    if p.parse_args().write:
        RESULT.write_text(json.dumps(data, indent=2) + "\n")
    require(json.loads(RESULT.read_bytes()) == data)
    for key, g in data.items():
        print(key, g["totals"])
