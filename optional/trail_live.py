"""Four real isolated Chromium sessions. One offer, two publication schedules."""

import argparse
import json
import subprocess
import sys
import time
from contextlib import ExitStack
from itertools import pairwise
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from tools import board, card_kit, pack_woo, pulse
from tools.sale_times import require

from . import pin_live as lab
from . import pulse_woo
from .board_live import until
from .native_display import desktop
from .pulse_live import digest

PATH = pulse_woo.REPORT.with_name("trail-live.json")
MODES = ("direct", "old", "frequent", "changes")
ROUNDS = 162
IDs = list(range(10, 22))


def client(stack, ask, paths, mode):
    screen = stack.enter_context(desktop())
    cmd = stack.enter_context(lab.browser())
    home = Path(screen.env["HOME"])
    folder = home / "output"
    folder.mkdir()
    cert = home / "seller"
    cert.mkdir()
    report = {"checks": []}

    def ping():
        raw = (folder / pulse.NAME).read_bytes()
        if mode == "frequent":
            data = json.loads(raw)
            if data:
                require(data["format"] == "ow-trail-1")
                return board.encode(pulse.signal(data, data["at"]))
        return raw

    port, spki, calls, other = stack.enter_context(
        lab.relay(
            ask,
            IDs,
            home,
            delivery=True,
            board=lambda: (folder / board.NAME).read_bytes(),
            pulse=ping,
        )
    )
    report["traffic"] = calls
    report["unexpected"] = other
    report["browser"] = cmd(
        "init", env=screen.env, port=port, certificate=spki, paths=paths, delivered=True
    )
    time.sleep(0.45)
    blank = report["blank"] = screen.stable()
    cmd("sample", n=1)
    sample = report["sample"] = screen.stable(blank)
    cmd("hide")
    require(screen.stable(sample) == blank)

    def start(private):
        server, _, seller, _ = stack.enter_context(
            lab.relay(ask, IDs, cert, delivery=True)
        )
        report["seller"] = seller
        proc = stack.enter_context(
            subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    card_kit.ZIP,
                    "pulse",
                    "offerwatch.invalid",
                    private,
                    folder,
                    "--ca",
                    cert / "cert.pem",
                    "--port",
                    str(server),
                    "--rounds",
                    str(ROUNDS),
                    *(() if mode == "old" else ("--changes",)),
                ],
                stdout=subprocess.PIPE,
                text=True,
            )
        )
        first = proc.stdout.readline()
        require(json.loads(first)["state"] == "refresh")

        def end():
            lines = first + proc.communicate(timeout=55)[0]
            report["ticks"] = [json.loads(line) for line in lines.splitlines()]

        return end

    return {
        "report": report,
        "cmd": cmd,
        "screen": screen,
        "start": start,
        "output": folder,
    }


def capture(people, turn):
    due = {
        key: person["report"]["armed"]["plan"]["next"] + 60000 * turn
        for key, person in people.items()
    }
    frames = {key: [] for key in due}
    require(all(all(person["cmd"]("empty")) for person in people.values()))
    until(min(due.values()) - 300)
    while lab.now() < max(due.values()) + 3400:
        for key, p in people.items():
            at = lab.now()
            sample = p["screen"].snapshot()
            kind = (
                "expected"
                if sample == p["report"]["sample"]
                else "blank"
                if sample == p["report"]["blank"]
                else "other"
            )
            frames[key].append([at - due[key], kind])
        time.sleep(0.025)
    for key, p in people.items():
        state = p["cmd"]("inspect")
        p["report"]["checks"].append({"state": state, "frames": frames[key]})
        print(
            key,
            turn + 1,
            len(p["report"]["traffic"]),
            len(p["report"].get("seller", [])),
            state["text"],
            frames[key][-1],
            flush=True,
        )


def checkpoint(report):
    """Preserve incomplete screen observations separately if a session ends early."""
    (lab.runtime.ROOT / "artifacts/trail-checkpoint.json").write_text(
        json.dumps(report, ensure_ascii=False)
    )


