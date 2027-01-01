"""Interrupt a local renderer after a successful, durable receiver handoff."""

import argparse
import gzip
import io
import json
import re
import subprocess
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from datetime import datetime, timezone
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.native_trials import now
from pilot.display import grade
from tools import skill_kit

from .prices import require
from .probe import guest
from .reader import price_of
from .receipt_trial import invoke, wait
from .screen import Session, decode, encode
from .skill_trial import compact, quote
from .sweep_wire import origin, read_html, render, response

ROOT = skill_kit.ROOT
REPORT = ROOT / "results/resume-woo.json"
CASES = (
    "clean",
    "stored",
    "sleep",
    "unknown",
    "higher",
    "reserved",
    "stop",
    "expire",
    "sleep",
    "stored",
    "unknown",
    "high",
    "done",
    "reserved",
    "stored",
    "sleep",
)
METHODS = ("once", "cached", "late", "claim")
KEYS = tuple(m + suffix for m in METHODS for suffix in ("", "_data"))
PRIMARY = {"clean", "stored", "sleep", "reserved", "unknown", "done"}
DEADLINE = 5000
STAMP = "%Y-%m-%d %H:%M:%S UTC"


def page(raw, typed, until):
    (row,) = raw
    stamp = datetime.fromtimestamp(until, timezone.utc)
    if typed:
        (offer,) = row["schema"]["offers"]
        row = dict(
            row,
            schema=dict(
                row["schema"], offers=[dict(offer, validThrough=stamp.isoformat())]
            ),
        )
    copy = "<p>행사 종료 " + stamp.strftime(STAMP) + "</p>"
    return render([row], typed).replace("</article>", copy + "</article>")


def parse(text, typed, key):
    items = read_html(text, typed, [(key, "UTC")])
    (copy,) = re.findall(r"<p>행사 종료 ([^<]+)</p>", text)
    stamp = datetime.strptime(copy, STAMP).replace(tzinfo=timezone.utc)
    require(
        text.count("행사 종료") == 1
        and stamp.strftime(STAMP) == copy
        and text.endswith("</p></article></body></html>"),
        "Malformed expiry",
    )
    if typed:
        (block,) = re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', text, re.DOTALL
        )
        (offer,) = json.loads(block)["offers"]
        require(offer["validThrough"] == stamp.isoformat(), "Conflicting expiry")
        stamp = datetime.fromisoformat(offer["validThrough"])
    return items, int(stamp.timestamp())


def capture(ask, web, key, until):
    stamp = now() // 1000
    raw = ask("pages", ids=[key])
    pages = {
        "/grid" + s: response(page(raw, bool(s), until), True) for s in ("", "_data")
    }
    web.edition = stamp, stamp + 30, pages
    docs = {}
    loads = []
    for path in pages:
        with closing(HTTPConnection("127.0.0.1", web.server_port, timeout=3)) as client:
            client.request("GET", path, headers={"Accept-Encoding": "gzip"})
            with client.getresponse() as res:
                data = res.read()
                require(
                    res.status == 200 and res.getheader("Content-Encoding") == "gzip",
                    "Bad response",
                )
                text = gzip.decompress(data).decode("utf8")
                items, end = parse(text, path.endswith("_data"), key)
                require(
                    items == [[key, "UTC", 100000, 1]] and end == until,
                    "Bad public offer",
                )
                docs[path] = {
                    "market": "lab-kr",
                    "format": "ow-lab/1",
                    "currency": "KRW",
                    "observed": stamp,
                    "until": end,
                    "items": items,
                }
                loads.append([res.status, len(data), end - stamp])
    return docs, loads


