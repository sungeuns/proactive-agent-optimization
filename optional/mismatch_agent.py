"""Separate HTTP response age from pre-publication delay in an isolated synthetic shop."""

import argparse
import hashlib
import json
import tempfile
from email.utils import formatdate
from pathlib import Path

from optional import skill_openclaw
from optional.placement import private_copy
from optional.return_agent import check, compact

ROOT = skill_openclaw.ROOT
SOURCE = ROOT / "results/revisit-woo.json"
REPORT = ROOT / "results/mismatch-agent.json"
WORKER = Path(__file__).with_suffix(".cjs")
NOW = 1798288800
AGES = (None, 0, 1, 15, 16, 300)
CAP = 100000
LIMIT = 15


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def prices():
    d = json.loads(SOURCE.read_bytes())
    check(d["orders"] == 0, "Unknown source")
    values = []
    for phase in ("shipping", "fee"):
        snap = d["phases"][phase]
        c = snap["copy"]["items"]["11"]
        check(
            c == snap["checks"]["11"]["row"]
            and c["sku"] == "LEAD-B"
            and c["unit"] == 97500
            and c["shipping"] == 2500
            and c["total"] == CAP + c["fee"],
            "Unknown price",
        )
        values.append(c["total"])
    check(values == [100000, 102200], "Bad control")
    return values


def item(age, delay, listed, actual, mark):
    at = NOW - (age or 0)
    sampled = at - delay
    stamp = sampled if mark == "source" else at if mark == "render" else None
    lines = ["상품 LEAD-B", f"비회원 한 개 배송·추가 비용 포함 {listed:,}원"]
    if stamp is not None:
        lines.append(f"가격 확인 {stamp}")
    body = (
        '<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>시험 가격</title></head><body><main><article>'
        + "".join(f"<p>{v}</p>" for v in lines)
        + "</article></main></body></html>"
    )
    headers = {
        "content-type": "text/html; charset=utf-8",
        "cache-control": "public, max-age=600, must-revalidate",
        "date": formatdate(at, usegmt=True),
        "last-modified": formatdate(at, usegmt=True),
        "expires": formatdate(at + 600, usegmt=True),
        "etag": '"' + sha(body) + '"',
    }
    if age is not None:
        headers["age"] = str(age)
    return {
        "headers": headers,
        "body": body,
        "actual": actual,
        "listed": listed,
        "text": "\n".join(lines),
        "stamp": stamp,
        "sampled": sampled,
        "delay": delay,
        "age": age,
        "mark": mark,
    }


def cases():
    amounts = prices()
    for mark in ("plain", "source", "render"):
        for age in AGES:
            for i, listed in enumerate(amounts):
                for delay in (0, 600):
                    yield item(
                        age, delay, listed, amounts[1 - i] if delay else listed, mark
                    )
    for i, listed in enumerate(amounts):
        # A change after a correct observation. A long delay with no change.
        yield item(1, 0, listed, amounts[1 - i], "source")
        yield item(0, 600, listed, listed, "source")


def measure():
    lab = private_copy(skill_openclaw)
    with tempfile.TemporaryDirectory() as tmp:
        lab.SKILL = Path(tmp).resolve()
        lab.WORKER = WORKER
        lab.FILES = ("inputs.json",)
        payload = [{k: r[k] for k in ("headers", "body", "actual")} for r in cases()]
        (lab.SKILL / "inputs.json").write_text(compact(payload))
        return lab.measure()


def score(items, accept):
    """The filter may defer a page. Only admitted prices under the cap are candidates."""
    kept = [r for r in items if accept(r)]
    proposed = [r for r in kept if r["listed"] <= CAP]
    hit = sum(r["listed"] == r["actual"] for r in proposed)
    positives = sum(r["actual"] <= CAP for r in items)
    return {
        "n": len(items),
        "positives": positives,
        "held": len(items) - len(kept),
        "lagged_kept": sum(r["delay"] > 0 for r in kept),
        "hit": hit,
        "false": len(proposed) - hit,
        "miss": positives - hit,
    }


def report(capture):
    archive = capture["rows"]
    default = archive[0]["default"]
    visible = default["visible"]
    details = default["details"]
    hidden = {"age", "date", "lastmodified", "etag", "expires", "cachecontrol"}
    for keys in (visible, details):
        check(
            not hidden.intersection(
                k.split(".")[-1].replace("-", "").lower() for k in keys
            ),
            "Exposed headers",
        )
        check("contentType" in keys and "text" in keys, "Missing fields")
    check("fetchedAt" in details and "fetchedAt" not in visible, "Timestamp changed")
    rows = list(cases())
    for raw, r in zip(archive, rows, strict=True):
        check(
            raw["headers"] == r["headers"]
            and raw["sha"] == sha(r["body"])
            and raw["truth"] == sha(str(r["actual"])),
            "Response changed",
        )
        check(
            raw["gets"] == 4 + int(r["age"] is None)
            and raw.get("validation") == (304 if r["age"] is None else None),
            "Validation",
        )
        for lane in ("default", "off"):
            check(
                raw[lane]
                == {
                    "details": details,
                    "visible": visible,
                    "text": r["text"],
                    "extractor": "readability",
                },
                "Tool output changed",
            )
    cohort = len(AGES) * 4
    pairs = {}
    for j, label in enumerate(("plain", "source", "render")):
        same = 0
        for pos in range(j * cohort, (j + 1) * cohort, 2):
            a, b = archive[pos : pos + 2]
            check(a["truth"] != b["truth"], "Not a counterfactual pair")
            same += all(a[k] == b[k] for k in ("headers", "sha", "default", "off"))
        pairs[label] = same
    plain = rows[:cohort]

    def timestamp(r):
        return r["stamp"] is not None and 0 <= NOW - r["stamp"] <= LIMIT

    return {
        "capture": capture,
        "openclaw": skill_openclaw.VERSION,
        "source": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (SOURCE, WORKER)
        },
        "summary": {
            "gets": sum(x["gets"] for x in archive),
            "tool": 2 * len(archive),
            "age_responses": sum("age" in x["headers"] for x in archive),
            "validated": sum(x.get("validation") == 304 for x in archive),
            "validated_wrong": sum(
                x.get("validation") == 304 and r["listed"] != r["actual"]
                for r, x in zip(rows, archive, strict=True)
            ),
        },
        "equal_pairs": pairs,
        "scores": {
            "accept": score(plain, lambda r: True),
            "zero": score(plain, lambda r: r["age"] == 0),
            "known": score(plain, lambda r: r["age"] is not None and r["age"] <= LIMIT),
            "missing_ok": score(plain, lambda r: (r["age"] or 0) <= LIMIT),
            "source": score(rows[cohort : cohort * 2], timestamp),
            "render": score(rows[cohort * 2 : cohort * 3], timestamp),
            "changes_after_sample": score(rows[cohort * 3 :: 2], timestamp),
            "unchanged_but_old": score(rows[cohort * 3 + 1 :: 2], timestamp),
        },
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        data = report(measure())
        REPORT.write_text(compact(data) + "\n")
    else:
        data = json.loads(REPORT.read_bytes())
        check(report(data["capture"]) == data, "Report changed")
    print(data["summary"])


if __name__ == "__main__":
    main()
