"""Reconstruct public evidence, group decisions and each visible browser card."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstgrant_live as live

OUT = live.ROOT / "results/catch-renew-firstgrant.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "5ebf7dacdb38c45519eb8ea5a436a4903dae1a409fb2ed6e2594bde8968d4074"
need = live.need


def selected(mode, policy, reverse, fault):
    if mode not in ("html-path", "json-path", "known"):
        return []
    if fault == "late":
        return [1, 4, 5]
    if policy == "arrival" and not reverse:
        return [0, 1]
    if policy in ("balanced", "cheapest"):
        return [1, 2, 3]
    return [2, 3, 4, 5]


def remaining(info, rows, counts, reduced=False):
    need(info["revision"] == int(reduced) and info["ttl"] == 10000)
    cap = 1 if reduced else 2
    need(info["leftA"] == cap - sum(live.ROWS[i][0] for i in rows) >= 0)
    need(info["leftB"] == cap - sum(live.ROWS[i][1] for i in rows) >= 0)
    need(info["budgetLeft"] == 5000 - sum(live.ROWS[i][2] for i in rows) >= 0)
    need(info["counts"] == counts)


def verify_board(row):
    board = live.board(row["start"] // 1000, row["deadline"] // 1000)
    mode = row["mode"]
    first = live.book.cut(board, 1)
    if mode == "ends":
        board = first | {
            "to": 2,
            "frames": first["frames"] + [[2, board["frames"][-1][1], 5000, 110000, []]],
        }
    html = mode in ("ends", "html", "html-path")
    if html:
        parts = [live.table.render(d).encode() for d in (first, board)]
    else:
        parts = [live.book.encode(first), live.book.encode(live.book.packet(board, 1))]
    flag = live.sales.note(board, html) if mode.endswith("-path") else b""
    need(row["sizes"] == [len(r) for r in [*parts, flag]])
    grid = []
    for _, _, fee, h, values in live.book.snapshots(board):
        sums = []
        for i in range(6):
            raw = sum(values[n][1] for n in live.items(i))
            sums.append(raw + (fee if raw < h else 0))
        grid.append(sums)
    need(
        grid
        == [[110000] * 6] + ([] if mode == "ends" else [[110001] * 6]) + [[110000] * 6]
    )
    need(row["candidate"] == ([] if mode == "ends" else list(range(6))))
    return flag


def reconcile(row, mode, policy, reverse, fault):
    need(
        [mode, policy, reverse, fault]
        == [row[k] for k in ("mode", "policy", "reverse", "fault")]
    )
    need(row["deadline"] == row["end"]["until"] == (row["start"] // 1000 + 30) * 1000)
    need(row["start"] <= row["entry_time"] <= row["end"]["at"] < row["deadline"])
    flag = verify_board(row)
    ids = list(range(6)) if flag or mode == "known" else []
    if reverse:
        ids.reverse()
    need(row["joined"] == ids)
    chosen = selected(mode, policy, reverse, fault)
    report = row["applied"]
    counts = Counter()
    stops = {}
    for i, record in zip(ids, report["results"], strict=True):
        a, b, c = live.ROWS[i]
        cut = (
            row["entry_time"] + 1800
            if fault in ("fast", "late") and i in (2, 3)
            else row["deadline"]
        )
        t = report["campaign"]["at"]
        need(row["entry_time"] <= t <= row["end"]["at"])
        state = "expired" if t >= cut else "held" if i in chosen else "denied"
        stop = min(cut, t + 10000)
        need(
            record
            == {
                "cart": f"C{i}",
                "a": a,
                "b": b,
                "amount": c,
                "cutoff": cut,
                "expires": stop,
                "state": state,
                "taken": None,
            }
        )
        counts[state] += 1
        stops[i] = stop
    need(counts["expired"] == (2 if fault == "late" else 0))
    if ids:
        remaining(report["campaign"], chosen, counts)
    else:
        need(report == {"results": []})
    drop = (
        [2]
        if fault.startswith("cancel")
        else [4, 5]
        if fault.startswith("less")
        else []
    )
    need(
        row["change"] == ("withdrawn" if 2 in drop else ["C5", "C4"] if drop else None)
    )
    used = [i for i in chosen if i not in drop]
    shown = used if fault.endswith("first") else chosen
    need(len(row["seen"]) == 6 and row["used"] == used)
    need([i for i, c in enumerate(row["seen"]) if c] == shown)
    for i in shown:
        evidence = row["seen"][i]
        fee = live.ROWS[i][2]
        names = " + ".join(live.items(i))
        text = f"재할인 · {names}\n지원 {fee:,}원\n배송 포함 110,000원\n결제 전에 다시 확인하세요"
        need(
            evidence["text"] == text
            and evidence["nodes"] == 1
            and evidence["count"] >= 3
            and 0 < evidence["largest"] <= 200
        )
        need(
            report["campaign"]["at"]
            <= evidence["first"]
            <= evidence["end"] - 400
            < evidence["end"]
            <= row["end"]["at"]
            < stops[i]
        )
        cart = live.sales.SAMPLE["requests"][i]
        need(cart[1:3] == live.ROWS[i][:2] and cart[-1] - fee == cart[-2] == 110000)
    counts.pop("held", None)
    if drop:
        counts["withdrawn" if 2 in drop else "revoked"] = len(drop)
    if used:
        counts["used"] = len(used)
    remaining(row["end"], used, counts, fault.startswith("less"))
    return Counter(
        runs=1,
        opportunities=6,
        candidates=len(row["candidate"]),
        requested=len(ids),
        held=len(chosen),
        shown=len(shown),
        honoured=len(used),
        lostAfter=len(shown) - len(used),
        supportKRW=sum(live.ROWS[i][2] for i in used),
        dual=sum(live.ROWS[i][0] + live.ROWS[i][1] == 2 for i in used),
        publicBytes=sum(row["sizes"]),
    )


def summarize(data):
    need(
        data["sources"] == live.sources()
        and data["version"] == "153.0.8010.12"
        and data["contexts"] == 6
    )
    need(
        json.loads((live.ROOT / "examples/renew-firstgrant/requests.json").read_bytes())
        == live.cli.SAMPLE
    )
    expected = [
        (m, p, reverse, "none")
        for reverse in (False, True)
        for m in (live.MODES[::-1] if reverse else live.MODES)
        for p in (live.cli.core.POLICIES if m.endswith("-path") else ["maximum"])
    ]
    expected.extend(("json-path", "maximum", False, f) for f in live.FAULTS)
    results = {}
    faults = {}
    for row, (m, p, rev, f) in zip(data["runs"], expected, strict=True):
        counts = reconcile(row, m, p, rev, f)
        if f == "none":
            results.setdefault(m + "/" + p, Counter()).update(counts)
        else:
            faults[f] = counts
    return {
        "total": results,
        "controls": faults,
        "scope": "Six synthetic cart models on offline browser contexts. Local campaign use only. No checkout, order, coupon issuance or stock reservation.",
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def check():
    r = summarize(frozen())
    need(r == json.loads(OUT.read_bytes()))
    return r


if __name__ == "__main__":
    print(json.dumps(check()["total"]))
