"""Reconstruct every store episode from the independent carts, then score the displays."""

import argparse
import json
from itertools import pairwise

from tools.sale_times import require

from . import ledger_live as live
from .counter_check import traffic
from .cutoff_check import HIGH, LOW
from .woo.screen import decode

n, watch, t = live.n, live.watch, live.t


def compact(log):
    # Deliberately independent of the plugin's stack update. Current offer is excluded.
    return [
        [stamp, price]
        for i, (stamp, price) in enumerate(log)
        if all(later > price for _, later in log[i + 1 :])
    ]


def store(row, hidden, log, seen):
    records = row["log"]
    plan = [[97500], *hidden, [97500]]
    dates = records[0]["dates"]
    require(
        len(dates) == 2 and all(dates) and records[0]["plain"] == records[-1]["plain"]
    )
    require(
        records[-1]["measured"]
        < row["epoch"]
        < row["closing"]
        < row["saved"]
        < row["finished"]
    )
    clocks = [lane["created"] for lane in row["lanes"].values()]
    require(
        records[0]["measured"] <= min(clocks) and max(clocks) <= records[1]["before"]
    )
    require(all(a["measured"] <= b["before"] for a, b in pairwise(records)))
    pos = 0
    events = []
    for i, prices in enumerate(plan):
        opened = None
        instance = None
        totals = []
        for price in prices:
            rec = records[pos]
            pos += 1
            before, saved, measured = [rec[k] for k in ("before", "saved", "measured")]
            require(before < saved < measured)
            require(rec["cart"] == LOW | {"unit": price, "total": price + 2500})
            require(
                t.plain({"html": rec["plain"]}) == (True, price)
                and rec["dates"] == dates
            )
            msg = n.verify(rec["data"], t.grant("one", before), measured)
            require(msg["unit"] == price and msg["read"] >= saved // 1000)
            if not instance:
                opened, instance = msg["regular_at"], msg["instance"]
                require(
                    before // 1000 <= opened <= saved // 1000 and instance not in seen
                )
                if i == 0:
                    require(opened * 1000 + watch.PAST < min(clocks))
                else:
                    require(opened * 1000 > max(clocks) + n.SKEW)
                seen.add(instance)
            require(instance == msg["instance"] and opened == msg["regular_at"])
            totals.append(rec["cart"]["total"])
        events.append(totals)
        if i + 1 < len(plan):
            regular = records[pos]
            pos += 1
            require(regular["cart"] == HIGH and not regular["data"])
            require(t.plain({"html": regular["plain"]}) == (False, 111000))
            require(regular["before"] < regular["saved"] < regular["measured"])
            log.append([opened, min(totals) - 2500])
    packet = row["packet"]
    require(pos == len(records) and set(packet) == {"origin", "offer", "history"})
    offer = n.unpack(
        {k: packet[k] for k in ("origin", "offer")},
        t.grant("one", row["epoch"]),
        row["epoch"],
    )
    require(n.same(offer, records[-1]["data"]) and offer["end"] * 1000 > row["saved"])
    book = watch.validate(packet["history"], offer)
    require(
        book["closed"] == compact(log)
        and book["since"] * 1000 + watch.PAST < min(clocks)
    )
    log.append([opened, 97500])
    require(
        row["regular"] == HIGH
        and row["void"]
        == {
            "origin": live.c.LAB,
            "product": 11,
            "cancel": offer["instance"],
            "read": row["saved"] // 1000,
        }
    )
    return events[1:-1]


def score(row, mode, expected):
    lane = row["lanes"][mode]
    result = lane["check"]
    require(result["state"] == expected)
    frames = decode(lane["frames"])
    reads = [ts + row["epoch"] for ts, _ in frames]
    gaps = [b - a for a, b in pairwise(reads)]
    require(
        0 < min(gaps) <= max(gaps) <= 100
        and reads[0] < row["epoch"]
        and reads[-1] >= row["finished"]
    )
    require(all(state in ("blank", "exact") for _, state in frames))
    require(frames[0][1] == frames[-1][1] == "blank")
    hits = [t for t, (_, s) in zip(reads, frames, strict=True) if s == "exact"]
    if mode == "stop":
        require(lane["refused"] is True and result["hide"] == [1])
    if mode not in ("stop", "html") and not (mode == "one" and expected == "missed"):
        again = lane["repeat"]
        require(not again["alerts"] and not again["traffic"] and not again["hide"])
        require(again["state"] == ("done" if expected == "checked" else expected))
    summary = {
        "visible": 0,
        "tail": 0,
        "requests": 0,
        "state": expected,
        "gap": max(gaps),
    }
    if expected != "checked":
        require(
            not result["alerts"]
            and not result.get("traffic")
            and not hits
            and "sent" not in lane
        )
        return summary
    require(result["spent"] == 1 and result["values"] == [97500, 2500, 0, 100000])
    require(
        row["epoch"]
        <= result["at"]
        <= result["checked"]
        <= lane["sent"]
        < row["closing"]
    )
    require(n.same(result["proof"], row["packet"]["offer"]) and not result["hide"])
    n.verify(result["proof"], t.grant("one", result["at"]), result["checked"])
    traffic(result["traffic"], result["at"], result["checked"], [200, 200, 201])
    (alert,) = result["alerts"]
    require(
        alert["checked"] == result["checked"]
        and alert["total"] == 100000
        and alert["sku"] == "LEAD-B"
    )
    require(lane["cancel"] == {"state": "cancel", "alerts": [], "hide": [1]})
    require(row["saved"] <= lane["closed"] < alert["hide_by"] < alert["expires"])
    require(
        lane["sent"] <= hits[0] < row["closing"] and hits[-1] <= lane["closed"] + 100
    )
    require(
        all(
            state == "exact"
            for ts, (_, state) in zip(reads, frames, strict=True)
            if hits[0] <= ts <= hits[-1]
        )
    )
    duration = max(ts for ts in hits if ts < row["closing"]) - hits[0]
    require(duration >= 3000)
    return summary | {
        "visible": duration,
        "tail": max(0, hits[-1] - row["saved"]),
        "requests": 3,
    }


def verify(data):
    require(
        data["kits"] == [t.b.base.digest(pkg.package()) for pkg in (live.kit, t.kit)]
    )
    require(len(data["calibration"]) == len(live.MODES))
    for template in data["calibration"]:
        require(
            set(template) == {"wrong", "blank", "exact"}
            and len(set(template.values())) == 3
        )
        require(all(len(bytes.fromhex(h)) == 32 for h in template.values()))
    require(
        tuple(data["cases"]) == tuple(live.CASES)
        and len(data["public"]) == len(live.CASES) * 2
    )
    log, seen, summary = [], set(), {}
    since = None
    last = 0
    for i, (case, hidden) in enumerate(live.CASES.items()):
        row = data["cases"][case]
        require(tuple(row["lanes"]) == live.MODES[i:] + live.MODES[:i])
        require(row["log"][0]["before"] >= last)
        last = row["finished"]
        prior = store(row, hidden, log, seen)
        if since is None:
            since = row["packet"]["history"]["since"]
        require(since == row["packet"]["history"]["since"])
        traffic(
            [data["public"][2 * i]], row["log"][-1]["measured"], row["epoch"], [200]
        )
        traffic([data["public"][2 * i + 1]], row["saved"], row["finished"], [200])
        first = not prior
        match = all(min(totals) > 100000 for totals in prior)
        latest = first or min(prior[-1]) > 100000
        states = {
            "html": "unseen",
            "latest": "checked",
            "stop": "stopped",
            "below": "above",
            "one": "checked" if latest else "missed",
            "price": "checked" if match else "missed",
            "episode": "checked" if first else "missed",
        }
        summary[case] = {
            "prior": prior,
            "truth": {"price": match, "episode": first, "latest": True},
            "lanes": {m: score(row, m, v) for m, v in states.items()},
        }
    restart = data["restart"]
    opening = restart["offerwatch-next"]
    book = watch.validate(restart["offerwatch-ledger"], opening)
    require(
        not book["closed"]
        and book["since"] >= last // 1000
        and opening["instance"] not in seen
    )
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--accept", action="store_true")
    new = cli.parse_args().accept
    raw = (live.RAW if new else live.REPORT).read_bytes()
    output = verify(json.loads(raw))
    if new:
        live.REPORT.write_bytes(raw)
    print(json.dumps(output, indent=2))
