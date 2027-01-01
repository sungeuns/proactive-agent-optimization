"""End-to-end trial of a fee-only crossing after a real Chromium restart."""

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from tools import board, card_kit, pack_woo, pulse
from tools.sale_times import require

from . import parcel_live as trial
from . import pin_live as lab
from . import pulse_woo
from .board_live import until
from .native_display import desktop

PATH = trial.PATH.with_name("pulse-live.json")
ROUNDS = 96


def digest(content):
    return hashlib.sha256(content).hexdigest()


def measure():
    with (
        pulse_woo.shop() as (ask, idx, scope, private),
        desktop() as screen,
        lab.browser() as cmd,
    ):
        home = Path(screen.env["HOME"])
        folder = home / "public"
        tls = home / "tls"
        folder.mkdir()
        tls.mkdir()
        paths = [
            p["url"].replace(lab.url_woo.HOST, lab.SITE) for p in idx["rows"].values()
        ]
        ids = [p["id"] for p in idx["rows"].values()]
        report = {
            "ids": ids,
            "scope": scope,
            "checks": [],
            "delivery": trial.digest(),
            "plugin": digest(pack_woo.pulse_package()),
            "publisher": digest(card_kit.ZIP.read_bytes()),
        }
        require(report["publisher"] == digest(card_kit.package()))
        with (
            lab.relay(
                ask,
                ids,
                home,
                delivery=True,
                board=lambda: (folder / board.NAME).read_bytes(),
                pulse=lambda: (folder / pulse.NAME).read_bytes(),
            ) as (port, spki, traffic, changed),
            lab.relay(ask, ids, tls, delivery=True) as (server, _, seller, _),
        ):
            report["chromium"] = cmd(
                "init",
                env=screen.env,
                port=port,
                certificate=spki,
                paths=paths,
                delivered=True,
            )
            time.sleep(0.5)
            blank = report["blank"] = screen.stable()
            cmd("sample", n=1)
            sample = report["sample"] = screen.stable(blank)
            cmd("hide")
            require(screen.stable(sample) == blank)
            report["base"] = trial.carts(ask, ids)
            state = report["armed"] = cmd("arm", fast=True, pulse=True)
            require(state["plan"]["pulse"] and len(traffic) == 2)
            with subprocess.Popen(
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
                    tls / "cert.pem",
                    "--port",
                    str(server),
                    "--rounds",
                    str(ROUNDS),
                ],
                stdout=subprocess.PIPE,
                text=True,
            ) as proc:
                first = proc.stdout.readline()
                require(json.loads(first)["state"] == "refresh")
                cmd("close")
                cmd("open")
                require(all(cmd("empty")))
                due = state["plan"]["next"]
                print("restarted", due - lab.now(), flush=True)
                for turn in range(3):
                    require(lab.now() < due and all(cmd("empty")))
                    if turn < 2:
                        until(due - 300)
                        frames = []
                        while lab.now() < due + 2600:
                            frames.append(
                                [
                                    lab.now() - due,
                                    "blank" if screen.snapshot() == blank else "other",
                                ]
                            )
                            time.sleep(0.03)
                    else:
                        frames = trial.wait_display(screen, due, sample, blank)
                    state = cmd("inspect")
                    report["checks"].append({"frames": frames, "state": state})
                    print(
                        turn,
                        len(traffic),
                        len(seller),
                        state["text"],
                        frames[-1],
                        flush=True,
                    )
                    if turn == 0:
                        cmd("close")
                        cmd("open")
                    if turn == 1:
                        report["change"] = lab.now()
                        report["terms"] = ask("terms", cost=3000, threshold=100000)
                        report["changed"] = lab.now()
                        report["after"] = trial.carts(ask, ids)
                    due += 60000
                report["stop"] = cmd("stop")
                screen.stable(sample)
                cmd("quit")
                lines = first + proc.communicate(timeout=35)[0]
                report["ticks"] = [json.loads(line) for line in lines.splitlines()]
                report.update(
                    orders=ask("orders")["count"],
                    unexpected=changed,
                    traffic=traffic,
                    seller=seller,
                )
                return report


