"""Same product through two web pages and four receiver policies on eight private screens."""

import argparse
import io
import json
import os
import sqlite3
import subprocess
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.native_trials import now
from pilot.display import grade
from tools import skill_kit

from .prices import require
from .probe import guest
from .reader import price_of
from .screen import Session, decode, encode
from .skill_trial import compact, quote
from .sweep_wire import Link, origin, render, response

ROOT = skill_kit.ROOT
REPORT = ROOT / "results/receipt-woo.json"
CASES = (
    "clean",
    "pipe",
    "transfer",
    "ack",
    "higher",
    "later",
    "stop",
    "expire",
    "ack",
    "transfer",
    "pipe",
    "high",
    "later",
    "clean",
    "transfer",
    "pipe",
)
METHODS = ("once", "journal", "replay", "guarded")
KEYS = tuple(m + suffix for m in METHODS for suffix in ("", "_data"))
PRIMARY = {"clean", "pipe", "transfer", "ack", "later"}
DEADLINE = 4000


def invoke(script, root, action, *, handoff=False, broken=False, ack=None):
    command = [sys.executable, "-I", "-B", str(script), action, "--dir", str(root)]
    if action == "start":
        command += ["--approved"] + (["--handoff"] if handoff else [])
    raw = (ack + "\n").encode("ascii") if ack else b""
    if broken:
        read, write = os.pipe()
        os.close(read)
        try:
            p = subprocess.run(
                command,
                input=raw,
                cwd=root.parent,
                stdout=write,
                stderr=subprocess.PIPE,
                timeout=4,
                check=False,
            )
        finally:
            os.close(write)
        require(
            p.returncode != 0 and b"BrokenPipeError" in p.stderr, "No output failure"
        )
        return {"status": "broken"}
    p = subprocess.run(
        command, cwd=root.parent, input=raw, capture_output=True, timeout=4, check=True
    )
    require(not p.stderr, "Unexpected diagnostic")
    return json.loads(p.stdout)


def accept(root, receipt, deduplicate):
    # Each attempt opens a NEW connection. The durable constraint belongs to
    # the receiver, and only covers its insert, never the subsequent D-Bus call.
    with closing(sqlite3.connect(root / "accepted.db")) as db, db:
        db.execute(
            "create table if not exists inbox(receipt text unique,total integer)"
        )
        return (
            db.execute(
                "insert into inbox values(?,?) on conflict(receipt) do nothing",
                (receipt if deduplicate else None, 90000),
            ).rowcount
            == 1
        )


def stage(script, root, method, case, step, base):
    first = not step
    start = now() - base
    saved = root / "saved.json"
    out = invoke(script, root, "check", broken=first and case == "pipe")
    key = out.get("id", "single")
    if "id" in out:
        path = root / "first.key"
        if path.exists():
            require(path.read_text() == key, "ID changed")
        else:
            path.write_text(key)
    trace = {
        "start": start,
        "end": now() - base,
        "check": out["status"],
        "used": "none",
    }
    if out["status"] == "stopped":
        return trace, None
    if method == "journal":
        if out["status"] == "candidate":
            saved.write_bytes(compact(out))
        elif saved.exists():
            out = json.loads(saved.read_bytes())
    if out["status"] not in ("candidate", "ready"):
        return trace, None
    require(out["total_krw"] == 90000, "Unexpected synthetic amount")
    if now() >= out["until"] * 1000:
        trace["used"] = "expired"
    elif first and case in {"transfer", "higher", "stop", "expire"}:
        trace["used"] = "held"
    else:
        inserted = accept(root, key, method != "replay")
        trace["used"] = "insert" if inserted else "duplicate"
        trace["stored"] = now() - base
        trace["until"] = out["until"] * 1000 - base
        if method in ("replay", "guarded") and not (first and case == "ack"):
            return trace, key
    return trace, None


def wait(zero, delta=0):
    time.sleep(max(0, (zero + delta - now()) / 1000))


def capture(ask, web, key, until):
    stamp = now() // 1000
    raw = ask("pages", ids=[key])
    pages = {
        "/grid" + suffix: response(render(raw, bool(suffix)), True)
        for suffix in ("", "_data")
    }
    web.edition = stamp, until, pages
    docs = {}
    loads = []
    with ExitStack() as stack:
        for path in pages:
            link = Link(stack, web.server_port)
            items, sizes = link.read(path, [(key, "UTC")])
            require(items == [[key, "UTC", 100000, 1]], "Bad public price")
            docs[path] = {
                "market": "lab-kr",
                "format": "ow-lab/1",
                "currency": "KRW",
                "observed": stamp,
                "until": until,
                "items": items,
            }
            loads.append(sizes)
    return docs, loads


def score(row, samples, key):
    case = row["case"]
    end = row["cutoff"] if case in ("expire", "higher") else DEADLINE
    revoked = row["stop"][key] if case == "stop" else None
    start = row["cart"][int(case == "later")]["time"]
    return grade(
        samples=decode(samples),
        start=start,
        end=end,
        eligible=case != "high",
        revoked=revoked,
        max_gap=100,
    )