def measure():
    with pulse_woo.shop() as (ask, idx, scope, private), ExitStack() as stack:
        paths = [
            p["url"].replace(lab.url_woo.HOST, lab.SITE) for p in idx["rows"].values()
        ]
        report = {
            "scope": scope,
            "clients": {},
            "plugin": digest(pack_woo.pulse_package()),
            "publisher": digest(card_kit.ZIP.read_bytes()),
        }
        require(report["publisher"] == digest(card_kit.package()))
        people = {}
        for mode in MODES:
            p = people[mode] = client(stack, ask, paths, mode)
            report["clients"][mode] = p["report"]
            print(mode, "initialized", flush=True)
        report["initial"] = ask("rest", id=12)
        report["initial_other"] = ask("rest", id=21)
        for mode, p in people.items():
            p["report"]["armed"] = p["cmd"](
                "arm", fast=True, pulse=mode != "direct", thirdOnly=True
            )
        endings = [
            p["start"](private) for mode, p in people.items() if mode != "direct"
        ]
        for p in people.values():
            p["cmd"]("close")
            p["cmd"]("open")
        print(
            "first run in",
            people["direct"]["report"]["armed"]["plan"]["next"] - lab.now(),
            flush=True,
        )
        capture(people, 0)
        checkpoint(report)
        report["unrelated_start"] = lab.now()
        ask("pulse_woo", op="excluded")
        report["unrelated_end"] = lab.now()
        report["after_other"] = ask("rest", id=21)
        until(report["unrelated_end"] + 6000)
        for key in MODES[1:]:
            report["clients"][key]["middle"] = json.loads(
                (people[key]["output"] / pulse.NAME).read_bytes()
            )
        report["regular_start"] = lab.now()
        ask("pulse_woo", op="regular")
        report["regular_end"] = lab.now()
        report["regular"] = ask("rest", id=12)
        for p in people.values():
            p["cmd"]("close")
            p["cmd"]("open")
        capture(people, 1)
        checkpoint(report)
        marker = private / "pulse.json"
        observed = marker.read_bytes()
        report["discount_start"] = lab.now()
        require(ask("pulse_woo", op="raw-control") == {"updated": 2})
        report["discount"] = lab.now()
        report["lower"] = ask("rest", id=12)
        report["held"] = [observed == marker.read_bytes()]
        for turn in range(2, 5):
            capture(people, turn)
            report["held"].append(observed == marker.read_bytes())
            checkpoint(report)
        report["before_restore"] = ask("rest", id=12)
        until(report["discount"] + 180000)
        report["restore_start"] = lab.now()
        require(ask("pulse_woo", op="raw-restore") == {"updated": 2})
        report["restore"] = lab.now()
        report["restored"] = ask("rest", id=12)
        report["held"].append(observed == marker.read_bytes())
        for p in people.values():
            p["report"]["stop"] = p["cmd"]("stop")
            p["cmd"]("quit")
        for end in endings:
            end()
        report["orders"] = ask("orders")["count"]
        return report