def dispatch(script, root, session, fault, base):
    worker = str(Path(__file__).with_name("resume_worker.py"))
    calls = {}
    with ExitStack() as stack:
        jobs = {}
        for k in KEYS:
            calls[k] = {"start": now() - base}
            jobs[k] = stack.enter_context(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        worker,
                        str(script),
                        str(root / k),
                        k.split("_")[0],
                        fault,
                    ],
                    cwd=root,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            )
            stack.callback(jobs[k].kill)
        for k, screen in zip(KEYS, session.screens, strict=True):
            call, job = calls[k], jobs[k]
            for message in job.stdout:
                data = json.loads(message)
                require(not data.keys() & call.keys(), "Duplicate step")
                if "render" in data:
                    data["until"] = data["until"] * 1000 - base
                    data["requested"] = now() - base
                    require(
                        data["render"] == 90000
                        and data["requested"] + 620 < data["until"],
                        "Bad request",
                    )
                    screen.send("woo_exact", timeout=430)
                    data["response"] = now() - base
                    job.stdin.write(b"ok\n")
                    job.stdin.flush()
                call.update(data)
            call.update(rc=job.wait(timeout=5), end=now() - base)
            diagnostic = job.stderr.read()
            require(not diagnostic, f"Renderer {k} failed {diagnostic[-800:]!r}")
    return calls