def study(ask, key, web, session, pool, script, root, case):
    identity = {"market": "lab-kr", "id": key, "sku": "UTC", "buyer": "lab"}
    ask("terms", before_coupon=case not in ("later", "high"))
    baseline = guest(ask, key)
    require(price_of(baseline) == 140000, "Bad enrollment price")

    def start(k):
        dest = root / k
        dest.mkdir(mode=0o700, parents=True)
        (dest / "request.json").write_bytes(
            compact(dict(identity, limit_krw=90000, until=now() // 1000 + 60))
        )
        require(
            invoke(
                script, dest, "start", handoff=k.split("_")[0] in ("replay", "guarded")
            )
            == {"status": "active"},
            "Enrollment failed",
        )

    list(pool.map(start, KEYS))
    base = (now() // 1000 + 1) * 1000
    if base - now() < 550:
        base += 1000
    cutoff = 2000 if case == "expire" else DEADLINE
    until = (base + cutoff) // 1000
    session.start(base // 1000, KEYS, coverage_ms=DEADLINE)
    wait(base)
    ask("update", id=key, price=100000)
    docs, loads = capture(ask, web, key, until)
    row = {
        "case": case,
        "cutoff": cutoff,
        "baseline": price_of(baseline),
        "http": loads,
        "cart": [],
        "stop": {},
        "calls": [],
    }
    for step in range(2):
        if step:
            wait(base, 1820)
            if case in ("higher", "later"):
                if case == "higher":
                    row["cutoff"] = now() - base
                ask("terms", before_coupon=case == "later")
            if case == "stop":

                def stop(k):
                    require(
                        invoke(script, root / k, "stop") == {"status": "stopped"},
                        "Not stopped",
                    )
                    return now() - base

                row["stop"] = dict(zip(KEYS, pool.map(stop, KEYS), strict=True))
        raw = guest(ask, key)
        at = now()
        row["cart"].append(
            {"time": at - base, "total": price_of(raw), "shipping": raw["shipping"]}
        )
        # Keep the first expired files for the deadline control. The stored
        # price is still low, but the lab grant is over.
        if not step or case != "expire":
            for k in KEYS:
                if not step:
                    (root / k / "prices.json").write_bytes(
                        compact(docs["/grid" + ("_data" if "_" in k else "")])
                    )
                private = dict(quote(raw, step + 1, at // 1000, identity), until=until)
                (root / k / "cart.json").write_bytes(compact(private))
        wait(base, 2300 if step else 740)
        jobs = {
            k: pool.submit(stage, script, root / k, k.split("_")[0], case, step, base)
            for k in KEYS
        }
        calls = {}
        acknowledgements = {}
        for k, screen in zip(KEYS, session.screens, strict=True):
            trace, ack = jobs[k].result()
            calls[k] = trace
            if trace["used"] == "insert":
                offered = now() - base
                require(
                    offered + 620 < trace["until"], "Insufficient remaining test time"
                )
                trace["requested"] = offered
                screen.send("woo_exact", timeout=430)
            if ack:
                acknowledgements[k] = pool.submit(
                    invoke, script, root / k, "ack", ack=ack
                )
        for k, job in acknowledgements.items():
            calls[k]["ack"] = job.result()["status"]
        row["calls"].append(calls)
    wait(base, DEADLINE)
    ask("update", id=key, price=150000)
    require(price_of(guest(ask, key)) == 140000, "Failed to restore")
    session.thread.join(timeout=2)
    require(not session.thread.is_alive(), "Observer stalled")
    if session.error:
        raise session.error
    row["screens"] = {}
    for k, trace in zip(KEYS, session.traces, strict=True):
        samples = encode(trace)
        row["screens"][k] = {"samples": samples, "score": score(row, samples, k)}
    return row


def collect():
    from .runtime import store

    with store(bytecode=True) as ask, ExitStack() as stack, TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        with zipfile.ZipFile(io.BytesIO(skill_kit.package())) as z:
            z.extractall(root)
        script = root / "offerwatch/scripts/watch.py"
        key = ask("seed", items=[{"sku": "UTC", "price": 150000}], before_coupon=True)[
            "ids"
        ]["UTC"]
        session = Session(stack)
        pool = stack.enter_context(ThreadPoolExecutor(8))
        web = stack.enter_context(origin())
        rows = []
        for i, case in enumerate(CASES):
            row = study(ask, key, web, session, pool, script, root / str(i), case)
            rows.append(row)
            print(
                case,
                [x["score"]["outcome"] for x in row["screens"].values()],
                flush=True,
            )
            session.screens.append(session.screens.pop(0))
            (ROOT / "artifacts/receipt-progress.json").write_bytes(compact(rows))
        return {
            "versions": ask("versions"),
            "orders": ask("orders")["count"],
            "rows": rows,
        }


def expected(case, method, second):
    """Independent two-step fault schedule. A price change cannot alter a past record."""
    handoff = method in ("replay", "guarded")
    fresh = "ready" if handoff else "candidate"
    if case == "high" or (case == "later" and not second):
        return "above_limit", "none"
    if not second:
        if case == "pipe":
            return "broken", "none"
        return fresh, ("insert" if case in ("clean", "ack") else "held")
    if case == "later":
        return fresh, "insert"
    if case == "stop":
        return "stopped", "none"
    if method == "journal":
        effect = {
            "clean": "duplicate",
            "ack": "duplicate",
            "higher": "insert",
            "transfer": "insert",
            "expire": "expired",
        }
        return "repeat", effect.get(case, "none")
    if method == "once" or case == "clean":
        return "repeat", "none"
    if case in ("expire", "higher"):
        return ("stale" if case == "expire" else "above_limit"), "none"
    return "ready", ("duplicate" if case == "ack" and method == "guarded" else "insert")


def verify(report):
    require(
        report["orders"] == 0 and tuple(r["case"] for r in report["rows"]) == CASES,
        "Invalid panel",
    )
    summary = {
        k: {
            "success": 0,
            "primary": 0,
            "unknown": 0,
            "wrong": 0,
            "repeated": 0,
            "shown": 0,
            "acks": 0,
            "duplicate_keys": 0,
        }
        for k in KEYS
    }
    for row in report["rows"]:
        case = row["case"]
        require(
            row["baseline"] == 140000
            and len(row["http"]) == 2
            and all(l[0] == 200 and min(l) > 0 for l in row["http"]),
            "Missing input",
        )
        require(
            len(row["calls"]) == 2 and set(row["screens"]) == set(KEYS),
            "Missing channels",
        )
        require(
            len(row["cart"]) == 2 and (case == "stop" or not row["stop"]),
            "Missing carts",
        )
        for i, c in enumerate(row["cart"]):
            high = (
                case == "high"
                or (case == "later" and i == 0)
                or (case == "higher" and i == 1)
            )
            require(
                c["total"] == (105000 if high else 90000)
                and c["shipping"] == c["total"] - 90000,
                "Incorrect cart",
            )
        require(
            (
                1820 <= row["cutoff"] < row["cart"][1]["time"]
                if case == "higher"
                else row["cutoff"] == (2000 if case == "expire" else DEADLINE)
            )
            and 0 <= row["cart"][0]["time"] < 1820 <= row["cart"][1]["time"] < DEADLINE
            and all(set(group) == set(KEYS) for group in row["calls"])
            and (
                case != "stop"
                or set(row["stop"]) == set(KEYS)
                and all(
                    1820 <= t <= row["cart"][1]["time"] for t in row["stop"].values()
                )
            ),
            "Changed source window",
        )
        for k in KEYS:
            screen = row["screens"][k]
            grade_ = score(row, screen["samples"], k)
            require(grade_ == screen["score"], "Changed grade")
            # A request may fail to render. An earlier or unrelated screen
            # must not be credited to an arm that never made that request.
            requests = [
                step[k]["requested"] for step in row["calls"] if "requested" in step[k]
            ]
            for span in grade_["brackets"]:
                require(any(t <= span["by"] for t in requests), "Unattributed display")
            info = summary[k]
            info["unknown"] += int(not grade_["coverage"])
            if case in PRIMARY:
                info["primary"] += 1
                info["success"] += int(
                    grade_["outcome"] == "hit" and not grade_["flags"]
                )
            info["wrong"] += int(
                grade_["outcome"] in ("late", "unauthorized", "incorrect", "early")
                or any(t.startswith("visible_at_") for t in grade_["flags"])
            )
            info["repeated"] += int("duplicate" in grade_["flags"])
            for i, step in enumerate(row["calls"]):
                call = step[k]
                method = k.split("_")[0]
                check, used = expected(case, method, i)
                fields = {"check", "used", "start", "end"}
                if used in ("insert", "duplicate"):
                    fields.update(("stored", "until"))
                    require(
                        call["end"] <= call["stored"] < call["until"] == DEADLINE,
                        "Wrong source horizon",
                    )
                    if used == "insert":
                        fields.add("requested")
                    if method in ("guarded", "replay") and (i or case != "ack"):
                        fields.add("ack")
                require(
                    (call["check"], call["used"]) == (check, used)
                    and set(call) == fields,
                    "Incorrect receiver path",
                )
                require(
                    row["cart"][i]["time"]
                    <= call["start"]
                    <= call["end"]
                    < (1820 if not i else DEADLINE),
                    "Timing changed",
                )
                require(
                    (call["check"] == "broken") == (case == "pipe" and not i),
                    "Missing process fault",
                )
                if "requested" in call:
                    require(
                        call["used"] == "insert"
                        and call["stored"] <= call["requested"] < call["until"],
                        "Missing accepted insert",
                    )
                    info["shown"] += 1
                if "ack" in call:
                    require(
                        call["ack"] == "accepted"
                        and k.split("_")[0] in ("guarded", "replay"),
                        "Bad acknowledgement",
                    )
                    info["acks"] += 1
                info["duplicate_keys"] += int(call["used"] == "duplicate")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--save", action="store_true")
    group.add_argument("--check", action="store_true")
    save = parser.parse_args().save
    report = collect() if save else json.loads(REPORT.read_bytes())
    summary = verify(report)
    if save:
        REPORT.write_bytes(compact(report) + b"\n")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
