"""Reconcile enrollment, later prices, fee restoration, funding, and allocation baselines."""

import argparse
import json
from datetime import date
from itertools import pairwise
from pathlib import Path

from . import catch_renew_firstbasket_history as previous
from . import catch_renew_firstcover_history_controls as control

second, first, sim, need = control.second, control.first, control.sim, control.need
ROOT, FEE, add = sim.ROOT, sim.FEE, previous.add
OUT = ROOT / "results/catch-renew-firstcover-history.json"
RAW = OUT.parent / "measured" / OUT.name
RESERVE = RAW.with_name("catch-renew-firstcover-history-reserve.json")
CONTROLS = RAW.with_name("catch-renew-firstcover-history-controls.json")
PINS = (
    "80d4b70a9402a7fe3ceecc81f8ee5e199ef4fe9d5327cc63d523b20518bcb68d",
    "24153144ccb91961d81850f812a802ddc6d248d1d54b1f71d5ccacdf14fd0c8e",
    "b17156425f38cd9974ba649ae955a7bf26cb9d89860951b3f7dfa5eaf930a7a4",
)


def shape(raw, ref):
    if isinstance(ref, dict):
        need(type(raw) is dict and raw.keys() == ref.keys())
        for k, v in ref.items():
            shape(raw[k], v)
    elif type(ref) is list:
        need(type(raw) is list and len(raw) == len(ref))
        for actual, expected in zip(raw, ref, strict=True):
            shape(actual, expected)
    else:
        need(type(raw) is int and raw >= 0)


