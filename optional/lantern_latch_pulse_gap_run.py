"""Two witnessed WooCommerce windows and four isolated, rotating Xvfb watchers."""

import gzip
import json
import os
import re
import struct
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from . import lantern_latch_pulse_pace_screen_run as lab
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

old, p, paths, rec = lab.old, lab.p, lab.paths, lab.rec
SKUS, SERIES, CAPS, A, AB, H = lab.SKUS, lab.SERIES, lab.CAPS, lab.A, lab.AB, lab.H
ARMS = ("current_html", "window_html", "proof_html", "proof_int")
STEM = "lantern-latch-pulse-gap-screen"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN = f"research/{STEM}-plan.ko.md"
PLAN_SHA = "0fa212c589fd56adf9ff482d14bf115f13bd74512be7009f7cb02d939d6504a3"
PHP = ROOT / "optional/lantern_latch_pulse_gap_shop.php"
NORMAL = (124000, 124000)
CASES = (
    ("ordinary", H, A, NORMAL, "none"),
    ("extension", A, A, NORMAL, "none"),
    ("overlap", A, A, NORMAL, "none"),
    ("restart", A, A, NORMAL, "none"),
    ("both", AB, AB, NORMAL, "none"),
    ("untouched", A, A, NORMAL, "none"),
    ("at_cap", A, A, (100000, 124000), "none"),
    ("mixed", AB, AB, (124000, 100000), "none"),
    *(
        (fault, A, A, NORMAL, fault)
        for fault in ("stock", "withdraw", "expired", "denied")
    ),
)


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    return lab.sources() | {
        path: digest((ROOT / path).read_bytes())
        for path in (
            PLAN,
            "optional/lantern_latch_pulse_gap_run.py",
            str(PHP.relative_to(ROOT)),
        )
    }


def call(site, *args):
    """The explicit restoration has no Woo sale dates, unlike the scheduled edits."""
    need(site.root.parent == Path("/tmp") and site.root.name.startswith("ow-wc-"))
    info = site.root.stat()
    need(info.st_uid == os.getuid() and info.st_mode & 0o777 == 0o700)
    need(site.site == site.root / "wordpress")
    need(site.env["OW_LAB"] == str(site.root) and site.root.resolve() == site.root)
    raw = site.run(
        old.shop.wp.PHAR,
        "--skip-packages",
        "--no-color",
        "eval-file",
        PHP,
        *map(str, args),
        guest=True,
    )
    need(0 < len(raw) < 1024)
    doc = json.loads(raw)
    need(type(doc["at"]) is int and doc["at"] > 0)
    need(type(doc["until"]) is int and doc["until"] >= 0)
    return doc


def quotes(site, workers):
    jobs = {k: workers.submit(rec, call, site, "quote", k) for k in SKUS}
    return {k: j.result() for k, j in jobs.items()}


def proof(carts, end, begin):
    """Trusted store only. No caps or watch identities are supplied to the seller."""
    if not carts:
        return {}
    need(set(carts) == set(SKUS))
    result = {}
    for k, (start, q, stop) in carts.items():
        need(q["sku"] == k and q["currency"] == "KRW" and q["stock"] is True)
        need(type(q["quantity"]) is int and q["quantity"] == 1)
        need(all(type(q[f]) is int for f in ("at", "end", "unit", "fee", "total")))
        need(q["unit"] > 0 and q["fee"] == 4000 and q["unit"] + 4000 == q["total"])
        need(end < start <= q["at"] <= q["end"] <= stop < begin)
        result[k] = (q["end"], q["total"])
    return result


def encode(arm, at, until, begin, prices, witness):
    need(arm in ARMS and set(prices) == set(SKUS))
    need(type(at) is type(until) is int and 0 < at < until < 253402300800000)
    p.totals(prices)
    head = struct.pack(">QQ", at, until)
    if arm == "current_html":
        return head + paths.encode("current_html", prices)
    need(type(begin) is int and 0 < begin <= at)
    if arm == "window_html":
        witness = {}
    if witness:
        need(set(witness) == set(SKUS))
        for u, value in witness.values():
            need(type(u) is type(value) is int and 0 < u < begin and 0 < value < 2**32)
    if arm == "proof_int":
        need(all(x < 2**32 for x in prices.values()))
        return (
            head
            + struct.pack(">QII", begin, *(prices[k] for k in SKUS))
            + b"".join(struct.pack(">QI", *witness[k]) for k in SKUS if witness)
        )
    label = f"<p>행사 시작 {begin} 종료 {until} (UTC ms)</p>"
    if witness:
        label += "<table><tr><th>상품</th><th>중간 장바구니 확인 (UTC ms)</th><th>배송 포함 원</th></tr>"
        label += (
            "".join(
                f"<tr><td>{k}</td><td>{witness[k][0]}</td><td>{witness[k][1]:,}</td></tr>"
                for k in SKUS
            )
            + "</table>"
        )
    return head + paths.encode("current_html", prices) + label.encode()


