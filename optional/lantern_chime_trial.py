"""Independently replay revisions and exact HTML, cart and display evidence."""

import argparse
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone

from . import lantern_chime_pull as pull
from . import lantern_chime_reader as readers
from . import lantern_chime_wire as wire
from . import lantern_forecast_run as lab
from .lantern_chime_run import CASES, MODES, need, sources
from .lantern_forecast_trial import arm, canonical, cart, exact, summary

FILE = lab.ROOT / "results/measured/lantern-chime.json"
PIN = "def37b2e6da2c68f2043b985f714066b39565166ba20d5221650bf5aa51d8c41"
MAIN = list(CASES)[:7]
PULL = list(pull.CASES)[:7]
SECOND = FILE.with_name("lantern-chime-pull.json")
SECOND_PIN = "1f650f837212c79c05855886296c03c104896c4f4fcfd415b8be3934d2d81482"
FAULTS = list(CASES)[7:14]
GUARDS = list(CASES)[14:]


def load(again=False):
    raw = (SECOND if again else FILE).read_bytes()
    exact(lab.digest(raw), SECOND_PIN if again else PIN)
    evidence = json.loads(raw)
    need(canonical(evidence) == raw)
    return evidence


def check_payload(data, seq, changed, when, cancelled):
    def iso(ms):
        return datetime.fromtimestamp(ms // 1000, timezone.utc).strftime(
            "%Y%m%dT%H%M%SZ"
        )

    def ko(ms):
        return datetime.fromtimestamp(ms // 1000 + 32400, timezone.utc).strftime(
            "%Y년 %m월 %d일 %H시 %M분 %S초"
        )

    status = "취소" if cancelled else "예정"
    state = "CANCELLED" if cancelled else "CONFIRMED"
    uid = "ow-LEAD-B@shop.invalid"
    exact(
        data,
        {
            "html": f"<p>일정 {uid} · 제{seq}판 · 한국 시각 · 수정 {ko(changed)} · 가격 확인 {ko(when)} · {status}</p>",
            "ical": f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//OfferWatch//Chime 1//EN\r\nBEGIN:VEVENT\r\nUID:{uid}\r\nSEQUENCE:{seq}\r\nDTSTAMP:{iso(changed)}\r\nDTSTART:{iso(when)}\r\nSTATUS:{state}\r\nSUMMARY:Check price\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n",
        },
    )


def metadata(r, packets, before, todo, scores, last):
    zero = r["epoch"]
    while packets and packets[0][4]["kind"] != "product":
        k, target, start, finish, obs, nxt = packets.pop(0)
        offset, fmt = pull.ARMS[k]
        need(fmt in ("html", "ical") and todo.pop(k) == target == zero + offset)
        need(
            last <= start <= finish <= before
            and start >= target
            and target <= min(todo.values(), default=target)
        )
        source = r["registered"]
        check = r["initial"][1]["jobs"][0]
        for save, hook, body in r["edits"]:
            need(finish < save[0] or start >= hook[2])
            if start >= hook[2]:
                source = body
                check = hook[1]["check"]
        exact(obs, wire.receipt(fmt, source[fmt].encode()))
        exact(nxt, max(finish, check * 1000 + 500) if check else None)
        score = scores[k]
        exact(score["checks"], [None])
        score["checks"].append(offset)
        if nxt:
            todo[k] = nxt
        last = finish
    return last


