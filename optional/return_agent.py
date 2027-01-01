"""Cold OpenClaw workers and synthetic merchant updates, with offline replay."""

import argparse
import hashlib
import importlib.util
import json
import re
import tempfile
from collections import Counter
from itertools import product
from pathlib import Path

from optional import skill_openclaw

REPORT = skill_openclaw.ROOT / "results/return-agent.json"
WORKER = Path(__file__).with_suffix(".cjs")
KINDS = ("html", "embedded", "data")
SESSIONS = ("main", "cron")
LAYOUTS = ("short", "head", "middle", "tail", "append", "strict", "record")
# Desired first and only candidate, measured in simulated seconds from grant.
GOALS = {
    "extend": 15,
    "edge": 15,
    "shorten": 25,
    "price": 25,
    "replay": None,
    "new_sale": None,
    "deadline": None,
    "other": None,
}
TIMES = (0, 15, 25)
FIELDS = ("memory_chars", "trimmed", "revision", "used", "decision")


def compact(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


def update(case, phase):
    original = {
        "sku": "Q7",
        "sale": "A1",
        "id": "S1",
        "rev": 1,
        "price": 95000,
        "status": "open",
        "end": 80,
    }
    if phase == 0 or (phase == 2 and case == "replay"):
        return original
    item = dict(original, rev=phase + 1, price=90000 if phase == 1 else 85000, end=90)
    if case == "new_sale":
        item["id"] = "S2"
    if case == "other":
        item["sku"] = "Q8"
    if phase == 1:
        if case in ("price", "deadline"):
            item["price"] = 110000
        if case in ("edge", "shorten"):
            item["end"] = 20 if case == "edge" else 19
        if case == "replay":
            item["status"] = "cancelled"
    return item


def sentence(item):
    return (
        "Product {sku} sale {sale} run {id} revision {rev} price {price} KRW "
        "status {status} ends at second {end}."
    ).format(**item)


def page(kind, item):
    if kind == "data":
        return {"kind": kind, "media": "application/json", "page": compact(item)}
    script = (
        ('<script type="application/json">' + compact(item) + "</script>")
        if kind == "embedded"
        else ""
    )
    body = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        "<title>Sale update</title></head><body><main><article><p>"
        + sentence(item)
        + "</p></article></main>"
        + script
        + "</body></html>"
    )
    return {"kind": kind, "media": "text/html", "page": body}


def inputs():
    panel = list(product(GOALS, KINDS))
    rounds = [
        {"now": now, "pages": [page(kind, update(case, phase)) for case, kind in panel]}
        for phase, now in enumerate(TIMES)
    ]
    runs = []
    for i, (case, _) in enumerate(panel):
        approval = {
            "sku": "Q7",
            "sale": "A1",
            "id": "S1",
            "cap": 100000,
            "expires": 29 if case == "deadline" else 60,
        }
        for session, layout in product(SESSIONS, LAYOUTS):
            runs.append(
                {"slot": i, "session": session, "layout": layout, "approval": approval}
            )
    return {"rounds": rounds, "runs": runs}


def measure(cards=None, *, index=False):
    # Same unshared network, PID, IPC, empty home, and fixed local OpenClaw
    # installation as the skill trial. Only this worker and its fixture are bound.
    spec = importlib.util.spec_from_file_location(
        "isolated_lab", skill_openclaw.__file__
    )
    lab = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lab)
    with tempfile.TemporaryDirectory() as temp:
        lab.SKILL = Path(temp).resolve()
        lab.FILES = ("inputs.json",)
        lab.WORKER = WORKER.with_name("return_agent_index.cjs") if index else WORKER
        data = {} if index else inputs() if cards is None else {"cards": cards}
        (lab.SKILL / "inputs.json").write_text(compact(data))
        return lab.measure()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def evidence(capture, fixture):
    check(re.fullmatch(r"\d+\.\d+\.\d+", capture["node"]), "Unexpected Node version")
    return {
        "openclaw": skill_openclaw.VERSION,
        "worker_sha256": hashlib.sha256(WORKER.read_bytes()).hexdigest(),
        "inputs_sha256": hashlib.sha256(compact(fixture).encode()).hexdigest(),
        "capture": capture,
    }


