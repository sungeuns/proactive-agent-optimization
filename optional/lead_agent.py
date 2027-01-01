"""Default OpenClaw and explicit extraction modes on controlled 100-item public boards."""

import argparse
import hashlib
import json
import re
import tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from itertools import product
from math import comb
from pathlib import Path

from optional import board_replay, skill_openclaw
from optional.placement import private_copy
from optional.return_agent import check, compact
from tools import board

REPORT = board_replay.ROOT / "results/lead-agent.json"
WORKER = Path(__file__).with_suffix(".cjs")
MODES = (None, "markdown", "text")
LIMITS = (None, 4096, 1536)
VIEWS = (
    "story",
    "table",
    "table_changes",
    "compact",
    "lead",
    "price",
    "amount_drop",
    "drop",
    "json",
    "json_changes",
    "article",
)
EXTRAS = (
    "intro",
    "after",
    "aside",
    "hidden",
    "fake",
    "lookalike",
    "wrong_host",
    "expired",
)
ORIGIN = "https://offerwatch.invalid"
TITLE = "독서등 배송 포함가"
COLUMNS = "번호\tSKU\t상품가\t배송비\t확인기한(Unix초)"
COPY = (
    "일반 지역에 발송하는 단순 상품별 예상 금액입니다. 배송지와 수량에 따라 결제 단계의 금액이 달라질 수 있습니다. "
    "상품을 선택하기 전에 아래 표에서 상품 번호와 구성 코드를 확인하세요. 배송비는 상품별로 적혀 있으며 쿠폰은 적용하지 않았습니다. 품절된 상품은 표시하지 않습니다."
)
KST = timezone(timedelta(hours=9))
DATE = "%Y년 %m월 %d일 %H시 %M분 %S초"
CAP = 100000


def cases():
    data = board_replay.prepare()
    prices = {k: {r[0]: r for r in s["board"]["rows"]} for k, s in data.items()}
    base = prices["base"]
    broad = prices["broad"]
    ship = prices["shipping"]
    tail = ship.copy()
    for i in (85, 86, 87, 95, 96, 97, 105, 106, 107):
        tail[i] = broad[i]
    noisy = tail.copy()
    for i, r in ship.items():
        if r[2] + r[3] > CAP and broad[i] != r:
            noisy[i] = broad[i]
    # The first four start from archived prices. In the rest, recombine only
    # earlier rows. The current page and its independent carts remain intact.
    pairs = {
        "sparse": ("sparse", base, base),
        "broad": ("broad", base, base),
        "all": ("shipping", base, base),
        "fee": ("shipping", broad, broad),
        "tail": ("shipping", tail, tail),
        "noise": ("shipping", noisy, noisy),
        "missed": ("shipping", tail, base),
        "quiet": ("shipping", ship, base),
    }
    result = {}
    for name, (phase, previous, client) in pairs.items():
        value = data[phase]["board"]
        truth = data[phase]["carts"]
        check(
            len(truth) == len(value["rows"]) == 100
            and all(
                i in truth
                and truth[i] == unit + fee
                and client[i][1] == sku
                and end - value["read"] >= 62
                for i, sku, unit, fee, end in value["rows"]
            ),
            "Unbound cart",
        )
        approved = {i: r[1] for i, r in client.items() if r[2] + r[3] > CAP}
        result[name] = {
            "value": value,
            "prior": previous,
            "approved": approved,
            "eligible": {i for i in approved if truth[i] <= CAP},
        }
    return result


def ordered(view, case):
    value, prior = case["value"], case["prior"]
    rows = sorted(value["rows"])
    if view in (
        "lead",
        "table_changes",
        "json_changes",
        "article",
        "intro",
        "after",
        "aside",
        "hidden",
    ):
        rows.sort(key=lambda row: row == prior[row[0]])
    if view in ("table", "price"):
        rows.sort(key=lambda row: row[2] + row[3])
    if view == "drop":
        rows.sort(key=lambda row: Fraction(row[2] + row[3], sum(prior[row[0]][2:4])))
    if view == "amount_drop":
        rows.sort(key=lambda row: row[2] + row[3] - sum(prior[row[0]][2:4]))
    if view in ("fake", "lookalike"):
        # Contradict the final row or use a similar but different SKU.
        i, sku, _, fee, end = rows[-1]
        rows.insert(0, [i, sku + ("0" if view == "lookalike" else ""), 95000, fee, end])
    if view == "wrong_host":
        value = {**value, "origin": "https://unrelated.invalid"}
    if view == "expired":
        value = {**value, "read": value["read"] - 16}
    return {**value, "rows": rows}


def intro(value):
    return (
        f"한국 비회원 한 개, 쿠폰 없음 · 원 · {value['origin']} · 확인 {value['read']}"
    )


def sentence(row):
    i, sku, p, fee, until = row
    end = datetime.fromtimestamp(until, KST).strftime(DATE)
    return f"상품 {i}번({sku})은 {p:,}원, 배송비는 {fee:,}원입니다. 이 견적은 한국 시각 {end}까지 유효합니다."