def verify(data):
    again = data["writer"] == "chime-pull"
    exact(data["writer"], "chime-pull" if again else "chime")
    exact(data["sources"], pull.sources() if again else sources())
    cases = pull.CASES if again else CASES
    exact(data["orders"], {"count": 0})
    exact(data["upstream"], lab.lab.UPSTREAM)
    exact(
        data["lock"], "545e0b471901f5f6838fd885e798b54ea930967340a2ae56775d269ef8be4a59"
    )
    exact(
        data["pricebuddy"],
        {"arms": list(MODES), "cache": 720, "laravel": "13.47.0", "php": "8.5.4"},
    )
    exact(
        data["store"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    exact(data["servers"], ["1.12.2 (2025-03-05)"] * 6)
    for key in MODES:
        exact(sorted(data["templates"][key].values()), ["blank", "exact", "wrong"])
    totals = dict.fromkeys(MODES, 0)
    output = {}
    previous = 0
    for i, (case, r) in enumerate(zip(cases, data["cases"], strict=True)):
        announced, edits = cases[case]
        actual = edits[-1][1] if edits else announced
        exact(r["case"], case)
        zero = r["epoch"]
        need(
            previous
            <= r["initial"][0]
            <= r["initial"][2]
            <= r["prior"][0]
            <= r["prior"][2]
            < zero
            and zero % 1000 == 0
        )
        sale = 97501 if case == "over" else 97500
        initial = zero + announced * 1000
        opening = zero + actual * 1000 if actual else None
        closing = opening + 3000 if opening else None

        def scheduled(t):
            return {"jobs": [t // 1000, t // 1000 + 3] if t else [], "regular": 111000}

        exact(r["initial"][1], scheduled(initial))
        cart(r["prior"], 111000)
        cart(r["after"], 111000)
        previous = r["after"][2]

        notices = {}
        events = []
        prior = initial
        t0 = zero
        for j, ((ms, t), (save, hook, body)) in enumerate(
            zip(edits, r["edits"], strict=True), 1
        ):
            stamp = hook[1]["at"]
            expected_time = zero + t * 1000 if t else None
            exact(save[1], scheduled(expected_time))
            exact(
                hook[1],
                {
                    "at": stamp,
                    "sku": "LEAD-B",
                    "updates": 1,
                    "check": expected_time // 1000 if t else None,
                },
            )
            need(
                max(t0, ms + zero)
                <= save[0]
                <= stamp
                <= save[2]
                <= hook[0]
                <= hook[2]
                < (expected_time or initial)
            )
            t0 = hook[2]
            check_payload(body, j, stamp, expected_time or prior, t is None)
            notices[j] = expected_time
            prior = expected_time
            if (
                case in ("lose_two", "lose_four")
                or (j == 2 and case in ("lose_return", "lose_last"))
                or (j == 1 and case == "lose_first")
            ):
                continue
            at = (
                zero + 3100
                if case == "reverse" and j == 1
                else t0 + 2300
                if case == "delay"
                else t0
            )
            events.extend([(at, j)] * (3 if case == "copies" else 1))
        if case == "revoke":
            need(zero + 300 <= r["revoked"] < zero + 1500)
        if actual:
            for step, when, price, was in (
                ("start", opening, sale, 111000),
                ("end", closing, 111000, sale),
            ):
                a, x, b = r[step]
                need(when <= a <= b < when + 1000)
                exact(
                    [x[k] for k in ("edge", "due", "saved", "was")],
                    [step, when // 1000, price, was],
                )
            exact(
                r["start"][1]["signals"],
                [{"sku": "LEAD-B", "product": 11, "read": opening // 1000}],
            )
            exact(r["end"][1]["signals"], [])
            cart(r["active"], sale)
            need(r["start"][2] <= r["active"][0] <= r["active"][2] < closing)
            need(r["end"][2] <= r["boundary"][0] <= r["boundary"][2] < r["after"][0])
            need(r["after"][0] >= closing + 1150)
            price = r["boundary"][1]["unit"]
            need(price in (sale, 111000))
            cart(r["boundary"], price)
        else:
            need(not {"start", "end", "active", "boundary"}.intersection(r))

        packets = []
        if again:
            check_payload(r["registered"], 0, r["initial"][2], initial, False)
            need("arrivals" not in r)
            packets = list(r["wire"])
            events = []
        seen = zero
        for (at, j), (due_at, receive, seq) in zip(
            sorted(events), r.get("arrivals", []), strict=True
        ):
            exact([due_at, seq], [at, j])
            need(max(at, seen) <= receive <= r["after"][0])
            seen = receive
        order = MODES[i % 6 :] + MODES[: i % 6]
        scores = {
            k: {
                "state": "revoked" if case == "revoke" else "quiet",
                "checks": [],
                "db": 0,
                "ok": 0,
            }
            for k in order
        }
        todo = {k: 0 for k in order}
        last = r["prior"][2]
        pending = list(r.get("arrivals", []))
        seen_seq = {}

        def transport(
            before,
            pending=pending,
            todo=todo,
            seen_seq=seen_seq,
            scores=scores,
            notices=notices,
            zero=zero,
        ):
            while pending and pending[0][1] <= before:
                _, when, j = pending.pop(0)
                for key in list(todo):
                    if key == "plain":
                        continue
                    first = len(scores[key]["checks"]) == 1
                    if key == "early":
                        if first:
                            todo[key] = min(todo[key], when)
                        continue
                    prior_rev = seen_seq.get(key, 0)
                    if j == prior_rev or (key != "time" and j < prior_rev):
                        continue
                    seen_seq[key] = j
                    if notices[j] is None:
                        del todo[key]
                    else:
                        nxt = notices[j] + 500
                        if key == "refresh" and first:
                            nxt = min(nxt, zero + 4500)
                        todo[key] = max(when, nxt)

        for b in r["reads"]:
            a, page, f = b["page"]
            target = b["target"]

            transport(a)
            if again:
                last = metadata(r, packets, a, todo, scores, last)
            need(last <= a <= f and target == min(todo.values()) and target <= a)
            need(target or f < zero)
            shown = initial
            for (_, t), (save, hook, _) in zip(edits, r["edits"], strict=True):
                need(f < save[0] or a >= hook[2])
                if a >= hook[2]:
                    shown = zero + t * 1000 if t else None
            active = bool(actual and opening <= a < closing)
            # The end job stored the regular price. The storefront can still
            # expose the sale through that clock second. Require independent
            # cart evidence and the original deadline, never extend eligibility.
            boundary = bool(
                actual
                and closing <= a <= f < closing + 1000
                and r["boundary"][2] <= a
                and r["boundary"][1]["unit"] == sale
            )
            amount = sale if active or boundary else 111000
            due = shown if shown and f < shown else None
            actual_hint = lab.PATTERN.findall(page["html"])
            expected = (
                [
                    datetime.fromtimestamp(due // 1000, timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    )
                ]
                if due
                else []
            )
            exact(actual_hint, expected)
            exact(page["schema"]["offers"][0]["price"], str(amount))
            exact(lab.window(page), [opening, closing] if active or boundary else None)
            keys = [key for key in order if todo.get(key) == target]
            last = f
            for key, row in zip(keys, b["users"], strict=True):
                del todo[key]
                db = row["db"]

                exact(db["key"], key)
                if again:
                    k, d, begin, end, obs, next_time = packets.pop(0)
                    need(
                        k == key
                        and d == target
                        and last <= begin <= end <= db["start"]
                        and next_time is None
                    )
                    exact(
                        obs,
                        wire.receipt("product", lab.parse(page, "time")[0].encode()),
                    )
                    if target and len(scores[key]["checks"]) == 1:
                        need(pull.ARMS[key][1] == "product")

                counts = {"time": totals[key]}
                value = arm(
                    case,
                    page,
                    "time",
                    db | {"key": "time"},
                    row,
                    counts,
                    last,
                    [opening, closing],
                    amount,
                )
                totals[key] = counts["time"]
                last = db["finish"]
                score = scores[key]
                n = len(score["checks"])
                need((n == 0) == (target == 0) and n <= 2)
                score["checks"].append(target - zero if target else None)

                exact(row["hint"], due)
                if db["notified"]:
                    score.update(db=1, **value)
                elif case != "revoke" and n < 2:
                    nxt = due + 500 if due and due > last else zero + 10500
                    if again and n == 0:
                        nxt = zero + pull.ARMS[key][0]
                    elif key in ("plain", "refresh") and n == 0:
                        nxt = min(nxt, zero + 4500)
                    if last < nxt:
                        todo[key] = nxt
        transport(r["after"][0])
        need(not todo and not pending and not packets and last <= r["after"][0])
        output[case] = scores
    return output


def groups(scores):
    for subset in (PULL, GUARDS) if "after" in scores else (MAIN, FAULTS, GUARDS):
        yield summary({k: scores[k] for k in subset})


def check_readers():
    """Optional cross-check against separately installed, pinned ESM readers."""
    catalog = readers.load()
    readers.verify(catalog)
    exact(readers.packages(), catalog["packages"])
    items = []
    expected = []

    def stamp(ms):
        return datetime.fromtimestamp(ms // 1000, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.000Z"
        )

    for again in (False, True):
        doc = load(again)
        verify(doc)
        for c in doc["cases"]:
            check = c["initial"][1]["jobs"][0]
            for seq, (_, hook, body) in enumerate(c["edits"], 1):
                items.append(body["ical"])
                check = hook[1]["check"] or check
                start = stamp(check * 1000)
                expected.append(
                    [
                        "ow-LEAD-B@shop.invalid",
                        seq,
                        stamp(hook[1]["at"]),
                        start,
                        "CONFIRMED" if hook[1]["check"] else "CANCELLED",
                        "Check price",
                        start,
                    ]
                )
    node = shutil.which("node")
    need(node and len(items) == 34)
    for zone in readers.ZONES:
        obs = json.loads(
            subprocess.check_output(
                [
                    node,
                    "--permission",
                    f"--allow-fs-read={readers.SCRIPT.parent}",
                    f"--allow-fs-read={readers.MODULES}",
                    str(readers.SCRIPT),
                ],
                env={"TZ": zone, "PATH": os.defpath},
                timeout=30,
                input=readers.dump({"inputs": items, "boundary": []}),
            )
        )
        exact(obs["zone"], zone)
        exact(obs["observed"], [[[e], [e]] for e in expected])
        print(zone, len(items), "store revisions matched both readers")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--readers", action="store_true")
    if parser.parse_args().readers:
        check_readers()
    report = verify(load())
    for case, group in report.items():
        print(case, *[group[k]["state"] for k in MODES])
    for row in groups(report):
        print(row)
    for row in groups(verify(load(True))):
        print(row)
