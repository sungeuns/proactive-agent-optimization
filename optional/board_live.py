"""One restarted Chromium, three actual alarms, static lists and a disposable shop."""

import argparse
import json
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from tools import board
from tools.sale_times import require

from . import parcel_live as trial
from . import pin_live as lab
from .native_display import desktop

PATH = trial.PATH.with_name("board-live.json")
FILE = "/" + board.NAME


def until(ms):
    time.sleep(max(0, (ms - lab.now()) / 1000))


def publish(ask, ids):
    marker = secrets.token_hex(16)
    path = (
        lab.CATALOG
        + "?per_page=100&_fields=id,sku,permalink,type,prices,is_purchasable,is_in_stock,is_on_backorder,extensions.offerwatch-delivery&offerwatch_check="
        + marker
        + "&include="
        + ",".join(map(str, ids))
    )
    begin = lab.now()
    rows = json.loads(lab.query(ask, path))
    at = lab.now()
    body = board.build(rows, marker, at // 1000)
    return {"begin": begin, "at": at, "path": path, "rows": rows, "value": body}


def measure():
    with trial.shop() as (ask, idx, scope), desktop() as screen, lab.browser() as cmd:
        folder = Path(screen.env["HOME"])
        paths = [
            p["url"].replace(lab.url_woo.HOST, lab.SITE) for p in idx["rows"].values()
        ]
        ids = [p["id"] for p in idx["rows"].values()]
        report = {
            "extension": trial.digest(),
            "ids": ids,
            "approval": scope,
            "published": [],
            "checks": [],
        }
        payload = None
        with lab.relay(ask, ids, folder, delivery=True, board=lambda: payload) as (
            port,
            spki,
            traffic,
            changed,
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
            samples = []
            for n in (4, 2):
                cmd("sample", n=n)
                samples.append(screen.stable(blank))
                cmd("hide")
                require(screen.stable(samples[-1]) == blank)
            report["samples"] = samples
            report["base"] = trial.carts(ask, ids)
            state = report["armed"] = cmd("arm", fast=True, board=True)
            require(state["plan"]["board"] and len(traffic) == 2)
            cmd("close")
            cmd("open")
            require(all(cmd("empty")))
            due = state["plan"]["next"]
            print("restarted", due - lab.now(), flush=True)
            for turn in range(3):
                if turn < 2:
                    until(due - 5800)
                    shot = publish(ask, ids)
                    report["published"].append(shot)
                    payload = board.encode(shot["value"])
                else:
                    # Replay the old high prices with a fresh HTTP Date.
                    payload = board.encode(report["published"][0]["value"])
                    until(due - 9200)
                    report["last"] = trial.carts(ask, ids)
                require(lab.now() < due and all(cmd("empty")))
                if turn == 0:
                    until(due - 300)
                    frames = []
                    while lab.now() < due + 2500:
                        frames.append(
                            [
                                lab.now() - due,
                                "blank" if screen.snapshot() == blank else "other",
                            ]
                        )
                        time.sleep(0.03)
                else:
                    frames = trial.wait_display(screen, due, samples[turn - 1], blank)
                state = cmd("inspect")
                report["checks"].append({"frames": frames, "state": state})
                print(turn, len(traffic), state["text"], frames[-1], flush=True)
                if turn == 0:
                    require(state["plan"].get("screened") and not state["notes"])
                    report["drop"] = ask("parcel_live", op="drop")
                    report["first"] = trial.carts(ask, ids)
                if turn == 1:
                    report["confirmed"] = trial.carts(ask, ids)
                    cmd("dismiss")
                    require(screen.stable() == blank)
                    report["revised"] = ask("parcel_live", op="second")
                due += 60000
            report["stop"] = cmd("stop")
            require(screen.stable(samples[-1]) == blank)
            cmd("quit")
            report.update(
                orders=ask("orders")["count"], changed=changed, traffic=traffic
            )
            return report


def verify(data):
    require(data["extension"] == trial.digest() and data["orders"] == 0)
    require(
        data["changed"] == [4, 7, 8]
        and data["drop"]["fee"] == 3000
        and data["revised"]["fee"] == 2999
    )
    active = data["armed"]["plan"]
    ids = data["ids"]
    require(
        len(set(ids)) == len(ids) == 12
        and active["board"]
        and active["delivered"]
        and active["limit"] == 100000
        and active["interval"] == 60000
    )
    require(active["next"] == active["start"] + 60000 and len(data["checks"]) == 3)
    require(len({data["blank"], *data["samples"]}) == 3)
    calls = data["traffic"]
    require(
        [urlsplit(c["path"]).path for c in calls]
        == [
            lab.LINKS,
            lab.CATALOG,
            FILE,
            FILE,
            lab.CATALOG,
            lab.CATALOG,
            FILE,
            lab.CATALOG,
            lab.CATALOG,
        ]
    )
    require(len(data["published"]) == 2)
    markers = set()
    for c in data["published"]:
        marker = parse_qs(urlsplit(c["path"]).query)["offerwatch_check"][0]
        markers.add(marker)
        require(c["value"] == board.build(c["rows"], marker, c["at"] // 1000))
    require(len(markers) == 2)
    for key in ("base", "first", "confirmed", "last"):
        require([row["id"] for row in data[key]] == ids)
    for c in (calls[0], calls[1], calls[4], calls[5], calls[7], calls[8]):
        require(not any(c[k] for k in ("cookie", "authorization", "referrer")))
    for idx, phase in (
        (1, "base"),
        (4, "first"),
        (5, "confirmed"),
        (7, "last"),
        (8, "last"),
    ):
        c = calls[idx]
        args = parse_qs(urlsplit(c["path"]).query)
        marker = args["offerwatch_check"][0]
        require(marker not in markers and len(marker) == 32)
        markers.add(marker)
        require(
            sorted(map(int, args["include"][0].split(",")))
            == sorted(p["id"] for p in c["rows"])
        )
        for row in c["rows"]:
            d = row["extensions"]["offerwatch-delivery"]
            cart = data[phase][ids.index(row["id"])]["cart"]
            if not d:
                require(not row["is_in_stock"] and cart["status"] == "unavailable")
                continue
            require(
                d["check"] == marker
                and d["id"] == row["id"]
                and d["sku"] == row["sku"] == cart["sku"]
            )
            require(
                c["at"] - 1000 <= 1000 * d["read"] <= c["prepared"]
                and cart["status"] == "ready"
            )
            require(
                cart["total"]
                == d["total"]
                == int(row["prices"]["price"]) + cart["shipping"]
                and cart["shipping"] == d["shipping"]
            )
    times = []
    for turn, idx in enumerate([2, 3, 6]):
        package = data["published"][turn % 2]
        due = active["next"] + turn * 60000
        call = calls[idx]
        require(
            call["path"] == FILE
            and call["rows"] == package["value"]
            and call["bytes"] == len(board.encode(call["rows"]))
        )
        age = call["at"] - 1000 * call["rows"]["read"]
        require(
            0 <= age
            and (age <= 15000) == (turn < 2)
            and package["at"] < due <= call["at"] < due + 1500
        )
        action = data["checks"][turn]
        frames = action["frames"]
        state = action["state"]
        plan = state["plan"]
        require(
            plan["runs"] == turn + 1
            and not plan["failed"]
            and plan["screened"] == (turn == 0)
        )
        require(state["notes"] == int(turn > 0) and len(plan["events"]) == turn)
        if turn == 0:
            require(frames[-1][0] > 2000 and all(k == "blank" for _, k in frames))
            require(all(r[2] + r[3] > 100000 for r in call["rows"]["rows"]))
            continue
        hits = plan["events"][0]["hits"]
        require(plan["events"][0]["receipt"] == "accepted")
        require(
            sorted(ids.index(h["id"]) + 1 for h in hits)
            == ([1, 3, 6, 10] if turn == 1 else [2, 7])
        )
        require(len(frames) >= 15 and all(k == "expected" for _, k in frames[-15:]))
        onset = next(t for t, k in frames if k == "expected")
        require(0 < onset < 14000 and calls[idx + 2]["prepared"] <= due + onset)
        times.append(onset)
        for h in hits:
            for call in calls[idx + 1 : idx + 3]:
                match = [
                    p["extensions"]["offerwatch-delivery"]
                    for p in call["rows"]
                    if p["id"] == h["id"]
                ]
                require(
                    len(match) == 1
                    and all(
                        match[0][k] == h[v]
                        for k, v in (
                            ("unit", "price"),
                            ("shipping", "shipping"),
                            ("total", "total"),
                            ("sku", "sku"),
                            ("sale_from", "saleFrom"),
                            ("sale_end", "saleEnd"),
                            ("until", "until"),
                        )
                    )
                )
            ref = data["confirmed" if turn == 1 else "last"][ids.index(h["id"])]["cart"]
            require(
                h["total"] == ref["total"] <= 100000
                and h["shipping"] == ref["shipping"]
                and ref["sku"] == h["sku"]
                and ref["status"] == "ready"
            )
            require(h["until"] * 1000 - due - onset >= 60000)
            require(
                any(
                    row.startswith(
                        f"{h['sku']} · 배송 포함 {h['total']:,}원\n{h['price']:,}원 + 배송 {h['shipping']:,}원"
                    )
                    for row in state["displayed"]
                )
            )
    require(
        not any(
            data["stop"].get(k)
            for k in ("stored", "session", "notes", "plan", "alarms")
        )
    )
    return {"board_reads": 3, "shopper_api": 6, "publisher_api": 2, "ms": times}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    report = measure() if args.measure else json.loads(PATH.read_bytes())
    if args.measure:
        (lab.runtime.ROOT / "artifacts/board-pending.json").write_text(
            json.dumps(report, ensure_ascii=False)
        )
    print(verify(report))
    if args.measure:
        PATH.write_text(
            json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n"
        )
