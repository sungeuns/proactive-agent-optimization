"""Observe post-resume Woo cart decisions on private, calibrated Dunst screens."""

import argparse
import json
import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

from pilot.display import grade

from .native_display import PANEL, ROOT, desktop, ms, must
from .native_trials import check_drift, observe
from .receipt_deadline import queue
from .return_native_agent import ARMS, LEAD, epoch, now
from .woo.runtime import store
from .woo.screen import decode, encode

REPORT = ROOT / "results/return-native.json"
CASES = (
    "unchanged",
    "extension",
    "shortened",
    "cancel",
    "ended",
    "relist",
    "retag",
    "reused",
    "revoked",
    "consent",
    "freight",
    "empty",
    "paused",
    "withdraw",
)
ZONES = ("UTC", "Asia/Seoul")
ORIGINAL = "lamp-dec"
HIDDEN = ("paused", "withdraw")
SKU = "WINDOW-1"
PREFIX = "return_"
WORKER = [sys.executable, "-B", "-m", "optional.return_native_agent"]


def command(db, op, arg=None):
    data = subprocess.check_output(
        [*WORKER, str(db), op], input=json.dumps(arg).encode(), cwd=ROOT, timeout=8
    )
    return json.loads(data)


def fetch(ask, key, tag, token):
    row = ask("cart_window", op="read", allowed={key: tag}, check=token)
    line = row.get("window")
    if line:
        must(line["check"] == token, "Mismatched cart request")
        must(
            [epoch(d) for d in row["public"]] == [line["from"], line["until"]],
            "Inconsistent current times",
        )
    return row


def scrub(row):
    if row.get("window"):
        row["window"]["check"] = "0" * 32
    return row


