"""Measure the publisher's exact output with isolated OpenClaw. Retain hashes only."""

import argparse
import hashlib
import json
import re
import tempfile
from itertools import product
from pathlib import Path

from optional import board_agent, board_replay, skill_openclaw
from optional.placement import private_copy
from optional.return_agent import check, compact
from tools import board

REPORT = board_replay.ROOT / "results/board-read.json"
MEDIA = {"html": "text/html", "text": "text/plain", "json": "application/json"}
PHASES = ("shipping", "stock")
MODES = ("text", "markdown")
LIMITS = (4096, None)


def pages(data):
    for phase, kind in product(PHASES, MEDIA):
        value = data[phase]["board"]
        raw = (
            board.encode(value)
            if kind == "json"
            else board.visible(value, html=kind == "html")
        )
        yield {
            "path": "/offerwatch-board." + kind,
            "body": raw.decode(),
            "media": MEDIA[kind],
        }


def measure():
    # Reuse the network namespace, ephemeral state, GET counter and real spill reader.
    lab = private_copy(skill_openclaw)
    with tempfile.TemporaryDirectory() as temp:
        lab.SKILL = Path(temp).resolve()
        lab.WORKER = board_agent.WORKER
        lab.FILES = ("inputs.json",)
        inputs = {
            "pages": list(pages(board_replay.prepare())),
            "modes": MODES,
            "limits": LIMITS,
        }
        (lab.SKILL / "inputs.json").write_text(compact(inputs))
        return lab.measure()


def sha(data):
    return hashlib.sha256(data.encode()).hexdigest()


def rows(text, kind):
    if kind == "json":
        # Give the truncated response credit for each closed inner array.
        return [
            json.loads(m[0])
            for m in re.finditer(
                r'\[\s*\d+,\s*"[A-Za-z0-9_.-]+",\s*\d+,\s*\d+,\s*\d+\s*\]', text
            )
        ]
    found = []
    for line in text.splitlines():
        m = re.fullmatch(r"(\d+)\t([A-Za-z0-9_.-]+)\t(\d+)\t(\d+)\t(\d+)", line)
        if m:
            i, sku, unit, fee, end = m.groups()
            found.append([int(i), sku, int(unit), int(fee), int(end)])
    return found


def complete(value, kind, mode):
    # Only for offline digest verification of the pinned extraction modes.
    if kind == "json":
        return json.dumps(value, indent=2)
    text = board.visible(value, html=False).decode()
    if kind == "text":
        return text
    body = text.rstrip("\n")
    return body if mode == "text" else "```\n" + body + "\n```"


def capture():
    trial = measure()
    check(trial["node"] == "24.19.0", "Unexpected runtime")
    recorded = []
    data = board_replay.prepare()
    for x in trial["out"]:
        # Discard the seller body and both tool payloads before serialization.
        inline = x.pop("text")
        full = x.pop("saved") or inline
        check(full.startswith(inline), "Not a prefix")
        phase, kind = PHASES[x["i"] // 3], tuple(MEDIA)[x["i"] % 3]
        want = data[phase]["board"]["rows"]
        got = rows(inline, kind)
        check(
            rows(full, kind) == want and got == want[: len(got)], "Observed rows differ"
        )
        recorded.append(
            {
                **x,
                "inline": len(inline),
                "full": len(full),
                "inline_sha256": sha(inline),
                "full_sha256": sha(full),
            }
        )
    return report(recorded)


def report(recorded):
    data = board_replay.prepare()
    source = list(pages(data))
    results = {}
    order = product(range(len(source)), MODES, LIMITS)
    for (i, mode, limit), x in zip(order, recorded, strict=True):
        phase, kind = PHASES[i // 3], tuple(MEDIA)[i % 3]
        value = data[phase]["board"]
        carts = data[phase]["carts"]
        full = complete(value, kind, mode)
        inline = full[: x["inline"]]
        expected = value["rows"]
        cut = len(inline) < len(full)
        check(
            (i, mode, limit, x["gets"]) == (x["i"], x["mode"], x["limit"], 1)
            and x["bytes"] == len(source[i]["body"].encode())
            and x["extractor"]
            == {"html": "raw-html", "text": "raw", "json": "json"}[kind],
            "Request changed",
        )
        check(
            sha(full) == x["full_sha256"]
            and sha(inline) == x["inline_sha256"]
            and x["full"] == len(full)
            and x["inline"] == len(inline)
            and len(inline) < x["length"] <= (limit or 20000)
            and cut is x["truncated"]
            and bool(x["reads"]) == cut
            and (not cut or sum(x["reads"]) >= len(full)),
            "Tool digest or spill mismatch",
        )
        check(rows(full, kind) == expected, "Incomplete stored rows")
        exact = rows(inline, kind)
        check(exact == expected[: len(exact)], "Wrong price, identity or expiry")
        check(
            all(carts[pid] == unit + fee for pid, _, unit, fee, _ in expected),
            "Guest totals differ",
        )
        results[f"{phase}/{kind}/{mode}/{limit or 'default'}"] = {
            "output_sha256": sha(source[i]["body"]),
            "available": len(expected),
            "exact": len(exact),
            "last": expected[-1] in exact,
            "id100": any(r[0] == 100 for r in exact),
            "at_most_100000": sum(r[2] + r[3] <= 100000 for r in exact),
            "full_at_most_100000": sum(r[2] + r[3] <= 100000 for r in expected),
            "after_read": len(rows(full, kind)),
        }
    return {
        "openclaw": skill_openclaw.VERSION,
        "node": "24.19.0",
        "worker": sha(board_agent.WORKER.read_text()),
        "archive": hashlib.sha256(board_replay.OBS.read_bytes()).hexdigest(),
        "gets": len(recorded),
        "reads": sum(len(x["reads"]) for x in recorded),
        "evidence": recorded,
        "results": results,
    }


def verify(result):
    check(
        compact(report(result["evidence"])) == compact(result),
        "Recorded measurements changed",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        result = capture()
        REPORT.write_text(compact(result) + "\n")
    else:
        result = json.loads(REPORT.read_bytes())
        verify(result)
    print("GETs", result["gets"], "reads", result["reads"])
    for key, r in result["results"].items():
        if key.endswith("/text/4096"):
            print(key, r["exact"], r["last"], r["at_most_100000"], r["after_read"])


if __name__ == "__main__":
    main()
