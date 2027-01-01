"""Paired OpenClaw reads of recent changes and equally explicit whole boards."""

import argparse
import hashlib
import json
import re
import tempfile
from itertools import product
from pathlib import Path

from optional import board_replay, skill_openclaw
from optional.placement import private_copy
from optional.return_agent import check, compact
from tools import board

REPORT = board_replay.ROOT / "results/trail-agent.json"
WORKER = Path(__file__).with_suffix(".cjs")
NOW = 1798282200
CAP = 100000
IDS = (13, 17, 63, 67, 103, 107)
CASES = (
    "one",
    "four",
    "persist",
    "five",
    "sixteen",
    "seventeen",
    "removed",
    "gap",
    "cold",
    "repriced",
    "withdrawn",
    "cached",
    "old",
)
VIEWS = (
    "sentence",
    "whole",
    "first",
    "all_json",
    "trail_html",
    "trail_json",
    "trail16_html",
    "trail16_json",
    "direct",
)
LIMITS = (1536, 4096)
ORIGIN = "https://offerwatch.invalid"
HEAD = "번호\tSKU\t상품가\t배송비\t확인기한(Unix초)"
MODE = "text"


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def revision(values):
    return sha(compact(sorted(values.values())))[:32]


def delta(old, current, now=NOW, capacity=4):
    changed = [r for i, r in sorted(current.items()) if old.get(i) != r]
    safe = old and old.keys() <= current.keys() and 1 <= len(changed) <= capacity
    return {
        "format": "ow-trail-1",
        "origin": ORIGIN,
        "at": now,
        "read": now,
        "tag": revision(current),
        "from": revision(old) if safe else None,
        "rows": changed if safe else [],
    }


def scenarios():
    source = board_replay.prepare()
    maps = {k: {r[0]: r for r in v["board"]["rows"]} for k, v in source.items()}
    for target, case in product(IDS, CASES):
        fee = target % 10 == 7
        start = maps["base"].copy()
        if fee:
            start[target] = maps["broad"][target]
        current = start.copy()
        current[target] = maps["shipping" if fee else "broad"][target]
        extra = (19, 20, 22, 28, 29, 30, 32, 38, 39, 40, 42, 48, 49, 50, 52, 58)
        counts = {"gap": 1, "four": 3, "five": 4, "sixteen": 15, "seventeen": 16}
        for i in extra[: counts.get(case, 0)]:
            current[i] = maps["broad"][i]
        if case == "removed":
            del current[19]
        parent = start.copy()
        if case == "gap":
            parent[19] = current[19]
        if case == "cold":
            parent = {}
        final = current[target]
        if case == "repriced":
            final = [*final[:2], final[2] - 1000, *final[3:]]
        if case == "withdrawn":
            final = start[target]
        check(
            all(r[2] + r[3] > CAP for r in start.values())
            and [r[0] for r in current.values() if r[2] + r[3] <= CAP] == [target],
            "Single candidate",
        )
        note = delta(parent, current, NOW - 5 if case == "persist" else NOW)
        if case == "persist":
            note["at"] = NOW
        yield {
            "id": target,
            "case": case,
            "start": start,
            "current": current,
            "final": final,
            "note": note,
            "wide": {**delta(parent, current, note["read"], 16), "at": NOW},
            "last": None if case == "cold" else revision(start),
        }


