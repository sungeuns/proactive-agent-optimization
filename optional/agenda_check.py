"""Cross-check the schedule, independent carts, exact HTTP limits and timed screen frames."""

import argparse
import json
from itertools import pairwise

from tools.sale_times import require

from . import agenda_live as lab
from .counter_check import traffic
from .cutoff_check import HIGH, LOW
from .woo.screen import decode

agent = lab.agent


def check_sale(case, row):
    announced, actual, worker = lab.CASES[case]
    epoch = row["epoch"]

    def sec(k):
        return epoch // 1000 + k

    def at(k):
        return sec(k) * 1000

    def schedule(record, window):
        require(record["before"] < record["completed"])
        require(
            record["result"]
            == {"jobs": [sec(s) for s in window] if window else [], "regular": 111000}
        )

    schedule(row["first"], announced)
    require(
        epoch % 1000 == 0
        and row["first"]["completed"] < epoch
        and row["initial"] == HIGH
    )
    peek = row["preview"]
    price = 97501 if case == "above" else 97500
    require(
        peek["hint"] == {"check_at": sec(announced[0])}
        and lab.price_block(peek["html"])
        == {"check_at": sec(announced[0]), "sale": False, "unit": 111000}
    )
    require(
        all(
            peek["prices"][k] == "111000"
            for k in ("price", "sale_price", "regular_price")
        )
    )
    require(str(price) not in peek["html"] and f"{price:,}" not in peek["html"])
    if announced != actual:
        require(at(2) <= row["edit"]["before"] < row["edit"]["completed"] < at(3))
        schedule(row["edit"], actual)
    else:
        require("edit" not in row)
    after = row["after"]
    require(
        after["result"] == HIGH
        and after["before"] < after["completed"] <= row["finish"]
    )
    if actual is None:
        require(
            not any(k in row for k in ("start", "active", "last", "end"))
            and after["before"] >= at(6)
        )
        return None
    start, end = map(at, actual)
    live = LOW | {"unit": price, "total": price + 2500}
    for name in ("active", "last"):
        part = row[name]
        require(
            start <= part["before"] < part["completed"] < end and part["result"] == live
        )
    require(
        row["active"]["completed"] < row["last"]["before"]
        and end - 2000 <= row["last"]["before"]
    )
    updated = worker == actual[0]
    for i, edge in enumerate(("start", "end")):
        run = row[edge]
        due = [start, end][i]
        require(
            max(at(worker), due) <= run["before"] < run["completed"] <= after["before"]
        )
        require(
            run["result"]
            == {
                "edge": edge,
                "signals": [{"product": 11, "sku": "LEAD-B", "read": start // 1000}]
                if updated and not i
                else [],
                "due": due // 1000,
                "updates": int(updated),
                "was": price if i and updated else 111000,
                "saved": price if not i and updated else 111000,
            }
        )
    require(
        row["start"]["completed"] <= row["end"]["before"]
        and after["before"] >= end + 1000
    )
    return start, end, price


def verify_screen(lane, row, live, decision):
    epoch = row["epoch"]
    series = [(epoch + t, state) for t, state in decode(lane["frames"])]
    gaps = [v[0] - u[0] for u, v in pairwise(series)]
    require(
        0 < min(gaps) <= max(gaps) <= 100
        and series[0][0] < epoch
        and series[-1][0] > row["finish"]
    )
    require(series[0][1] == series[-1][1] == "blank")
    require(all(s in ("blank", "exact") for _, s in series))
    visible = [t for t, s in series if s == "exact"]
    if not decision["alerts"]:
        require(not visible and "sent" not in lane and "closed" not in lane)
        return 0, max(gaps), None
    first, last = visible[0], visible[-1]
    (alert,) = decision["alerts"]
    require(
        live
        and live[2] == 97500
        and alert["total"] == 100000
        and alert["sku"] == "LEAD-B"
    )
    require(
        alert["expires"] == live[1] - 1000 and alert["checked"] == decision["checked"]
    )
    require(live[0] <= alert["checked"] <= lane["sent"] <= first <= last < live[1])
    blank = next(t for t, s in series if t > last and s == "blank")
    require(
        alert["hide_by"]
        == min(alert["checked"] + agent.n.k.DISPLAY, alert["expires"] - agent.n.k.GUARD)
    )
    require(
        alert["hide_by"] <= lane["closed"] <= alert["expires"]
        and blank <= alert["expires"]
    )
    require(all(state == "exact" for ts, state in series if first <= ts <= last))
    require(last - first >= 3000)
    return last - first, max(gaps), live[1] - first


def score(row, mode, live):
    lane = row["lanes"][mode]
    epoch = row["epoch"]
    policy = lab.policy(epoch, mode)
    checks = lane["checks"]
    require(1 <= len(checks) <= policy["reads"])
    due = lane["begin"]["next"]
    require(lane["begin"]["state"] == "armed" and epoch <= due < epoch + 1000)
    public, private, size = 0, 0, 0
    for i, r in enumerate(checks):
        stamp = r["at"]
        require(0 <= stamp - due < 1000 and r["reads"] == i + 1 and not r["hide"])
        require(stamp < row["finish"])
        traffic(r["public"], stamp, row["finish"], [200])
        public += 1
        private += len(r["private"])
        size += sum(z[-1] for z in r["public"] + r["private"])
        require(private <= 3 and r["spent"] * 3 == private)
        a, b, _, _ = r["public"][0]
        if not i:
            require(b < epoch + 2000)
        jobs = (
            row["edit"]
            if "edit" in row and a >= row["edit"]["completed"]
            else row["first"]
        )["result"]["jobs"]
        if "edit" in row:
            require(b < row["edit"]["before"] or a >= row["edit"]["completed"])
        on = bool(live and live[0] <= a < live[1])
        hint = (
            jobs[0]
            if jobs
            and b < jobs[0] * 1000
            and mode in ("time", "agenda", "both", "once")
            else None
        )
        require(
            r["page"]
            == {"unit": live[2] if on else 111000, "sale": on, "check_at": hint}
        )
        if r["private"]:
            require(on and live[2] == 97500 and i and i + 1 == len(checks))
            require(r["values"] == [97500, 2500, 0, 100000])
            traffic(r["private"], b, r["checked"], [200, 200, 201])
            proof = r["proof"]
            agent.valid(proof, policy, r["private"][-1][0], r["checked"])
            require(
                proof["unit"] == 97500
                and proof["start"] * 1000 == live[0]
                and proof["end"] * 1000 == live[1]
            )
            timely = r["checked"] + agent.MINIMUM <= live[1] - 1000
            require(
                r["state"] == ("checked" if timely else "short")
                and bool(r["alerts"]) == timely
            )
            require(r["next"] is None)
        else:
            require(not on or live[2] > 97500)
            require(
                r["state"] == ("above" if on else "planned" if hint else "regular")
                and not r["alerts"]
            )
            if mode == "job" and not i:
                require(i == 0 and r["next"] == stamp + 1000)
                if row.get("start", {}).get("result", {}).get("updates"):
                    due = row["start"]["completed"]
                    require(len(checks) == 2)
                else:
                    require(len(checks) == 1)
            else:
                due = agent.plan(policy, stamp, i + 1, hint)
                require(r["next"] == due and (due is None) == (i + 1 == len(checks)))
                if (
                    mode == "both"
                    and due
                    and live
                    and row["start"]["result"]["signals"]
                    and b < row["start"]["completed"] < due
                ):
                    moved = min(due, live[0] + 1000)
                    require(
                        lane["wake"]
                        == {
                            "state": "earlier" if moved < due else "unchanged",
                            "next": moved,
                        }
                    )
                    due = moved
    require(
        ("wake" in lane)
        == (
            mode == "both"
            and bool(row.get("start", {}).get("result", {}).get("signals"))
        )
    )
    visible, gap, left = verify_screen(lane, row, live, checks[-1])
    return {
        "public": public,
        "private": private,
        "bytes": size,
        "visible": visible,
        "left": left,
        "gap": gap,
        "state": checks[-1]["state"],
        "times": [r["at"] - epoch for r in checks],
    }


def verify(data):
    require(data["kit"] == lab.t.b.base.digest(lab.kit.package()))
    require(len(data["calibration"]) == len(lab.MODES))
    for example in data["calibration"]:
        require(
            set(example) == {"wrong", "blank", "exact"}
            and len(set(example.values())) == 3
        )
        require(all(len(bytes.fromhex(v)) == 32 for v in example.values()))
    require(tuple(data["cases"]) == tuple(lab.CASES))
    summary = {}
    previous = 0
    for i, (case, row) in enumerate(data["cases"].items()):
        require(row["epoch"] > previous)
        previous = row["finish"]
        live = check_sale(case, row)
        require(tuple(row["lanes"]) == lab.MODES[i:] + lab.MODES[:i])
        summary[case] = {
            "eligible": bool(live and live[2] == 97500),
            "initial": lab.CASES[case][0],
            "actual": lab.CASES[case][1],
            "worker": lab.CASES[case][2],
            "methods": {m: score(row, m, live) for m in lab.MODES},
        }
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--accept", action="store_true")
    accept = cli.parse_args().accept
    raw = (lab.RAW if accept else lab.REPORT).read_bytes()
    summary = verify(json.loads(raw))
    for m in lab.MODES:
        rows = [entry["methods"][m] for entry in summary.values()]
        print(
            m,
            [r["visible"] for r in rows],
            sum(r["public"] for r in rows),
            sum(r["private"] for r in rows),
            max(r["gap"] for r in rows),
        )
    if accept:
        lab.REPORT.write_bytes(raw)