def verify(data, *, archived_publisher=None):
    require(data["orders"] == 0 and not data["unexpected"])
    require(
        data["plugin"] == digest(pack_woo.pulse_package())
        and data["delivery"] == trial.digest()
    )
    require(data["publisher"] == (archived_publisher or digest(card_kit.package())))
    ids = data["ids"]
    require(ids == list(range(10, 22)))
    require(data["terms"] == {"fee": 3000, "minimum": 100000, "before_coupon": False})
    require(data["scope"]["items"] == {str(i): f"PARCEL-{i - 9:02}" for i in ids})
    require(data["blank"] != data["sample"])
    start = data["armed"]["plan"]
    require(start["pulse"] and start["board"] and start["delivered"])
    require(
        start["limit"] == 100000
        and start["interval"] == 60000
        and start["count"] == 1
        and start["next"] == start["start"] + 60000
    )
    require(len(data["checks"]) == 3)
    require([n["round"] for n in data["ticks"]] == list(range(1, ROUNDS + 1)))
    states = [n["state"] for n in data["ticks"]]
    require(
        states[0] == "refresh"
        and states.count("refresh") == 2
        and states.count("quiet") == ROUNDS - 2
    )
    calls = data["traffic"]
    tag = "/" + pulse.NAME
    table = "/" + board.NAME
    require(
        [urlsplit(r["path"]).path for r in calls]
        == [
            lab.LINKS,
            lab.CATALOG,
            tag,
            table,
            tag,
            tag,
            table,
            lab.CATALOG,
            lab.CATALOG,
        ]
    )
    first, last = data["seller"]
    require(
        first["prepared"]
        < calls[2]["at"]
        < calls[4]["at"]
        < data["change"]
        <= data["changed"]
        < last["prepared"]
        < calls[5]["at"]
    )
    seen = set()
    for name in ("base", "after"):
        require([r["id"] for r in data[name]] == ids)
        for row in data[name]:
            cart = row["cart"]
            require(
                cart["status"] == "ready"
                and cart["count"] == 1
                and not cart["coupon_applied"]
                and cart["currency"] == "KRW"
                and cart["decimals"] == cart["tax"] == cart["discount"] == 0
            )
            fee = (4000 if name == "base" else 3000) if row["id"] == 12 else 0
            require(
                cart["shipping"] == fee
                and cart["total"] == fee + (97000 if row["id"] == 12 else 111000)
            )
            require(
                row["end"] < start["start"]
                if name == "base"
                else data["changed"] <= row["at"] <= row["end"] < calls[5]["at"]
            )
    require(not any(calls[0][k] for k in ("cookie", "referrer", "authorization")))
    for call, phase, idx in (
        (first, "base", 3),
        (last, "after", 6),
        (calls[1], "base", None),
        (calls[7], "after", None),
        (calls[8], "after", None),
    ):
        require(not any(call[k] for k in ("cookie", "referrer", "authorization")))
        url = urlsplit(call["path"])
        args = parse_qs(url.query)
        mark = args["offerwatch_check"][0]
        require(url.path == lab.CATALOG and len(mark) == 32 and mark not in seen)
        seen.add(mark)
        require(("orderby" in args) == (call is calls[8]))
        wanted = [12] if call is calls[8] else ids
        require(
            sorted(p["id"] for p in call["rows"])
            == wanted
            == sorted(map(int, args["include"][0].split(",")))
        )
        for p in call["rows"]:
            d = p["extensions"]["offerwatch-delivery"]
            cart = data[phase][ids.index(p["id"])]["cart"]
            require(
                cart["sku"] == p["sku"] == d["sku"]
                and d["id"] == p["id"]
                and d["check"] == mark
            )
            require(
                cart["shipping"] == d["shipping"]
                and cart["total"]
                == d["total"]
                == int(p["prices"]["price"]) + d["shipping"]
            )
            require(
                call["at"] - 1000 <= d["read"] * 1000 <= call["prepared"]
                and d["until"] == data["scope"]["until"]
            )
        if idx:
            actual = calls[idx]["rows"]
            require(
                calls[idx]["path"] == table
                and calls[idx]["bytes"] == len(board.encode(actual))
            )
            require(
                actual
                == board.build(call["rows"], mark, call["prepared"] // 1000)
                | {"tag": actual["tag"]}
            )
    require(calls[3]["rows"]["tag"] != calls[6]["rows"]["tag"])
    for i, idx in enumerate((2, 4, 5)):
        c = calls[idx]
        ping = c["rows"]
        sheet = calls[3 if i < 2 else 6]["rows"]
        require(c["path"] == tag and ping == pulse.signal(sheet, ping["at"]))
        require(
            len(board.encode(ping)) == c["bytes"]
            and 0 <= c["at"] - 1000 * ping["at"] <= 5000
            and 15000 < c["at"] - 1000 * ping["read"] < 300000
        )
        due = start["next"] + i * 60000
        require(due - 500 <= c["at"] < due + 1500)
        frames = data["checks"][i]["frames"]
        state = data["checks"][i]["state"]
        plan = state["plan"]
        require(
            plan["runs"] == i + 1
            and not plan["failed"]
            and not plan["unknown"]
            and plan["screened"] == (i < 2)
            and plan["reused"] == (i == 1)
        )
        require(len(plan["events"]) == state["notes"] == int(i == 2))
        if i < 2:
            require(all(k == "blank" for _, k in frames) and frames[-1][0] > 2000)
            require(
                plan["memo"]
                == {
                    "tag": ping["tag"],
                    "read": ping["read"],
                    "at": ping["at"],
                    "until": data["scope"]["until"],
                }
            )
    require(
        "memo" not in plan
        and len(frames) >= 15
        and all(k == "expected" for _, k in frames[-15:])
    )
    onset = next(t for t, k in frames if k == "expected")
    require(0 < onset < 14000 and calls[8]["prepared"] <= due + onset)
    event = plan["events"][0]
    (hit,) = event["hits"]
    require(
        event["receipt"] == "accepted"
        and hit["id"] == 12
        and hit["sku"] == "PARCEL-03"
        and hit["total"] == 100000
        and hit["price"] == 97000
        and hit["shipping"] == 3000
    )
    require(
        hit["until"] == data["scope"]["until"]
        and hit["until"] * 1000 - due - onset >= 60000
    )
    require(
        state["displayed"][0].startswith(
            "PARCEL-03 · 배송 포함 100,000원\n97,000원 + 배송 3,000원"
        )
    )
    require(
        not any(
            data["stop"].get(k)
            for k in ("stored", "session", "notes", "plan", "alarms")
        )
    )
    return {
        "onset_ms": onset,
        "after_fee_ms": due + onset - data["changed"],
        "refresh_ms": last["prepared"] - data["changed"],
        "quiet": states.count("quiet"),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    report = measure() if args.measure else json.loads(PATH.read_bytes())
    if args.measure:
        (lab.runtime.ROOT / "artifacts/pulse-pending.json").write_text(
            json.dumps(report, ensure_ascii=False)
        )
    print(verify(report))
    if args.measure:
        PATH.write_text(
            json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n"
        )