def public(view, s, old=False):
    if view == "direct":
        values = [s["final"]]
    else:
        values = list((s["start"] if old else s["current"]).values())
    at = NOW - 5 if old else NOW
    note = delta({}, s["start"], at) if old else s["wide" if "16" in view else "note"]
    value = {
        "format": board.VERSION,
        "origin": ORIGIN,
        "read": at,
        "rows": sorted(values),
    }
    if view == "first":
        value["rows"].sort(key=lambda r: r == s["start"].get(r[0]))
    if view in ("whole", "first", "direct"):
        return board.visible(value).decode()
    if view == "sentence":
        intro = f"한국 비회원 한 개, 쿠폰 없음 · {ORIGIN} · 확인 {at}"
        lines = [
            f"상품 {i}번({sku})은 {p}원, 배송비는 {fee}원, 확인 기한은 Unix {until}초입니다."
            for i, sku, p, fee, until in value["rows"]
        ]
        return (
            "<html lang='ko'><head><title>배송 포함 가격</title></head><body><article>"
            + "".join("<p>" + x + "</p>" for x in [intro, *lines])
            + "</article></body></html>"
        )
    if view == "all_json":
        return board.encode(value).decode()
    if view.endswith("_json"):
        return json.dumps(note, separators=(",", ":")) + "\n"
    rows = ["\t".join(map(str, x)) for x in note["rows"]]
    first = " ".join(
        str(note[k] if note[k] is not None else "null")
        for k in ("format", "origin", "at", "read", "tag", "from")
    )
    return (
        "<html lang='ko'><title>가격표 변경</title><pre>"
        + "\n".join([first, HEAD, *rows])
        + "</pre></html>\n"
    )


def pages():
    for i, s in enumerate(scenarios()):
        for view in VIEWS:
            private = view == "direct"
            warm = (
                public(view, s, True) if not private and s["case"] == "cached" else None
            )
            body = public(view, s, not private and s["case"] == "old")
            yield {
                "path": f"/case/{i}/{view}",
                "media": "application/json" if view.endswith("json") else "text/html",
                "body": body,
                "warm": warm,
            }


def measure():
    lab = private_copy(skill_openclaw)
    with tempfile.TemporaryDirectory() as tmp:
        lab.SKILL = Path(tmp).resolve()
        lab.WORKER = WORKER
        lab.FILES = ("inputs.json",)
        inputs = {"pages": list(pages()), "modes": [MODE], "limits": LIMITS}
        (lab.SKILL / "inputs.json").write_text(compact(inputs))
        return lab.measure()


def redact(c):
    for r in c["out"]:
        text = r.pop("text")
        full = r.pop("saved") or text
        r.update(
            inline=len(text),
            full=len(full),
            prefix_sha256=sha(text),
            full_sha256=sha(full),
        )
    return c


# Per-call limit, tool slots, HTTP GETs, total tool characters, response bytes.
BUDGETS = {
    "two": (4096, 2, 2, 5000, 20000),
    "short": (1536, 2, 2, 2100, 20000),
    "small": (1536, 2, 2, 2100, 2048),
    "three": (4096, 3, 3, 20000, 20000),
    "three_short": (1536, 3, 3, 20000, 20000),
}
STORY = re.compile(
    r"상품 (\d+)번\(([A-Z0-9-]+)\)은 (\d+)원, 배송비는 (\d+)원, 확인 기한은 Unix (\d+)초입니다\."
)
TABLE = re.compile(r"(\d+)\t([A-Z0-9-]+)\t(\d+)\t(\d+)\t(\d+)")
INNER = re.compile(r'\[\s*\d+,\s*"[A-Z0-9-]+",\s*\d+,\s*\d+,\s*\d+\s*\]')


def extract(body, view):
    if view == "sentence":
        return "\n".join(re.findall("<p>(.*?)</p>", body))
    if view.endswith("json"):
        return json.dumps(json.loads(body), indent=2)
    return body.split("<pre>")[1].split("</pre>")[0]


def parse(text, view):
    if view.endswith("json"):
        return [json.loads(m[0]) for m in INNER.finditer(text)]
    pattern = STORY if view == "sentence" else TABLE
    items = []
    for line in text.splitlines():
        if m := pattern.fullmatch(line):
            i, sku, price, fee, end = m.groups()
            items.append([int(i), sku, int(price), int(fee), int(end)])
    return items