def decode(arm, raw):
    need(arm in ARMS and type(raw) is bytes and 16 < len(raw) <= p.LIMIT)
    at, until = struct.unpack(">QQ", raw[:16])
    body = raw[16:]
    begin, witness = None, {}
    if arm == "proof_int":
        need(len(body) in (16, 40))
        begin, a, b = struct.unpack(">QII", body[:16])
        prices = dict(zip(SKUS, (a, b), strict=True))
        if len(body) > 16:
            witness = dict(zip(SKUS, struct.iter_unpack(">QI", body[16:]), strict=True))
    else:
        table, sep, extra = body.partition(b"<p>")
        prices = paths.decode("current_html", table)
        if arm != "current_html":
            match = re.match(r"행사 시작 ([0-9]{1,15}) ", extra.decode())
            need(sep and match)
            begin = int(match[1])
            rows = re.findall(
                rb"<tr><td>(SKU[0-9]{4})</td><td>([0-9]{1,15})</td><td>([0-9,]{1,15})</td></tr>",
                extra,
            )
            witness = {
                k.decode(): (int(u), int(v.replace(b",", b""))) for k, u, v in rows
            }
    need(encode(arm, at, until, begin, prices, witness) == raw)
    return at, until, begin, prices, witness


def receive(arm, db, t, raw):
    start = old.now()
    compressed = gzip.compress(raw, compresslevel=6, mtime=0)
    data = gzip.decompress(compressed) if len(compressed) < len(raw) else raw
    at, until, begin, prices, witness = decode(arm, data)
    need(at <= start < until)
    if t == 1:
        need(not witness)
        reply = paths.apply("current_html", db, prices, SERIES, CAPS, t, at, 0)
        with p.locked(db, "agent") as state:
            state["until"] = until
    else:
        with p.locked(db, "agent") as state:
            need(t == 2 and state["series"] == SERIES and state["head"][0] == 1)
            need(
                not state.get("closed")
                and not state["pending"]
                and state["head"][1] < at
            )
            distinct = begin is not None and begin > state["until"]
            if witness:
                need(all(state["until"] < u < begin for u, _ in witness.values()))
            # Origin 2 labels the second publication, not an inferred transition time.
            pending = {
                k: {"total": prices[k], "through": 2, "origin": 2}
                for k, cap in state["caps"].items()
                if prices[k] <= cap
                and (
                    state["prices"][k] > cap
                    or (arm == "window_html" and distinct)
                    or (k in witness and witness[k][1] > cap)
                )
            }
            state.update(
                prices=prices,
                head=p.checkpoint(SERIES, t, at, prices),
                pending=pending,
                until=until,
            )
            reply = p.reply(state, "updated")
    return {
        "start": start,
        "end": old.now(),
        "reply": reply,
        "raw": len(raw),
        "gzip": len(compressed),
        "sha256": digest(raw),
    }


def sync(locations, t, edit, witness):
    board = {k: sum(edit["items"][k][:2]) for k in SKUS}
    return {
        arm: receive(
            arm,
            db,
            t,
            encode(arm, edit["at"], edit["until"], edit["begin"], board, witness),
        )
        for arm, (db, _, _) in locations.items()
    }


def run_case(site, workers, screens, i, name, first, last, regular, fault):
    locations = {}
    for j, arm in enumerate(ARMS):
        idx = (i + j) % 4
        locations[arm] = (site.dir / f"private-{i}-{arm}.db", screens[idx], idx)
    row = {"case": name, "middle": {}}
    old.until((old.now() // 1000 + 1) * 1000 + 10)
    row["initial"] = rec(call, site, "edit", "first", *first, *regular)
    initial = row["initial"][1]
    row["initial_carts"] = quotes(site, workers)
    need(
        all(
            q[1]["total"] == sum(initial["items"][k][:2])
            for k, q in row["initial_carts"].items()
        )
    )
    row["init"] = sync(locations, 1, initial, {})
    if i < 3:
        old.until(initial["begin"] + 1010)
    else:
        old.until(initial["until"] + 10)
        if name != "untouched":
            row["restore"] = rec(call, site, "edit", "restore", *first, *regular)
        row["middle"] = quotes(site, workers)
        old.until((old.now() // 1000 + 1) * 1000 + 10)
    mode = "extend" if name == "extension" else "new"
    row["final"] = rec(call, site, "edit", mode, *last, *regular)
    final = row["final"][1]
    need((final["begin"] > initial["until"]) == (i >= 3))
    witness = proof(row["middle"], initial["until"], final["begin"])
    row["sync"] = sync(locations, 2, final, witness)
    if fault == "stock":
        row["override"] = rec(call, site, "edit", "stock", *last, *regular)
    if fault == "withdraw":
        row["withdraw"] = {k: rec(p.withdraw, loc[0]) for k, loc in locations.items()}
    row["carts"] = quotes(site, workers)
    if fault == "expired":
        old.until(final["until"] + 10)
    request = {
        "series": SERIES,
        "through": 2,
        "deadline": final["until"],
        "carts": {k: v[1] for k, v in row["carts"].items()},
    }
    row["screens"] = lab.monitor(workers, locations, ARMS, request, fault)
    print(
        name, witness, [k for k, v in row["screens"].items() if v["notify"]], flush=True
    )
    return row


def measure():
    sig = sources()
    with (
        patch.dict(old.base.display.PANEL, old.PANELS),
        patch.object(old.prev, "PANELS", old.PANELS),
        ExitStack() as stack,
    ):
        screens = [stack.enter_context(old.base.display.desktop()) for _ in ARMS]
        for screen in screens:
            old.prev.calibrate(screen)
        with old.lab.isolated() as site, ThreadPoolExecutor(4) as workers:
            result = {
                "sources": sig,
                "templates": [s.templates for s in screens],
                "before": old.command(site, old.COUNT),
            }
            result["cases"] = [
                run_case(site, workers, screens, i, *case)
                for i, case in enumerate(CASES)
            ]
            result["after"] = old.command(site, old.COUNT)
            need(result["before"] == result["after"] and not result["after"]["orders"])
    need(sig == sources())
    return result


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))