def replay_one(run, item, now, raw, prior):
    """Independent reconstruction from what reached the decision, not a full transcript."""
    size, trimmed, revision, used, decision = raw
    layout = run["layout"]
    injected = run["session"] == "main" and layout != "record"
    check(
        type(size) is int and 0 <= size <= 20000 and (size > 0) == injected,
        "Wrong bootstrap exposure",
    )
    check(trimmed is (injected and layout != "short"), "Missing truncation evidence")
    missing = layout != "record" and (not injected or layout in ("strict", "middle"))
    # In the append fixture, only the original approval remained in the head.
    visible = (None, None) if missing else (1, False) if layout == "append" else prior
    check(compact((revision, used)) == compact(visible), "Wrong restored watch")
    approval = run["approval"]
    if missing:
        check(decision == "missing", "Used missing state")
        return prior
    if layout == "short":
        check(
            size == 6 + len(compact(dict(approval, rev=revision, used=used))),
            "Wrong context size",
        )
    if (item["sku"], item["sale"], item["id"]) != ("Q7", "A1", "S1"):
        expected = "different"
    elif item["rev"] <= revision:
        expected = "old"
    elif used:
        expected = "done"
    elif (
        item["price"] > 100000
        or item["status"] == "cancelled"
        or now + 5 > item["end"]
        or now + 5 > approval["expires"]
    ):
        expected = "hold"
    else:
        expected = "pick"
    check(decision == expected, "Unexplained candidate decision")
    return (
        visible
        if decision in ("different", "old")
        else (item["rev"], used or decision == "pick")
    )


def report(capture):
    fixture = inputs()
    runs = fixture["runs"]
    rounds = capture["rounds"]
    panel = list(product(GOALS, KINDS))
    check(
        len(rounds) == 3 and len({r["pid"] for r in rounds}) == 3,
        "Expected three cold workers",
    )
    for phase, row in enumerate(rounds):
        check(
            len(row["records"]) == (len(runs) if phase else 0),
            "Incomplete observations",
        )
        for (case, kind), page_result in zip(panel, row["fetched"], strict=True):
            item = update(case, phase)
            text = page_result["text"]
            check(
                page_result["hits"] == 1
                and compact(page_result["parsed"]) == compact(item),
                "Unexpected fetch or fields",
            )
            if kind == "data":
                check(
                    page_result["extractor"] == "json"
                    and compact(json.loads(text)) == compact(item),
                    "Unexpected JSON",
                )
            else:
                check(
                    page_result["extractor"] == "readability"
                    and text == sentence(item),
                    "Unexpected HTML text",
                )
    scores = {
        kind: {
            session: {
                layout: Counter(
                    eligible=0,
                    exact=0,
                    missed=0,
                    duplicates=0,
                    ineligible=0,
                    missing_state=0,
                )
                for layout in LAYOUTS
            }
            for session in SESSIONS
        }
        for kind in KINDS
    }
    for i, run in enumerate(runs):
        case, kind = panel[run["slot"]]
        score = scores[kind][run["session"]][run["layout"]]
        decisions = []
        prior = (1, False)
        for now, row in zip(TIMES[1:], rounds[1:], strict=True):
            item = row["fetched"][run["slot"]]["parsed"]
            record = row["records"][i]
            prior = replay_one(run, item, now, record, prior)
            if record[-1] == "pick":
                decisions.append(now)
            score["missing_state"] += int(record[-1] == "missing")
        target = GOALS[case]
        if target is not None:
            score["eligible"] += 1
            score["exact"] += int(decisions == [target])
            score["missed"] += int(target not in decisions)
        elif decisions:
            score["ineligible"] += 1
        score["duplicates"] += max(0, len(decisions) - 1)
    return {
        **evidence(capture, fixture),
        "fields": list(FIELDS),
        "summary": scores,
        "jobs": len(runs),
        "fetches": sum(len(r["fetched"]) for r in rounds),
        "bootstraps": sum(len(r["records"]) for r in rounds),
        "explicit_reads": sum(run["layout"] == "record" for run in runs) * 2,
        "sent": 0,
    }


def verify(result):
    check(
        compact(result) == compact(report(result["capture"])), "Invalid stored evidence"
    )


def save(path, record):
    # Keep the large repeated input vectors compact, with one top-level field per line.
    path.write_text(
        "{\n"
        + ",\n".join(
            json.dumps(k) + ": " + json.dumps(v, separators=(",", ":"))
            for k, v in record.items()
        )
        + "\n}\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        save(REPORT, report(measure()))
    result = json.loads(REPORT.read_bytes())
    verify(result)
    print(json.dumps(result["summary"]["html"], indent=2))


if __name__ == "__main__":
    main()