def wake(db, ask, key, tag):
    started = now()
    with subprocess.Popen(
        [*WORKER, str(db), "wake"],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as agent:
        try:
            ready = json.loads(agent.stdout.readline())
            token = ready.pop("check")
            row = fetch(ask, key, tag, token)
            data, _ = agent.communicate(json.dumps(row).encode() + b"\n", timeout=8)
            must(agent.returncode == 0, "Worker failed")
        finally:
            if agent.poll() is None:
                agent.kill()
                agent.wait()
    return {
        "started_ms": started,
        **ready,
        "row": scrub(row),
        **json.loads(data),
        "exited_ms": now(),
    }


def edit(ask, key, mode, start, end, tag=ORIGINAL):
    saved = ask(
        "cart_window", op="edit", allowed={key: tag}, mode=mode, start=start, stop=end
    )
    must(saved["id"] == key, "Wrong synthetic item")
    return now()


def prepare(ask, key, case, db):
    base = now() // 1000
    start = base - 600
    initial = base + (
        4 if case in ("extension", "ended") else 66 if case == "paused" else 120
    )
    edit(ask, key, "cancel", start, initial)
    edit(ask, key, "unchanged", start, initial)
    row = scrub(fetch(ask, key, ORIGINAL, secrets.token_hex(16)))
    line = row["window"]
    must(
        line["until"] == initial
        and line["from"] == start
        and line["campaign"] == ORIGINAL
        and row["quote"]["total"] == 100000,
        "Invalid starting campaign",
    )
    watch = {
        "permission": "guest-1",
        "sku": SKU,
        "id": key,
        "start": start,
        "campaign": ORIGINAL,
        "instance": line["instance"],
        "active": True,
        "expires": base + (30 if case == "consent" else 300),
        "lead": LEAD,
        "budget": 100000,
    }
    grant = {"watch": watch, "public": row["public"]}
    setup = command(db, "prepare", grant)
    setup["exited_ms"] = now()
    must(setup["exited_ms"] < initial * 1000, "Baseline too late")
    setup["row"] = row
    tag = "lamp-jan" if case == "retag" else ORIGINAL
    end = {"extension": base + 120, "shortened": base + 30}.get(case, initial)
    if case in ("relist", "retag", "reused"):
        edit(ask, key, "cancel", start, end)
        cancelled = fetch(ask, key, ORIGINAL, secrets.token_hex(16))
        must(
            not cancelled.get("window") and cancelled["quote"]["total"] == 150000,
            "Unconfirmed cancellation",
        )
        setup["break_total"] = cancelled["quote"]["total"]
    changed = edit(ask, key, case, base - 300 if case == "relist" else start, end, tag)
    if case == "extension":
        must(changed < initial * 1000, "Extended too late")
    revoked = None
    if case == "revoked":
        revoked = command(db, "revoke")["revoked_ms"]
    if case in ("ended", "extension"):
        time.sleep(max(0, initial + 1 - time.time()))
    return {
        "case": case,
        "base": base,
        "setup": setup,
        "watch": watch,
        "changed_ms": changed,
        "revoke_ms": revoked,
        "tag": tag,
        "stop": end,
    }


def close_deadline(grant, response):
    """Local guard can read only consent and the verified quote, never the release plan."""
    return (
        min(grant["expires"], response["window"]["until"]) - grant["lead"]
    ) * 1000 - 200


def display(screens, db, record, ask):
    case = record["case"]
    item = record["first"]
    wall, steady = now(), ms()
    for screen in screens.values():
        must(
            screen.state() == "blank" and queue(screen) == [0, 0],
            "Unexpected initial pixels",
        )
        if case in HIDDEN:
            screen.pause(True)
    zero = now() + 45
    release = {
        "paused": (record["stop"] - LEAD) * 1000 + 240 - zero,
        "withdraw": 600,
    }.get(case)
    if case == "paused":
        must(release > 550, "Not enough time to test a queued message")
    end = (release or 0) + 920
    log = {a: {"sent": None, "closed": None} for a in screens}
    series = [[] for _ in screens]
    refs = {}
    started = resumed = retry = revoking = None
    close_by = (
        close_deadline(record["watch"], item["row"])
        if item["decisions"]["guard"] == "candidate"
        else None
    )

    # D-Bus calls can block while resuming five servers. Copy the private frames
    # independently so those calls cannot leave an unexplained sampling gap.
    def capture():
        while now() - zero < end + 130:
            observe(screens.values(), series, zero)
            time.sleep(0.013)

    with ThreadPoolExecutor(max_workers=3) as pool:
        observer = pool.submit(capture)
        while now() - zero < end + 130:
            t = now() - zero
            if started is None and t >= 35:
                started = t
                for arm, s in screens.items():
                    if item["decisions"][arm] == "candidate":
                        must(
                            item["row"]["quote"]["total"] == 100000,
                            "Wrong notification amount",
                        )
                        log[arm]["sent"] = now() - zero
                        refs[arm] = s.send(PREFIX + "exact", timeout=430)
                        log[arm]["accepted"] = now() - zero
                if case != "withdraw":
                    retry = pool.submit(
                        wake, db, ask, record["watch"]["id"], record["tag"]
                    )
            if case == "withdraw" and revoking is None and t >= 120:
                revoking = pool.submit(command, db, "revoke")
            if (
                case == "withdraw"
                and revoking is not None
                and revoking.done()
                and record["revoke_ms"] is None
            ):
                record["revoke_ms"] = revoking.result()["revoked_ms"]
                retry = pool.submit(wake, db, ask, record["watch"]["id"], record["tag"])
            close_due = (close_by is not None and now() >= close_by) or record[
                "revoke_ms"
            ] is not None
            if close_due and "guard" in refs and log["guard"]["closed"] is None:
                screens["guard"].close(refs["guard"])
                log["guard"]["closed"] = now() - zero
            if release is not None and resumed is None and t >= release:
                for s in screens.values():
                    s.pause(False)
                resumed = now() - zero
            time.sleep(0.013)
        must(retry is not None, "No second wake")
        record["second"] = retry.result()
        observer.result()
    check_drift(wall, steady)
    for (arm, s), trace in zip(screens.items(), series, strict=True):
        must(s.state() == "blank" and queue(s) == [0, 0], "Display did not finish")
        log[arm]["trace"] = encode(trace)
    return {
        "zero_ms": zero,
        "end": end,
        "resumed": resumed,
        "arms": log,
        "close_by_ms": close_by,
    }


def trial(ask, screens, zone):
    key = ask("seed", items=[{"sku": SKU, "price": 100000, "regular": 150000}])["ids"][
        SKU
    ]
    must(ask("cart_window", op="install")["activated"], "Plugin unavailable")
    result = {}
    for i, case in enumerate(CASES):
        with TemporaryDirectory(prefix="ow-return-", dir="/tmp") as folder:
            db = Path(folder) / "watch.sqlite"
            r = prepare(ask, key, case, db)
            r["first"] = wake(db, ask, key, r["tag"])
            index = (i + (2 if zone == "UTC" else 0)) % len(screens)
            lanes = {a: screens[(j + index) % len(screens)] for j, a in enumerate(ARMS)}
            if i % 2:
                lanes = dict(reversed(list(lanes.items())))
            r["display"] = display(lanes, db, r, ask)
            result[case] = r
            print(zone, case, r["first"]["decisions"], flush=True)
    return {
        "cases": result,
        "orders": ask("orders")["count"],
        "versions": ask("versions"),
    }


def measure():
    PANEL[PREFIX + "exact"] = (
        "OfferWatch   /   WINDOW-1",
        "행사 상품  ·  배송비 포함 100,000원",
    )
    PANEL[PREFIX + "wrong"] = (
        "OfferWatch   /   WINDOW-1",
        "행사 상품  ·  배송비 포함 100,001원",
    )
    with ExitStack() as stack:
        screens = [stack.enter_context(desktop()) for _ in ARMS]
        for s in screens:
            s.calibrate(prefix=PREFIX)
        stores = {}
        for zone in ZONES:
            with store(zone=zone, bytecode=True, window=True) as ask:
                stores[zone] = trial(ask, screens, zone)
        return {"pixels": [s.templates for s in screens], "stores": stores}


def verify_record(r):
    from .return_native_agent import decide

    case, grant, setup = r["case"], r["watch"], r["setup"]
    original = setup["row"]
    initial = original["window"]
    must(
        original["quote"]["total"] == 100000
        and grant["sku"] == SKU
        and grant["lead"] == LEAD
        and grant["budget"] == 100000
        and grant["campaign"] == ORIGINAL
        and grant["expires"] == r["base"] + (30 if case == "consent" else 300)
        and [epoch(t) for t in original["public"]] == [grant["start"], initial["until"]]
        and grant["instance"] == initial["instance"],
        "Wrong enrollment",
    )
    must(
        setup["saved_ms"]
        <= setup["exited_ms"]
        <= r["changed_ms"]
        <= r["first"]["started_ms"]
        and r["first"]["exited_ms"]
        < r["display"]["zero_ms"]
        < r["second"]["started_ms"],
        "Wake order invalid",
    )
    must(
        (r["revoke_ms"] is not None) == (case in ("withdraw", "revoked")),
        "Missing withdrawal evidence",
    )
    if case == "revoked":
        must(r["revoke_ms"] < r["first"]["ready_ms"], "Expected withdrawal before read")
    if case == "withdraw":
        must(
            r["first"]["exited_ms"] < r["revoke_ms"] <= r["second"]["started_ms"],
            "Wrong withdrawal order",
        )
    if case in ("extension", "ended"):
        must(
            r["first"]["started_ms"] > initial["until"] * 1000,
            "Expected a wake after old end",
        )
    if case == "extension":
        must(r["changed_ms"] < initial["until"] * 1000, "Late edit")
    if case in ("reused", "relist", "retag"):
        must(setup["break_total"] == 150000, "Expected separately saved cancellation")
    for phase in ("first", "second"):
        wake = r[phase]
        row = wake["row"]
        must(set(wake["decisions"]) == set(ARMS), "Incomplete decisions")
        must(
            wake["started_ms"]
            <= wake["ready_ms"]
            <= wake["received_ms"]
            <= wake["decided_ms"]
            <= wake["exited_ms"]
            and wake["ready_ms"] // 1000
            <= row["request"]
            <= row["arrival"]
            <= wake["received_ms"] // 1000,
            "Timing mismatch",
        )
        must(
            wake["active"]
            == (case != "revoked" and not (phase == "second" and case == "withdraw")),
            "Consent mismatch",
        )
        if case == "empty":
            must(
                row["quote"]["status"] == "unavailable", "Missing out of stock control"
            )
        else:
            expected = {"freight": 114000, "cancel": 150000, "ended": 150000}.get(
                case, 100000
            )
            must(
                row["quote"]["total"] == expected
                and row["quote"]["sku"] == SKU
                and row["line_id"] == grant["id"]
                and row["quote"]["currency"] == "KRW",
                "Unexpected fresh total",
            )
        if case in ("empty", "cancel", "ended"):
            must(not row.get("window"), "Unavailable offer exposed")
            if case == "ended":
                must(r["stop"] == initial["until"], "Changed expiration")
        else:
            line = row["window"]
            must(
                [epoch(t) for t in row["public"]] == [line["from"], line["until"]]
                and line["until"] == r["stop"]
                and line["campaign"] == r["tag"]
                and (line["instance"] != initial["instance"])
                == (case in ("relist", "retag", "reused")),
                "Mismatched conditions",
            )
        local = {
            "public": original["public"],
            "watch": grant | {"active": wake["active"], "expected": "0" * 32},
        }
        for arm in ARMS:
            expected = decide(arm, local, row, wake["received_ms"] // 1000)
            if (
                phase == "second"
                and expected == "candidate"
                and r["first"]["decisions"][arm] == "candidate"
            ):
                expected = "duplicate"
            must(wake["decisions"][arm] == expected, "Judgment is not reproducible")
    must(set(r["display"]["arms"]) == set(ARMS), "Incomplete lanes")
    if "close_by_ms" in r["display"]:
        expected_due = (
            close_deadline(grant, r["first"]["row"])
            if r["first"]["decisions"]["guard"] == "candidate"
            else None
        )
        must(r["display"]["close_by_ms"] == expected_due, "Unverified close clock")


def grade_lane(r, arm):
    screen = r["display"]
    lane = screen["arms"][arm]
    zero = screen["zero_ms"]
    trace = decode(lane["trace"])
    proof = grade(samples=trace, start=0, end=screen["end"], max_gap=100)
    brackets = proof["brackets"]
    submitted = lane["sent"] is not None
    must(
        submitted == (r["first"]["decisions"][arm] == "candidate"),
        "Unknown display request",
    )
    seen = brackets[0]["by"] + zero if brackets else None
    revoked = r["revoke_ms"]
    eligible_case = r["case"] in ("unchanged", "extension")
    remaining = (
        None if seen is None else min(r["stop"], r["watch"]["expires"]) * 1000 - seen
    )
    first_after = brackets[0]["after"] if brackets else None
    margin_at = (min(r["stop"], r["watch"]["expires"]) - LEAD) * 1000
    straddled = first_after is not None and (
        first_after + zero < margin_at < seen
        or (revoked is not None and first_after + zero < revoked <= seen)
    )
    if not proof["coverage"] or "ambiguous" in proof["flags"] or straddled:
        outcome = "uncertain"
    elif len(brackets) > 1:
        outcome = "duplicate"
    elif seen is None:
        outcome = "miss" if eligible_case else "quiet"
    elif (
        not submitted or proof["flags"] or r["first"]["row"]["quote"]["total"] != 100000
    ):
        outcome = "wrong"
    elif revoked is not None and seen >= revoked:
        outcome = "revoked"
    elif r["case"] in ("relist", "retag", "reused"):
        outcome = "other_campaign"
    elif r["case"] in ("ended", "cancel"):
        outcome = "ended"
    elif remaining < LEAD * 1000:
        outcome = "late"
    else:
        outcome = "timely"
    return {
        "outcome": outcome,
        "visible": bool(brackets),
        "episodes": len(brackets),
        "submitted": submitted,
        "closed": lane["closed"] is not None,
        "first_ms": seen,
        "remaining_ms": remaining,
        "wake_to_pixels_ms": seen - r["first"]["started_ms"] if seen else None,
        "request_to_pixels_ms": seen - zero - lane["sent"]
        if seen and submitted
        else None,
        "max_gap_ms": max(b[0] - a[0] for a, b in pairwise(trace)),
        "samples": len(trace),
        "flags": proof["flags"],
    }


def summarize(report):
    from collections import Counter

    must(set(report["stores"]) == set(ZONES), "Invalid store pair")
    must(
        len(report["pixels"]) == len(ARMS)
        and all(
            set(x.values()) == {"exact", "wrong", "blank"} and len(x) == 3
            for x in report["pixels"]
        ),
        "Missing calibration",
    )
    cases = []
    for zone, shop in report["stores"].items():
        must(
            set(shop["cases"]) == set(CASES)
            and not shop["orders"]
            and shop["versions"]["timezone"] == zone,
            "Incomplete trials",
        )
        for key, r in shop["cases"].items():
            must(r["case"] == key, "Wrong scenario")
            verify_record(r)
            cases.append(r)
    result = {}
    for arm in ARMS:
        scores = [grade_lane(r, arm) for r in cases]
        result[arm] = {
            "submitted": sum(s["submitted"] for s in scores),
            "visible": sum(s["visible"] for s in scores),
            "closed": sum(s["closed"] for s in scores),
            "second_suppressed": sum(
                r["second"]["decisions"][arm] == "duplicate" for r in cases
            ),
            "second_candidates": sum(
                r["second"]["decisions"][arm] == "candidate" for r in cases
            ),
            "outcomes": dict(Counter(s["outcome"] for s in scores)),
            "samples": sum(s["samples"] for s in scores),
            "max_gap_ms": max(s["max_gap_ms"] for s in scores),
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    data = measure() if args.measure else json.loads(REPORT.read_bytes())
    summary = summarize(data)
    if args.measure:
        data["summary"] = summary
        REPORT.write_text(
            json.dumps(data, separators=(",", ":")) + "\n", encoding="utf8"
        )
    else:
        must(summary == data["summary"], "Report changed")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
