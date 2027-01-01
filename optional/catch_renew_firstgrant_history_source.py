"""Recover overlapping supported intervals from the existing four seller samples."""

import json
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context
from pathlib import Path

from tools import offerwatch_renew_firstcover_gap as coupon

from . import catch_renew_firstcover_history_source as source

ROOT, sim, need, data = source.ROOT, source.sim, source.need, source.data
FEE, FREE, WIDTHS, GAP = source.FEE, source.FREE, sim.WIDTHS, source.GAP
PLAN = ROOT / "research/catch-renew-firstgrant-history-plan.ko.md"
RULES = {"after": (FREE, False), "before": (FREE, True), "higher": (5500, False)}
POLICIES = ("least", "gap", "selected")


def pins():
    return {
        "plan": sim.SHA(PLAN),
        "source": sim.SHA(Path(__file__)),
        "coupon": sim.SHA(Path(coupon.__file__)),
        "history": source.pins(),
    }


def rule():
    return {
        "above": 0,
        "paidBefore": 0,
        "policy": {
            k: data.tally("amount coupons wins dearer missed lostShipping")
            for k in POLICIES
        },
    }


def bucket():
    return {
        "reasons": [0] * 4,
        "status": data.tally("ready off unknown censored"),
        "rules": {k: rule() for k in RULES},
    }


def cost(group, goods, quote, threshold, before):
    current = sim.shipping(goods, threshold)
    if current <= quote:
        return 0
    group["above"] += 1
    group["paidBefore"] += int(goods < threshold)
    options = coupon.compare(goods, threshold, FEE, before, quote, FEE)
    least = options["least"]
    need(least["within"] == (least["coupon"] > 0))
    for name in POLICIES:
        pick = options[name]
        reduction = min(pick["coupon"], goods)
        outcome = (
            sim.shipping(goods - reduction, threshold)
            if not before
            else current - reduction
        )
        need(pick["total"] == outcome and pick["within"] == (outcome <= quote))
        if pick["within"]:
            need(least["within"] and least["coupon"] <= reduction)
        if before:
            need(pick["within"] == (current - quote <= FEE))
        row = group["policy"][name]
        row["amount"] += reduction
        row["coupons"] += int(reduction > 0)
        row["wins"] += int(outcome <= quote)
        row["dearer"] += int(outcome > current)
        row["missed"] += int(least["within"] and outcome > quote)
        row["lostShipping"] += int(
            not before and goods >= threshold > goods - reduction
        )
    return least["coupon"]


def cohort(histories, day, has_following, summary):
    eligible = [line for line in histories if line[day] > 0]
    events = []
    for width in WIDTHS:
        report = summary[str(width)]
        for start in range(0, len(eligible) - width + 1, width):
            group = eligible[start : start + width]
            series = sim.full(
                zip(*(row[day : day + GAP + 1] for row in group), strict=True)
            )
            reason, offer = source.candidate(series)
            report["reasons"][reason] += 1
            if offer is None:
                continue
            if not has_following:
                report["status"]["censored"] += 1
                continue
            new = source.later(group, day + GAP + 1)
            kind = "off" if new == data.OFF else "unknown" if new <= 0 else "ready"
            report["status"][kind] += 1
            if new <= 0:
                continue
            amounts = [
                cost(report["rules"][name], new, offer.quote, limit, before)
                for name, (limit, before) in RULES.items()
            ]
            if any(amounts):
                events.append([start, width, *amounts])
    return events


def analyze(tables):
    histories = sim.project(tables)
    cells = []
    summary = {str(k): bucket() for k in WIDTHS}
    for day in range(len(tables) - GAP):
        later = day + GAP + 1 < len(tables)
        entries = cohort(histories, day, later, summary)
        if later:
            cells.append(entries)
    return {"sizes": summary, "requests": cells}


def study(name, files, root):
    wool = name == "wool"
    stores = (1002, 1003) if wool else (0, 205)
    panels = {s: [] for s in stores}
    audits = {s: data.tally("rows badKey duplicates empty") for s in stores}
    days = [date.fromisoformat(row["day"]).toordinal() for row in files]
    need(days == sorted(set(days)))
    lines = 0
    for meta in files:
        current, n = data.panel(root, meta, wool, stores, audits)
        lines += n
        for s in stores:
            panels[s].append(current[s])
    return {
        "lines": lines,
        "files": len(files),
        "days": sorted({days[i + 1] - days[i] for i in range(GAP, len(days) - 1)}),
        "stores": {str(s): analyze(panels.pop(s)) for s in stores},
    }


def capture(root):
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        tasks = {k: pool.submit(study, k, v, root) for k, v in data.files().items()}
        return {"sources": pins(), "markets": {k: v.result() for k, v in tasks.items()}}


if __name__ == "__main__":
    print(
        json.dumps(capture(ROOT / "artifacts"), sort_keys=True, separators=(",", ":"))
    )