def page(view, case):
    obj = ordered(view, case)
    rows = obj["rows"]
    heading = "<h1>" + TITLE + "</h1><p>" + intro(obj) + "</p>"
    if view.startswith("json"):
        body = board.encode(obj).decode()
    elif view in (
        "story",
        "table",
        "table_changes",
        "article",
        "intro",
        "after",
        "aside",
    ):
        if view.startswith("table"):
            head = (
                "<tr>" + "".join(f"<th>{s}</th>" for s in COLUMNS.split("\t")) + "</tr>"
            )
            data = "".join(
                "<tr>" + "".join(f"<td>{v}</td>" for v in row) + "</tr>" for row in rows
            )
            content = (
                heading
                + "<table><thead>"
                + head
                + "</thead><tbody>"
                + data
                + "</tbody></table>"
            )
        elif view == "story":
            content = heading + "".join("<p>" + sentence(row) + "</p>" for row in rows)
        else:
            pre = "<pre>" + board.visible(obj, False).decode().strip() + "</pre>"
            desc = heading + "<p>" + COPY + "</p>"
            content = {
                "article": pre,
                "intro": desc + pre,
                "after": pre + desc,
                "aside": desc + "<aside>" + pre + "</aside>",
            }[view]
        body = (
            '<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>'
            + TITLE
            + "</title></head><body><main><article>"
            + content
            + "</article></main></body></html>"
        )
    else:
        body = board.visible(obj).decode()
        if view == "hidden":
            body = body.replace(
                "</html>",
                '<script type="application/json">'
                + board.encode(obj).decode()
                + "</script></html>",
            )
    return {
        "path": "/board",
        "media": "application/json" if view.startswith("json") else "text/html",
        "body": body,
    }


def designs():
    data = cases()
    return [
        (case, view, page(view, data[case]))
        for case, view in [*product(data, VIEWS), *(("all", k) for k in EXTRAS)]
    ]


def measure():
    lab = private_copy(skill_openclaw)
    with tempfile.TemporaryDirectory() as tmp:
        lab.SKILL = Path(tmp).resolve()
        lab.WORKER = WORKER
        lab.FILES = ("inputs.json",)
        inputs = {"pages": [x[2] for x in designs()], "modes": MODES, "limits": LIMITS}
        (lab.SKILL / "inputs.json").write_text(compact(inputs))
        return lab.measure()


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def redact(c):
    # Hash the inline text and the complete tool output, with exact lengths.
    for x in c["out"]:
        inline = x.pop("text")
        full = x.pop("saved") or inline
        x.update(
            inline=len(inline),
            full=len(full),
            prefix_sha256=sha(inline),
            full_sha256=sha(full),
        )
    return c


def reconstruction(view, case, mode):
    """Reject unknown extraction output by hashing this reconstruction against the trace."""
    obj = ordered(view, case)
    if view.startswith("json"):
        return json.dumps(obj, indent=2)
    heading = ("## " if mode == "markdown" else "") + TITLE + "\n" + intro(obj)
    rows = obj["rows"]
    if view == "story":
        return heading + "\n" + "\n".join(map(sentence, rows))
    if view.startswith("table"):
        return (
            heading
            + "\n"
            + COLUMNS.replace("\t", " | ")
            + "\n"
            + "\n".join(" | ".join(map(str, r)) for r in rows)
        )
    pre = board.visible(obj, False).decode().strip()
    if mode == "markdown":
        pre = "```\n" + pre + "\n```"
    desc = heading + "\n" + COPY
    return {
        "intro": desc + "\n\n" + pre,
        "after": pre + "\n\n" + desc,
        "aside": desc,
    }.get(view, pre)


def watches(n, m, k, width=5):
    """Count subsets of approved items, conditioning on at least one qualifying item."""
    check(0 <= k <= m <= n and 1 <= width <= n, "Invalid watch counts")
    none = comb(n - m, width)
    return {
        "possible": comb(n, width) - none,
        "some": comb(n, width) - comb(n - k, width),
        "all": comb(n - m + k, width) - none,
    }


def parse_rows(text, view):
    if view.startswith("json"):
        # Generous to JSON: a local prefilter may identify complete inner rows.
        for raw in re.findall(
            r'\[\s*[0-9]+,\s*"[A-Za-z0-9.-]+",\s*[0-9]+,\s*[0-9]+,\s*[0-9]{10}\s*\]',
            text,
        ):
            yield json.loads(raw)
        return
    for line in text.splitlines():
        if view == "story":
            match = re.fullmatch(
                r"상품 (\d+)번\(([A-Za-z0-9.-]+)\)은 ([\d,]+)원, 배송비는 ([\d,]+)원입니다\. 이 견적은 한국 시각 (.+)까지 유효합니다\.",
                line,
            )
            if match:
                i, sku, price, fee, end = match.groups()
                yield [
                    int(i),
                    sku,
                    int(price.replace(",", "")),
                    int(fee.replace(",", "")),
                    int(datetime.strptime(end, DATE).replace(tzinfo=KST).timestamp()),
                ]
        else:
            match = re.fullmatch(
                r"(\d+)\t([A-Za-z0-9.-]+)\t(\d+)\t(\d+)\t(\d{10})",
                line.replace(" | ", "\t"),
            )
            if match:
                i, sku, price, fee, end = match.groups()
                yield [int(i), sku, int(price), int(fee), int(end)]