def score(row, samples, key):
    case = row["case"]
    end = row["cutoff"] if case in ("expire", "higher") else DEADLINE
    revoked = row["stop"][key] if case == "stop" else None
    start = row["cart"][0]["time"]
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
    ask("terms", before_coupon=case != "high")
    baseline = guest(ask, key)
    require(price_of(baseline) == 140000, "Bad enrollment price")

    def start(k):
        dest = root / k
        dest.mkdir(mode=0o700, parents=True)
        (dest / "request.json").write_bytes(
            compact(dict(identity, limit_krw=90000, until=now() // 1000 + 60))
        )
        require(
            json.loads(
                subprocess.check_output(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        str(script),
                        "start",
                        "--dir",
                        str(dest),
                        "--approved",
                        "--handoff",
                        "--display-slot",
                    ],
                    cwd=root,
                    timeout=5,
                )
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
            wait(base, 2100)
            if case == "higher":
                row["cutoff"] = now() - base
                ask("terms", before_coupon=False)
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
        for k in KEYS:
            if not step:
                (root / k / "prices.json").write_bytes(
                    compact(docs["/grid" + ("_data" if "_" in k else "")])
                )
            (root / k / "cart.json").write_bytes(
                compact(quote(raw, step + 1, at // 1000, identity))
            )
        wait(base, 2600 if step else 650)
        row["calls"].append(
            dispatch(script, root, session, "resume" if step else case, base)
        )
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
            (ROOT / "artifacts/resume-progress.json").write_bytes(compact(rows))
        return {
            "versions": ask("versions"),
            "orders": ask("orders")["count"],
            "rows": rows,
        }


def expected(case, method, second):
    """Independently derive the intended durable state at each fault."""
    if case == "high":
        return "above_limit", None, 0
    gate = "claimed" if method == "claim" else "prepared"
    if not second:
        if case in ("stored", "higher", "expire", "stop"):
            return "accepted", None, 71
        if case == "sleep":
            return "accepted", "defer", 0
        return (
            "accepted",
            gate,
            {"reserved": 72, "unknown": 73, "done": 74}.get(case, 0),
        )
    if case == "stop":
        return "stopped", None, 0
    if method == "once":
        return "repeat", "skip", 0
    if case in ("clean", "done"):
        gate = "submitted"
    elif case == "expire":
        gate = "stale"
    elif case == "higher" and method != "cached":
        gate = "above_limit"
    elif method == "claim" and case in ("reserved", "unknown"):
        gate = "uncertain"
    return "repeat", gate, 0


def audit_call(call, case, method, i, earliest):
    status, gate, rc = expected(case, method, i)
    fields = {"start", "end", "rc", "receive", "inserted"}
    require(
        call["rc"] == rc
        and call["receive"] == status
        and call["inserted"] is (status == "accepted"),
        "Inconsistent acceptance or interruption",
    )
    require(
        max(earliest, 2600 if i else 650)
        <= call["start"]
        <= call["end"]
        < (DEADLINE if i else 2100),
        "Late process",
    )
    if gate:
        fields.add("gate")
        require(call["gate"] == gate, "Wrong recovery state")
    if gate in ("prepared", "claimed") and rc != 72:
        fields.update(["render", "until", "requested", "response"])
        require(
            call["render"] == 90000
            and call["until"] == DEADLINE
            and call["start"] <= call["requested"] <= call["response"] <= call["end"]
            and call["requested"] + 620 < DEADLINE,
            "Inconsistent request",
        )
        if rc != 73:
            fields.add("recorded")
            require(call["recorded"] is (method != "once"), "Wrong submission record")
    require(set(call) == fields, "Unexpected process trace")


def verify(report):
    require(
        report["orders"] == 0 and tuple(r["case"] for r in report["rows"]) == CASES,
        "Invalid panel",
    )
    totals = {
        k: dict.fromkeys(
            (
                "primary",
                "success",
                "miss",
                "unknown",
                "repeated",
                "wrong",
                "requests",
                "inserts",
            ),
            0,
        )
        for k in KEYS
    }
    for row in report["rows"]:
        case = row["case"]
        deadline = 2 if case == "expire" else 5
        require(
            row["baseline"] == 140000
            and len(row["http"]) == 2
            and all(
                status == 200 and size > 0 and grant == deadline
                for status, size, grant in row["http"]
            )
            and row["http"][0][1] < row["http"][1][1],
            "Invalid public source",
        )
        require(
            len(row["calls"]) == len(row["cart"]) == 2
            and all(
                set(group) == set(KEYS) for group in row["calls"] + [row["screens"]]
            ),
            "Incomplete paths",
        )
        require(
            0 <= row["cart"][0]["time"] < 2100 <= row["cart"][1]["time"] < DEADLINE,
            "Invalid observations",
        )
        require(
            (
                2100 <= row["cutoff"] <= row["cart"][1]["time"]
                if case == "higher"
                else row["cutoff"] == 1000 * deadline
            ),
            "Wrong cutoff",
        )
        require(
            set(row["stop"]) == (set(KEYS) if case == "stop" else set())
            and all(2100 <= t <= row["cart"][1]["time"] for t in row["stop"].values()),
            "Wrong cancellation",
        )
        for i, cart in enumerate(row["cart"]):
            cost = 15000 if case == "high" or (i and case == "higher") else 0
            require(
                cart["shipping"] == cost and cart["total"] == 90000 + cost, "Wrong cart"
            )
            for k in KEYS:
                audit_call(row["calls"][i][k], case, k.split("_")[0], i, cart["time"])
        for k, screen in row["screens"].items():
            grade_ = score(row, screen["samples"], k)
            require(grade_ == screen["score"], "Changed grade")
            requests = [
                group[k]["requested"]
                for group in row["calls"]
                if "requested" in group[k]
            ]
            for span in grade_["brackets"]:
                require(
                    any(request <= span["by"] for request in requests),
                    "Unattributed display",
                )
            info = totals[k]
            info["requests"] += len(requests)
            info["inserts"] += int(row["calls"][0][k]["inserted"])
            info["unknown"] += int(
                not grade_["coverage"] or grade_["outcome"] == "ambiguous"
            )
            info["repeated"] += int("duplicate" in grade_["flags"])
            info["wrong"] += int(
                grade_["outcome"] in ("early", "late", "unauthorized", "incorrect")
                or any(f.startswith("visible_at_") for f in grade_["flags"])
            )
            if case in PRIMARY:
                info["primary"] += 1
                info["success"] += int(
                    grade_["outcome"] == "hit" and not grade_["flags"]
                )
                info["miss"] += int(grade_["outcome"] == "miss")
    return totals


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