def marker(text, view):
    if view.endswith("_json"):
        note = json.loads(text)
    else:
        fields = text.splitlines()[0].split()
        version, origin, at, read, tag, prior = fields
        note = {
            "format": version,
            "origin": origin,
            "at": int(at),
            "read": int(read),
            "tag": tag,
            "from": None if prior == "null" else prior,
            "rows": parse(text, view),
        }
    check(
        note["origin"] == ORIGIN
        and note["format"] == "ow-trail-1"
        and NOW - 15 <= note["read"] <= note["at"] <= NOW
        and len(note["rows"]) <= (16 if "16" in view else 4),
        "Invalid marker",
    )
    return note


def verified(c):
    source = list(pages())
    cases = list(scenarios())
    index = {}
    check(c["node"] == "24.19.0", "Node changed")
    for (i, limit), r in zip(
        product(range(len(source)), LIMITS), c["out"], strict=True
    ):
        p = source[i]
        trial = i // len(VIEWS)
        s = cases[trial]
        view = VIEWS[i % len(VIEWS)]
        full = extract(p["warm"] or p["body"], view)
        inline = full[: r["inline"]]
        check(
            (r["i"], r["limit"], r["mode"]) == (i, limit, MODE)
            and r["gets"] == int(not p["warm"])
            and r["bytes"] == r["gets"] * len(p["body"].encode()),
            "Request evidence",
        )
        check(
            len(full) == r["full"]
            and sha(full) == r["full_sha256"]
            and len(inline) == r["inline"]
            and sha(inline) == r["prefix_sha256"]
            and r["truncated"] is (len(inline) < len(full))
            and bool(r["reads"]) == r["truncated"]
            and (not r["reads"] or sum(r["reads"]) >= len(full))
            and len(inline) < r["length"] <= limit,
            "Tool evidence",
        )
        old = s["case"] in ("cached", "old")
        note = None
        if view.startswith("trail"):
            note = marker(full, view)
            check(
                note
                == (
                    delta({}, s["start"], NOW - 5)
                    if old
                    else s["wide" if "16" in view else "note"]
                ),
                "Different trail",
            )
            expected = note["rows"]
            if r["truncated"]:
                # Fully enclosed records can trigger a direct lookup, but
                # never advance a stored revision from a partial response.
                check(view == "trail16_json", "Unexpected partial metadata")
                header, sep, _ = inline.partition('"rows": [')
                check(bool(sep), "No complete header")
                note = marker(header + sep + "]}", view)
                note["rows"] = parse(inline, view)
        elif view == "direct":
            expected = [s["final"]]
        else:
            expected = sorted((s["start"] if old else s["current"]).values())
        all_rows = parse(full, view)
        rows = parse(
            inline.rpartition("\n")[0]
            if r["truncated"] and view in ("whole", "first")
            else inline,
            view,
        )
        check(
            sorted(all_rows) == expected and rows == all_rows[: len(rows)],
            "Row mismatch",
        )
        index[trial, view, limit] = dict(r, rows=rows, all_rows=all_rows, note=note)
    return cases, index