def evaluate(text, view, case):
    expected = {r[0]: r for r in case["value"]["rows"]}
    approved = case["approved"]
    now = case["value"]["read"]
    if view.startswith("json"):
        scope = re.search(r'"origin": "([^"]+)",\s*"read": (\d{10})', text)
    else:
        scope = re.search(r"(https?://\S+) · 확인 (\d{10})", text)
    valid = bool(scope and scope[1] == ORIGIN and 0 <= now - int(scope[2]) <= 15)
    rows = list(parse_rows(text, view))
    seen = Counter(r[0] for r in rows)
    proposed = {
        i: (unit + fee)
        for i, sku, unit, fee, end in rows
        if valid
        and seen[i] == 1
        and approved.get(i) == sku
        and end - now >= 62
        and unit + fee <= CAP
    }
    eligible = case["eligible"]
    hits = {
        i
        for i, amount in proposed.items()
        if i in eligible and sum(expected[i][2:4]) == amount
    }
    wrong = sum(amount != sum(expected[i][2:4]) for i, amount in proposed.items())
    return {
        "rows": len(rows),
        "exact": sum(expected.get(r[0]) == r and seen[r[0]] == 1 for r in rows),
        "scope": valid,
        "hit": len(hits),
        "miss": len(eligible - hits),
        "false": len(proposed) - len(hits),
        "wrong_amount": wrong,
        "five": watches(len(approved), len(eligible), len(hits)),
    }


def report(capture):
    data = cases()
    pages = designs()
    scores = []
    baseline = {}
    recovered = {}
    seen_full = {}
    for x, (i, mode, limit) in zip(
        capture["out"], product(range(len(pages)), MODES, LIMITS), strict=True
    ):
        name, view, p = pages[i]
        check(
            (x["i"], x["mode"], x["limit"]) == (i, mode, limit)
            and x["gets"] == 1
            and x["actual"] == (mode or "markdown")
            and x["bytes"] == len(p["body"].encode()),
            "Fetch",
        )
        expected_extractor = (
            "json"
            if view.startswith("json")
            else "readability"
            if view
            in ("table", "story", "table_changes", "article", "intro", "after", "aside")
            else "raw-html"
        )
        check(x["extractor"] == expected_extractor, "Extractor changed")
        case = data[name]
        full = reconstruction(view, case, x["actual"])
        inline = full[: x["inline"]]
        check(
            sha(full) == x["full_sha256"]
            and sha(inline) == x["prefix_sha256"]
            and x["full"] == len(full)
            and len(inline) == x["inline"],
            "Extraction mismatch",
        )
        spill = full != inline
        check(
            spill == x["truncated"] == bool(x["reads"])
            and x["length"] == len(inline) + (471 if spill else 313)
            and x["reads"] == ([len(full) + 313] if spill else [])
            and (limit is None or x["length"] <= limit),
            "Length mismatch",
        )
        if mode is None:
            baseline[i, limit] = x
        if mode == "markdown":
            check(
                x == {**baseline[i, limit], "mode": "markdown"},
                "Default differs from markdown",
            )
        digest = (name, view, x["full_sha256"])
        if digest not in seen_full:
            seen_full[digest] = evaluate(full, view, case)
        fullscore = seen_full[digest]
        check(recovered.setdefault(i, fullscore) == fullscore, "Complete text differs")
        if view in VIEWS:
            check(
                fullscore["exact"] == 100
                and not fullscore["miss"]
                and not fullscore["false"],
                "Lost rows",
            )
        scores.append(evaluate(inline, view, case) if spill else fullscore)
    return {
        "capture": capture,
        "scores": scores,
        "complete": list(recovered.values()),
        "summary": {
            "gets": sum(x["gets"] for x in capture["out"]),
            "reads": sum(len(x["reads"]) for x in capture["out"]),
            "extractors": dict(Counter(x["extractor"] for x in capture["out"])),
            "text_differs": sum(
                scores[i] != scores[i + 2 * len(LIMITS)]
                for i, x in enumerate(capture["out"])
                if x["mode"] is None
            ),
        },
        "pages": [[k, v, sha(p["body"])] for k, v, p in pages],
        "cases": {
            k: {
                "changed": sum(r != c["prior"][r[0]] for r in c["value"]["rows"]),
                "eligible": len(c["eligible"]),
                "approved": len(c["approved"]),
            }
            for k, c in data.items()
        },
        "source": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (WORKER, board_replay.OBS)
        },
        "openclaw": skill_openclaw.VERSION,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        data = report(redact(measure()))
        REPORT.write_text(compact(data) + "\n")
    else:
        data = json.loads(REPORT.read_bytes())
        check(report(data["capture"]) == data, "Saved report differs")
    print(len(data["scores"]), "retrievals verified")


if __name__ == "__main__":
    main()