def inspect_prices(data, mode, report):
    c = lab.CATALOG
    signal = "/" + pulse.NAME
    full = "/" + board.NAME
    expected = {
        "direct": [c, c, c, c],
        "old": [signal, full, signal, full, signal, signal, signal],
        "frequent": [signal, full, signal, full, signal, full, c, c],
        "changes": [signal, full, signal, signal, c, c],
    }
    calls = report["traffic"]
    require(
        [urlsplit(call["path"]).path for call in calls]
        == [lab.LINKS, c] + expected[mode]
    )
    require(not report["unexpected"] and "token" not in report["armed"]["plan"])
    seen = set()
    for call in calls + report.get("seller", []):
        url = urlsplit(call["path"])
        if url.path in (signal, full):
            require(not url.query and call["bytes"] == len(board.encode(call["rows"])))
            continue
        require(not any(call[k] for k in ("cookie", "authorization", "referrer")))
        if url.path == lab.LINKS:
            continue
        params = parse_qs(url.query)
        check = params["offerwatch_check"][0]
        require(len(check) == 32 and check not in seen and url.path == c)
        seen.add(check)
        wanted = IDs if call in report.get("seller", []) else [12]
        require(sorted(int(v) for v in params["include"][0].split(",")) == wanted)
        require(sorted(x["id"] for x in call["rows"]) == wanted)
        for product in call["rows"]:
            offer = product["extensions"]["offerwatch-delivery"]
            require(
                offer["check"] == check
                and offer["id"] == product["id"]
                and offer["sku"] == product["sku"]
            )
            require(
                offer["unit"] == int(product["prices"]["price"])
                and offer["total"] == offer["unit"] + offer["shipping"]
            )
            require(
                offer["until"] == data["scope"]["until"]
                and call["at"] - 1000 <= offer["read"] * 1000 <= call["prepared"]
            )
            if offer["id"] in (12, 21):
                phase = (
                    (
                        "after_other"
                        if call["at"] > data["unrelated_start"]
                        else "initial_other"
                    )
                    if offer["id"] == 21
                    else (
                        "lower"
                        if data["discount"] <= call["at"] < data["restore_start"]
                        else "regular"
                        if data.get("regular_start", data["discount"])
                        <= call["at"]
                        < data["discount"]
                        else "initial"
                    )
                )
                require(
                    all(
                        data[phase][k] == offer[k] for k in ("total", "shipping", "sku")
                    )
                )
    if mode != "old":
        require(
            "orderby=" not in calls[-2]["path"]
            and "orderby=include" in calls[-1]["path"]
        )
        require(
            all(data["discount"] <= x["at"] < data["restore_start"] for x in calls[-2:])
        )
    if mode == "direct":
        return
    seller = report["seller"]
    require(len(seller) == (2 if mode == "old" else 4) + int("middle" in report))
    ticks = report["ticks"]
    require([t["round"] for t in ticks] == list(range(1, ROUNDS + 1)))
    require(sum(t["state"] == "quiet" for t in ticks) == ROUNDS - len(seller))
    tables = []
    for call in seller:
        check = parse_qs(urlsplit(call["path"]).query)["offerwatch_check"][0]
        tables.append(board.build(call["rows"], check, call["prepared"] // 1000))
    last = {}
    at = 0
    signals = []
    for idx, call in enumerate(calls):
        if call["path"] != signal:
            continue
        ping = call["rows"]
        require(ping["at"] > at and 0 <= call["at"] - ping["at"] * 1000 <= 5000)
        at = ping["at"]
        slot = next(i for i, b in enumerate(tables) if b["read"] == ping["read"])
        version = tables[slot] | {"tag": ping["tag"]}
        require(
            0 <= call["at"] - ping["read"] * 1000 < (300000 if mode == "old" else 90000)
        )
        want = pulse.signal(version, ping["at"])
        if mode == "changes":
            if slot == 2 and "middle" in report:
                middle = report["middle"]
                previous = tables[1] | {"tag": middle["tag"]}
                require(
                    middle["from"] == last["tag"]
                    and middle["rows"] == [tables[1]["rows"][-1]]
                )
                require(
                    previous["read"] == middle["read"]
                    and previous["read"] < version["read"]
                )
                want.update(
                    pulse.bridge(
                        (middle["read"], pulse.changed_rows(last, previous)),
                        pulse.changed_rows(previous, version),
                        version,
                    ),
                    format="ow-trail-1",
                )
                require(ping["via"] == last["tag"] and ping["from"] == middle["tag"])
            else:
                want.update(pulse.changed_rows(last, version), format="ow-trail-1")
        require(want == ping)
        if idx + 1 < len(calls) and calls[idx + 1]["path"] == full:
            require(calls[idx + 1]["rows"] == version)
        last = version
        signals.append(ping)
    require(signals[0]["tag"] != signals[1]["tag"])
    if mode == "old":
        require(all(x["tag"] == signals[1]["tag"] for x in signals[2:]))
    else:
        require(len({x["tag"] for x in signals}) == 3)
    if mode == "changes":
        require(
            [[row[0] for row in r["rows"]] for r in signals[1:]]
            == ([[12, 21], [12]] if "middle" in report else [[21], [12]])
        )


def verify(data, *, archived_publisher=None):
    require(data["orders"] == 0 and data["held"] == [True] * 5)
    require(
        data["plugin"] == digest(pack_woo.pulse_package())
        and data["publisher"] == (archived_publisher or digest(card_kit.package()))
    )
    require(tuple(data["clients"]) == MODES)
    require(("regular" in data) == (archived_publisher is None))
    require(
        all(
            ("middle" in r) == ("regular" in data and key != "direct")
            for key, r in data["clients"].items()
        )
    )
    require(
        data["unrelated_start"]
        <= data["unrelated_end"]
        < data["discount_start"]
        <= data["discount"]
    )
    require(
        180000 <= data["restore_start"] - data["discount"] < 181000
        and data["restore_start"] <= data["restore"]
    )
    for key, price in (
        ("initial", 101000),
        ("initial_other", 111000),
        ("after_other", 100500),
        ("lower", 99000),
        ("before_restore", 99000),
        ("restored", 101000),
    ):
        sample = data[key]
        require(
            sample["total"] == price
            and sample["status"] == "ready"
            and sample["currency"] == "KRW"
            and sample["count"] == 1
            and not sample["coupon_applied"]
        )
        require(sample["sku"] == ("PARCEL-12" if "other" in key else "PARCEL-03"))
    if "regular" in data:
        require(
            data["regular"]["sku"] == "PARCEL-03"
            and data["regular"]["total"] == 100500
            and data["regular_start"] < data["regular_end"] < data["discount_start"]
        )
    result = {}
    for mode, report in data["clients"].items():
        initial = report["armed"]["plan"]
        require(
            initial["pulse"] == (mode != "direct")
            and initial["delivered"]
            and initial["count"] == 1
        )
        require(
            initial["limit"] == 100000
            and initial["interval"] == 60000
            and [r["id"] for r in initial["rows"]] == [12]
        )
        require(report["blank"] != report["sample"] and len(report["checks"]) == 5)
        inspect_prices(data, mode, report)
        receipt = None
        for turn, entry in enumerate(report["checks"]):
            frames = entry["frames"]
            due = initial["next"] + turn * 60000
            state = entry["state"]
            plan = state["plan"]
            shows = turn >= 2 and mode != "old"
            require(
                not plan["failed"]
                and not plan["unknown"]
                and plan["runs"] == (3 if shows else turn + 1)
            )
            require(len(plan["events"]) == int(shows))
            require(frames[0][0] < 0 and frames[-1][0] > 3000)
            require(all(a[0] <= b[0] for a, b in pairwise(frames)))
            if not shows:
                require(not state["notes"] and all(k == "blank" for _, k in frames))
                require(plan.get("applied", False) == (mode == "changes" and turn == 1))
                continue
            (event,) = plan["events"]
            (hit,) = event["hits"]
            require(
                event["receipt"] == "accepted"
                and hit["id"] == 12
                and hit["total"] == 99000
                and hit["shipping"] == 4000
                and hit["price"] == 95000
            )
            require(hit["sku"] == "PARCEL-03" and "99,000원" in state["displayed"][0])
            if turn == 2:
                offset = next(n for n, k in frames if k == "expected")
                require(
                    len(frames) >= 15 and all(k == "expected" for _, k in frames[-15:])
                )
                require(
                    state["notes"] == 1
                    and report["traffic"][-1]["prepared"]
                    <= due + offset
                    <= data["restore_start"] - 60000
                )
                receipt = event
                result[mode] = {
                    "at_ms": offset,
                    "wait_ms": due + offset - data["discount"],
                    "left_ms": data["restore_start"] - due - offset,
                }
            else:
                require(event == receipt and all(k == "blank" for _, k in frames))
        require(
            not any(
                report["stop"].get(k)
                for k in ("plan", "notes", "stored", "session", "alarms")
            )
        )
        if mode == "old":
            result[mode] = None
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    report = measure() if args.measure else json.loads(PATH.read_bytes())
    if args.measure:
        (lab.runtime.ROOT / "artifacts/trail-pending.json").write_text(
            json.dumps(report, ensure_ascii=False)
        )
    print(verify(report))
    if args.measure:
        PATH.write_text(
            json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n"
        )