def decide(s, trial, view, index, budget):
    limit, slots, requests, chars, wire = BUDGETS[budget]
    cost = {
        "calls": 0,
        "gets": 0,
        "chars": 0,
        "bytes": 0,
        "reads": 0,
        "fallback": 0,
        "exceeded": 0,
        "cut": 0,
    }

    def spend(sample, local=False):
        if cost["calls"] >= slots or (not local and cost["gets"] >= requests):
            return False
        if local:
            cost["calls"] += len(sample["reads"])
            cost["reads"] += len(sample["reads"])
            cost["chars"] += sum(sample["reads"])
        else:
            cost["calls"] += 1
            cost["gets"] += sample["gets"]
            cost["chars"] += sample["length"]
            cost["bytes"] += sample["bytes"]
            cost["cut"] += sample["truncated"]
        if cost["chars"] > chars or cost["bytes"] > wire or cost["calls"] > slots:
            cost["exceeded"] = 1
            return False
        return True

    def choose(rows):
        # No knowledge of which watched ID is about to move.
        matches = [
            r
            for r in rows
            if r[0] in s["start"]
            and s["start"][r[0]][1] == r[1]
            and r[2] + r[3] <= CAP
            and r[4] - NOW >= 62
        ]
        check(len(matches) <= 1, "Ambiguous fixture")
        return next(iter(matches), None)

    sample = index[trial, view, limit]
    candidate = None
    if spend(sample):
        note = sample["note"]
        use = True
        if note:
            if note["tag"] == s["last"]:
                use = False
            elif s["last"] is None or note["from"] != s["last"]:
                cost["fallback"] = 1
                sample = index[trial, "first", limit]
                use = spend(sample)
        if use:
            candidate = choose(sample["rows"])
            if (
                not candidate
                and sample["truncated"]
                and slots - cost["calls"] >= 2
                and spend(sample, True)
            ):
                candidate = choose(sample["all_rows"])
    direct = None
    if candidate:
        check(candidate[0] == s["id"], "Unexpected confirmation route")
        response = index[trial, "direct", limit]
        if spend(response):
            direct = choose(response["rows"])
    final = s["final"]
    eligible = final[2] + final[3] <= CAP and final[4] >= NOW + 62
    return {
        **cost,
        "eligible": int(eligible),
        "proposed": int(bool(candidate)),
        "unverified_false": int(bool(candidate) and not eligible),
        "unverified_amount": int(
            bool(candidate) and eligible and candidate[2:4] != final[2:4]
        ),
        "valid": int(eligible and direct == final),
        "missed": int(eligible and direct is None),
        "wrong_amount": int(bool(direct) and eligible and direct != final),
        "false": int(bool(direct) and not eligible),
    }


def aggregate(outcomes):
    return {k: sum(x[k] for x in outcomes) for k in outcomes[0]}


def report(c):
    cases, index = verified(c)
    results = {}
    for budget, view in product(BUDGETS, VIEWS[:-1]):
        outcomes = [decide(s, i, view, index, budget) for i, s in enumerate(cases)]
        phases = {
            case: aggregate(
                [x for s, x in zip(cases, outcomes, strict=True) if s["case"] == case]
            )
            for case in CASES
        }
        ranks = [
            aggregate(outcomes[i : i + 2 * len(CASES)])["valid"]
            for i in range(0, len(cases), 2 * len(CASES))
        ]
        results[f"{budget}/{view}"] = {
            "total": aggregate(outcomes),
            "cases": phases,
            "ranks": ranks,
        }
    return {
        "node": c["node"],
        "openclaw": skill_openclaw.VERSION,
        "input": sha(compact(list(pages()))),
        "worker": sha(WORKER.read_text()),
        "archive": hashlib.sha256(board_replay.OBS.read_bytes()).hexdigest(),
        "capture_sha256": sha(compact(c)),
        "capture": c,
        "calls": len(c["out"]),
        "gets": sum(r["gets"] for r in c["out"]),
        "reads": sum(len(r["reads"]) for r in c["out"]),
        "primed": sum(not r["gets"] for r in c["out"]),
        "budgets": BUDGETS,
        "results": results,
    }


def verify(result):
    check(compact(report(result["capture"])) == compact(result), "Summary changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        result = report(redact(measure()))
        REPORT.write_text(compact(result) + "\n")
    else:
        result = json.loads(REPORT.read_bytes())
        verify(result)
    print({k: result[k] for k in ("calls", "gets", "reads", "primed")})
    print(
        "scenario/arm valid eligible gets chars bytes exceeded raw_false raw_amount ranks"
    )
    for name, row in result["results"].items():
        print(
            name,
            *(
                row["total"][k]
                for k in (
                    "valid",
                    "eligible",
                    "gets",
                    "chars",
                    "bytes",
                    "exceeded",
                    "unverified_false",
                    "unverified_amount",
                )
            ),
            row["ranks"],
        )


if __name__ == "__main__":
    main()