def reconcile(rule, n, free, base):
    v, m = rule["outcomes"], rule["methods"]
    ok = v["equal"] + v["under"]
    above = v["overBudget"] + v["budgetOnly"]
    need(n == ok + above and v["totalJump"] >= above)
    need(v["eligibleWaive"] + v["goodsUpWithLostFree"] == v["becamePaid"] <= free)
    need(v["cheaperOver"] <= m["bridge"]["restored"])
    need(v["dearerBelow"] <= v["under"])
    if base:
        need(
            v["goodsUpWithLostFree"] == 0
            and v["cheaperOver"] == m["bridge"]["restored"]
        )
    for name, d in m.items():
        need(d["kept"] == ok + d["restored"] - d["broken"])
        need(d["restored"] <= min(d["grants"], above))
        need(d["broken"] <= min(d["netLoss"], ok))
        need(d["grants"] <= n and d["grants"] <= d["amount"] <= d["grants"] * FEE)
        if name == "net300":
            need(d["extra"] == (FEE - 300) * d["netLoss"])
        else:
            need(d["netLoss"] == d["extra"] == 0)
        if name.startswith(("coupon", "net")):
            need(d["grants"] == n)
        elif name == "waive":
            need(d["grants"] == v["eligibleWaive"] and d["amount"] == d["grants"] * FEE)
        else:
            need(d["grants"] == d["restored"] and d["amount"] <= v["totalJump"])
    need(m["bridge"]["restored"] == m["waive"]["restored"])
    need(m["bridge"]["amount"] <= m["waive"]["amount"])
    need(m["bridge"]["restored"] <= m["total700"]["restored"])
    for k in [300, 700]:
        net = m[f"net{k}"]
        fixed = m[f"coupon{k}"]
        short = m[f"total{k}"]
        need(net["amount"] == fixed["amount"] <= n * k)
        need(net["restored"] <= fixed["restored"] == short["restored"])
        need(short["amount"] <= fixed["amount"])
    low = money = 0
    for k in [100, 300, 700]:
        d = m[f"total{k}"]
        extra = d["restored"] - low
        need(extra >= 0 and extra <= d["amount"] - money <= k * extra)
        low, money = d["restored"], d["amount"]
    for rate, part in rule["places"].items():
        target = part["choices"]["original"]["allocated"]
        need(part["oracle"] <= min(target, m["bridge"]["restored"]))
        need(target <= free * int(rate) // 100)
        for choice in part["choices"].values():
            need(choice["allocated"] == target and choice["restored"] <= part["oracle"])
            need(
                choice["restored"]
                <= choice["amount"]
                <= min(m["bridge"]["amount"], choice["restored"] * FEE)
            )


def funding(first_row, second_row):
    base = first_row["rules"]["base"]
    voucher = second_row["coupons"]
    necessary = base["methods"]["total700"]
    need(voucher["orders"] == necessary["restored"])
    need(
        voucher["needed"]
        == necessary["amount"]
        <= voucher["steps"]
        <= voucher["full"]
        <= base["methods"]["coupon700"]["amount"]
    )
    free = first_row["sample"]["free"]
    caps = second_row["caps"]
    for field in ("exposed", "exact"):
        need(caps["5000"]["bounds"][field] <= caps["5500"]["bounds"][field])
    for cap, part in caps.items():
        f = part["bounds"]
        need(f["free"] == free and f["unfiltered"] == FEE * free)
        need(f["filtered"] == FEE * f["exposed"] <= f["unfiltered"])
        need(f["exposed"] <= f["exact"] <= f["filtered"])
        for threshold, r in part["risk"].items():
            need(
                r["breaches"]
                <= r["shortage"]
                <= r["breaches"] * min(FEE, max(0, int(threshold) - int(cap)))
            )
            total = r["backed"] + r["breaches"]
            need(
                total
                == sum(
                    caps["5500"]["risk"][threshold][k] for k in ("breaches", "backed")
                )
            )
            if threshold != "5001":
                rule = first_row["rules"]["base" if threshold == "5000" else "higher"]
                need(total == rule["methods"]["bridge"]["restored"])
        rule = first_row["rules"]["base" if cap == "5000" else "higher"]
        need(rule["methods"]["bridge"]["amount"] <= f["exact"])
        for rate, by_rate in part["allocation"].items():
            fixed = rule["places"][rate]["choices"]
            need(by_rate["pool"] == fixed["original"]["allocated"] * FEE)
            for name, item in by_rate["choices"].items():
                need(
                    item["restored"]
                    <= item["funded"]
                    <= by_rate["choices"]["least"]["funded"]
                    <= f["exposed"]
                )
                need(
                    item["restored"]
                    <= item["amount"]
                    <= item["reserved"]
                    <= min(by_rate["pool"], f["exact"])
                )
                need(item["funded"] <= item["reserved"] <= item["funded"] * FEE)
                need(item["restored"] <= part["risk"][cap]["backed"])
                if name in fixed:
                    need(item["restored"] >= fixed[name]["restored"])


def check_size(raw, reserve, old):
    shape(raw, first.record())
    shape(reserve, second.record())
    need(raw["truth"] == old["truth"])
    candidates = sum(old["truth"][1:])
    need(raw["lost"][0] <= raw["lost"][1])
    margins = []
    for lag, row in sorted(raw["next"].items()):
        s = row["sample"]
        need(s["candidates"] + raw["lost"][int(lag) - 1] == candidates)
        need(s["candidates"] == s["ready"] + s["off"] + s["unknown"])
        need(s["free"] <= s["candidates"])
        for name, r in row["rules"].items():
            reconcile(r, s["ready"], s["free"], name == "base")
        a, b = (row["rules"][key]["outcomes"] for key in ("base", "higher"))
        need(b["overBudget"] >= a["overBudget"])
        need(b["under"] + b["equal"] <= a["under"] + a["equal"])
        margins.append(
            [
                a["equal"] + a["under"],
                a["budgetOnly"],
                a["overBudget"],
                s["off"],
                s["unknown"],
            ]
        )
        funding(row, reserve[lag])
    need([sum(col) for col in zip(*raw["paired"], strict=True)] == margins[1])
    need(
        all(
            sum(row) <= margin
            for row, margin in zip(raw["paired"], margins[0], strict=True)
        )
    )


def audit_controls(raw, reserve, controls, n_files):
    shape(controls, {str(l): control.blank() for l in first.LAGS})
    for lag, cohorts in controls.items():
        full = cohorts["all"]
        base = raw["next"][lag]["rules"]["base"]
        cap = reserve[lag]["caps"]
        need(full["free"] == cap["5000"]["bounds"]["free"])
        need(full["exposed"] == cap["5000"]["bounds"]["exposed"])
        need(full["recoverable"] == base["methods"]["bridge"]["restored"])
        for h in ("5000", "5500"):
            need(full["reserve"][str(int(h) - first.FREE)] == cap[h]["bounds"]["exact"])
        for k, selection in full["places"].items():
            before = base["places"][k]["choices"]
            need(before["original"]["allocated"] == selection["slots"])
            need(all(selection[r] == before[r]["restored"] for r in first.RANKS))
        for kind, row in cohorts.items():
            step = 1 if kind == "all" else first.GAP + max(first.LAGS) + 1
            need(
                row["cells"]
                == len(sim.WIDTHS) * len(range(0, n_files - first.GAP - int(lag), step))
            )
            need(row["recoverable"] <= row["exposed"] <= row["free"] <= full["free"])
            money = [row["reserve"][str(h)] for h in control.HEADROOM]
            need(money[-1] <= FEE * row["free"])
            need(all(a <= b for a, b in pairwise(money)))
            for selection in row["places"].values():
                n = min(row["recoverable"], selection["slots"])
                need(
                    selection["blindMicro"]
                    <= selection["screenedMicro"]
                    <= control.UNITS * n
                )
                need(all(selection[k] <= n for k in first.RANKS))


def summarize(raw, reserve, controls):
    prior = previous.frozen()[0]["markets"]
    for r, source in zip(
        (raw, reserve, controls), (first, second, control), strict=True
    ):
        need(r["sources"] == source.pins() and r["markets"].keys() == prior.keys())
    all_rows = []
    costs = []
    check = []
    split = {}
    widths = {str(w): [] for w in sim.WIDTHS}
    files = lines = 0
    dates = first.data.files()
    for key, m in raw["markets"].items():
        ref = prior[key]
        need(
            m["files"] == ref["files"] == len(dates[key]) and m["lines"] == ref["lines"]
        )
        files += m["files"]
        lines += m["lines"]
        days = [date.fromisoformat(r["day"]).toordinal() for r in dates[key]]
        need(
            m["days"]
            == {
                str(l): sorted(
                    {days[i + l] - days[i] for i in range(first.GAP, len(days) - l)}
                )
                for l in first.LAGS
            }
        )
        rs = reserve["markets"][key]
        cs = controls["markets"][key]
        need(m["stores"].keys() == ref["stores"].keys() == rs.keys() == cs.keys())
        for name, parts in m["stores"].items():
            need(parts.keys() == rs[name].keys() == widths.keys())
            for w, part in parts.items():
                check_size(part, rs[name][w], ref["stores"][name]["sizes"][w])
                all_rows.append(part)
                costs.append(rs[name][w])
                widths[w].append(part)
            audit_controls(
                add(list(parts.values())),
                add(list(rs[name].values())),
                cs[name],
                m["files"],
            )
            check.append(cs[name])
            split[key + "-" + name] = cs[name]["1"]["all"]
    need(files == 119 and lines == 4710986)
    return {
        "sources": list(PINS),
        "files": files,
        "lines": lines,
        "days": {k: m["days"] for k, m in raw["markets"].items()},
        "all": add(all_rows),
        "estimated": add(costs),
        "controls": add(check),
        "byFirstObservation": split,
        "bySize": {
            k: {lag: item["rules"]["base"] for lag, item in add(rows)["next"].items()}
            for k, rows in widths.items()
        },
        "scope": "Synthetic fixed watches, overlapping windows, AUD cents. Hypothetical free-shipping rules and support at the next listing. No measured delivery times, actual orders, adoptions or seller spending.",
    }


def frozen():
    values = []
    for path, digest in zip((RAW, RESERVE, CONTROLS), PINS, strict=True):
        need(sim.SHA(path) == digest)
        values.append(json.loads(path.read_bytes()))
    return values


def check():
    result = summarize(*frozen())
    need(result == json.loads(OUT.read_bytes()))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, metavar="ARCHIVES")
    args = p.parse_args()
    result = check()
    if args.raw:
        for module, expected in zip((first, second, control), frozen(), strict=True):
            need(module.capture(args.raw) == expected)
    print(
        "FirstCover", result["files"], result["lines"], sum(result["all"]["truth"][1:])
    )
    for lag, d in result["estimated"].items():
        print(lag, d["coupons"], d["caps"]["5000"]["bounds"])


if __name__ == "__main__":
    main()
