"""Measure the persistence of an earlier sale notice through an actual reader cache."""

import argparse
import hashlib
import json
import shutil
import subprocess

from tools.public_time import compare, documents

from .announcement_panel import read
from .announcement_reads import ROOT

REPORT = ROOT / "results/revision-fetch.json"
TIMES = (
    "2032-01-03T01:00:00Z",
    "2032-01-03T03:00:00Z",
    "2032-01-02T23:00:00Z",
    None,
    "2032-01-03T06:00:00Z",
    "2032-01-03T07:00:00Z",
    None,
    "2032-01-04T01:00:00Z",
)
# Current publication and optional delivered revision. The first is the enrollment read.
STEPS = (
    (1, 1),
    (1, None),
    (2, 2),
    (2, None),
    (2, 1),
    (3, None),
    (3, None),
    (3, 2),
    (3, 3),
    (4, 4),
    (4, 3),
    (4, None),
    (5, None),
    (5, 5),
    (5, 5),
    (6, 6),
    (6, None),
    (7, None),
    (7, 6),
    (7, 7),
    (7, 7),
    (8, 8),
    (8, 7),
    (8, None),
)
LANES = (
    "default",
    "no_store",
    "etag",
    "disabled",
    "on_signal",
    "path",
    "query",
    "ordered",
    "periodic",
    "head",
    "conditional",
    "keep",
    "keep_a",
    "keep_b",
    "keep_c",
    "keep_d",
)
FORMATS = ("html", "negotiated")
STOP = "할인 시작 안내\n\nQ 할인 일정 취소\n\n이전 예고를 사용하지 마세요."


def pages():
    """Published notices and an explicit, synthetic withdrawal control."""
    title, status, advice = STOP.split("\n\n")
    cancellation = {
        "notice.html": f'<!doctype html><html lang="ko"><head><meta charset="utf-8">\n<title>{title}</title></head><body><main><article>\n<h1>{title}</h1>\n<p>{status}</p>\n<p>{advice}</p>\n</article></main></body></html>',
        "notice.md": "# " + STOP + "\n",
    }
    return [
        documents({"sku": "Q", "validFrom": t}) if t else cancellation for t in TIMES
    ]


def expected_bytes(fmt):
    name = "notice.html" if fmt == "html" else "notice.md"
    return [p[name].encode() for p in pages()]


def received(row, fmt):
    if row["source"] == "conditional":
        by_hash = {
            hashlib.sha256(body).hexdigest(): t
            for body, t in zip(expected_bytes(fmt), TIMES, strict=True)
        }
        return by_hash[row["sha256"]]
    if row["truncated"] is not False:
        raise ValueError("Incomplete notice")
    if row["text"] == STOP:
        return None
    time = read(row["text"])
    if time not in TIMES or time is None:
        raise ValueError("Unexpected or absent public time")
    compare(
        {"sku": "Q", "validFrom": time},
        json.dumps({k: row[k] for k in ("text", "truncated")}).encode(),
    )
    return time


def summarize(series):
    samples = series["samples"]
    calls = [item for s in samples for item in s["calls"]]
    values = [received(s, series["format"]) for s in samples]
    truth = [TIMES[n - 1] for n, _ in STEPS]
    correct = [a == b for a, b in zip(values, truth, strict=True)]
    return {
        "correct": sum(correct),
        "misses": [i + 1 for i, ok in enumerate(correct) if not ok],
        "regressions": [
            i + 1
            for i in range(1, len(truth))
            if correct[i - 1] and not correct[i] and truth[i] == truth[i - 1]
        ],
        "ignored_cancel": sum(
            value is not None and target is None
            for value, target in zip(values, truth, strict=True)
        ),
        "get": sum(c["method"] == "GET" for c in calls),
        "head": sum(c["method"] == "HEAD" for c in calls),
        "unchanged": sum(c["status"] == 304 for c in calls),
        "bytes": sum(c["bytes"] for c in calls),
        "cached": sum(s.get("cached", False) for s in samples),
        "held": sum(s["source"] == "held" for s in samples),
    }


def measure():
    cli = shutil.which("openclaw")
    if not cli:
        raise RuntimeError("Missing pinned local reader")
    raw = subprocess.check_output(
        ["node", "optional/revision_fetch.cjs", cli],
        cwd=ROOT,
        input=json.dumps(
            {"steps": STEPS, "pages": pages()}, ensure_ascii=False
        ).encode(),
        timeout=135,
    )
    data = json.loads(raw)
    if data["steps"] != [list(t) for t in STEPS] or [
        (r["format"], r["lane"]) for r in data["rows"]
    ] != [(f, k) for f in FORMATS for k in LANES]:
        raise ValueError("Measurement plan changed")
    for r in data["rows"]:
        r["summary"] = summarize(r)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--save", action="store_true")
    command.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = measure()
    if args.save:
        REPORT.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    elif data != json.loads(REPORT.read_bytes()):
        raise SystemExit("Reader run changed")
    for row in data["rows"]:
        print(row["format"], row["lane"], row["summary"])
