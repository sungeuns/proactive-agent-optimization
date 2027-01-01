"""Supplemental read-volume and stale offset check on synthetic local jobs."""

import argparse
import hashlib
import json
from itertools import product

from . import return_agent as study

REPORT = study.REPORT.with_name("return-agent-index.json")
WORKER = study.WORKER.with_name("return_agent_index.cjs")


def report(capture):
    study.check(capture["writer"] != capture["reader"], "Worker did not restart")
    summary = {}
    for (count, reversed_order), row in zip(
        product((32, 512, 2048, 4096), (False, True)), capture["rows"], strict=True
    ):
        study.check(
            row["count"] == count and row["reversed"] is reversed_order, "Wrong file"
        )
        keys = range(count, 0, -1) if reversed_order else range(1, count + 1)
        whole = row["whole"]
        n = whole["lines"]
        study.check(
            0 < n <= count
            and whole["first"] == keys[0]
            and whole["last"] == keys[n - 1],
            "Wrong range",
        )
        name = "reversed" if reversed_order else "stable"
        score = summary.setdefault(
            name,
            {
                "targets": 0,
                "default_hits": 0,
                "direct_hits": 0,
                "wrong_job_rejected": 0,
            },
        )
        for offset, part in zip((1, count // 2, count), row["directed"], strict=True):
            study.check(
                part["first"] == part["last"] == keys[offset - 1]
                and part["lines"] == 1,
                "Wrong offset",
            )
            score["targets"] += 1
            score["default_hits"] += int(offset in keys[:n])
            score["direct_hits"] += int(part["first"] == offset)
            score["wrong_job_rejected"] += int(part["first"] != offset)
    return {
        "worker_sha256": hashlib.sha256(WORKER.read_bytes()).hexdigest(),
        "openclaw": study.skill_openclaw.VERSION,
        "capture": capture,
        "summary": summary,
    }


def verify(result):
    study.check(
        study.compact(result) == study.compact(report(result["capture"])),
        "Changed index report",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        REPORT.write_text(
            json.dumps(report(study.measure(index=True)), indent=2) + "\n"
        )
    result = json.loads(REPORT.read_bytes())
    verify(result)
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
