"""Measure delivery-total and expiry retention through isolated OpenClaw tools."""

import argparse
import hashlib
import json
import re
import tempfile
from datetime import datetime, timedelta, timezone
from itertools import product
from pathlib import Path

from optional import skill_openclaw
from optional.parcel_agent import pack, unpack
from optional.placement import private_copy
from optional.return_agent import check, compact

REPORT = skill_openclaw.ROOT / "results/board-agent.json"
WORKER = Path(__file__).with_suffix(".cjs")
MODES = ("text", "markdown")
LIMITS = (4096, None)  # Omit maxChars to exercise the installed default.
VIEWS = ("cards", "embedded", "hidden_only", "sentence", "brief", "json", "tsv")
NOW = datetime(2027, 3, 2, 20, 0, tzinfo=timezone(timedelta(hours=9)))
CAP = 95000
WATCH = tuple(range(95, 101))
TAIL = {
    95: (CAP, True, 60),
    96: (CAP + 1, True, 600),
    97: (90000, False, 600),
    98: (91000, True, 59),
    99: (92000, True, 600),
    100: (93000, True, 601),
}
HEADER = "ID SKU 배송포함원 재고(O/X) 마감(2027-03-02한국시각)"
FIELDS = ("id", "sku", "total_krw", "in_stock", "until")


def row(i):
    amount, stock, seconds = TAIL.get(
        i, (80000 + (i * 5417) % 30000, i % 7 != 0, (59, 60, 300, 3600, 610)[i % 5])
    )
    return dict(
        zip(
            FIELDS,
            (
                i,
                f"DL-{i}",
                amount,
                stock,
                (NOW + timedelta(seconds=seconds)).isoformat(),
            ),
            strict=True,
        )
    )


def board(case):
    rows = [row(i) for i in range(1, 101)]
    if case == "reverse":
        rows.reverse()
    elif case == "moved":
        rows.insert(0, rows.pop())
    elif case == "updated":
        rows[95]["total_krw"] = CAP
        rows[96]["in_stock"] = True
        rows[98]["total_krw"] = CAP + 1
        rows[99]["sku"] = "DL-100B"
    return rows


def describe(r, view):
    i, sku, total, stock, end = (r[k] for k in FIELDS)
    state = "재고 있음" if stock else "품절"
    if view in ("tsv", "brief"):
        sep = "\t" if view == "tsv" else " "
        return sep.join([str(i), sku, str(total), "O" if stock else "X", end[11:19]])
    if view == "sentence":
        return f"상품 {i}번({sku})은 한 개 배송 포함 {total:,}원이며 {state}, 마감은 {end}입니다."
    fee = (0, 3000, 5000, 4000)[i % 4]
    color = ("흰색", "검정", "연두", "노랑", "파랑")[i % 5]
    name = ("집게형", "휴대용", "접이식", "탁상용")[i % 4]
    copy = (
        f"인기 조명 {i}번 · {name} 독서등 {color} · SKU {sku}. "
        "작은 책상 위에서 책을 읽거나 메모를 할 때 쓰는 조명입니다. 각도를 조절해 원하는 부분을 비출 수 있습니다. "
        "다른 색상을 원하시면 목록에서 해당 색상의 상품을 골라 주세요. "
        "상세 사진은 화면 설정과 주변 밝기에 따라 실제 색상과 차이가 있을 수 있습니다. "
        f"판매가 {total - fee:,}원, {state}."
    )
    if view != "hidden_only":
        copy += f" 배송비 {fee:,}원, 국내 한 개 합계 {total:,}원. 할인 종료 {end}."
    return copy


def render(view, rows):
    data = compact(rows)
    if view == "json":
        return "application/json", data
    lines = [describe(r, view) for r in rows]
    if view == "tsv":
        return "text/tab-separated-values", "\n".join(
            [HEADER.replace(" ", "\t"), *lines]
        )
    content = "".join("<p>" + line + "</p>" for line in lines)
    if view == "brief":
        content = "<pre>" + "\n".join([HEADER, *lines]) + "</pre>"
    script = (
        f'<script type="application/json">{data}</script>'
        if view in ("embedded", "hidden_only")
        else ""
    )
    return "text/html", (
        '<!doctype html><html lang="ko"><head><meta charset="utf-8">'
        "<title>인기 독서등</title></head><body><main><article><h1>인기 독서등</h1>"
        + content
        + "</article></main>"
        + script
        + "</body></html>"
    )


def corpus():
    pages = []
    for view in VIEWS:
        for case, size in [
            ("same", 100),
            ("same", 25),
            ("same", 10),
            ("reverse", 100),
            ("updated", 10),
            ("moved", 10),
        ]:
            rows = board(case)
            for start in range(90 if case in ("updated", "moved") else 0, 100, size):
                media, body = render(view, rows[start : start + size])
                path = f"/popular/{view}?offset={start}&count={size}"
                pages.append(
                    {
                        "view": view,
                        "case": case,
                        "size": size,
                        "start": start,
                        "path": path,
                        "media": media,
                        "body": body,
                    }
                )
    return pages


def measure():
    lab = private_copy(skill_openclaw)
    with tempfile.TemporaryDirectory() as temp:
        lab.SKILL = Path(temp).resolve()
        lab.WORKER = WORKER
        lab.FILES = ("inputs.json",)
        data = {"pages": corpus(), "modes": MODES, "limits": LIMITS}
        (lab.SKILL / "inputs.json").write_text(compact(data))
        return lab.measure()


ISO = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+09:00"
MONEY = r"[1-9]\d{0,2}(?:,\d{3})*"
LONG = re.compile(
    rf"인기 조명 (\d+)번 · [^·]+ · SKU ([A-Z0-9-]+)\. .*?판매가 ({MONEY})원, "
    rf"(재고 있음|품절)\. 배송비 (0|{MONEY})원, 국내 한 개 합계 ({MONEY})원\. 할인 종료 ({ISO})\."
)
SHORT = re.compile(
    rf"상품 (\d+)번\(([A-Z0-9-]+)\)은 한 개 배송 포함 ({MONEY})원이며 "
    rf"(재고 있음|품절), 마감은 ({ISO})입니다\."
)
COLUMNS = re.compile(r"(\d+) ([A-Z0-9-]+) (\d+) (O|X) (\d{2}:\d{2}:\d{2})")


def valid(r):
    if not isinstance(r, dict) or set(r) != set(FIELDS):
        return False
    i, sku, total, stock, until = (r[k] for k in FIELDS)
    if not (
        type(i) is int
        and i > 0
        and isinstance(sku, str)
        and re.fullmatch(r"[A-Z0-9-]+", sku)
        and type(total) is int
        and total > 0
        and type(stock) is bool
        and isinstance(until, str)
        and re.fullmatch(ISO, until)
    ):
        return False
    try:
        datetime.fromisoformat(until)
    except ValueError:
        return False
    return True


def decode_json(text, prefix):
    # Give partial JSON the benefit of a streaming reader. An ordinary array
    # decoder cannot use even a complete first object if the response was cut.
    if not prefix:
        try:
            items = json.loads(text)
        except json.JSONDecodeError:
            return []
        return [r for r in items if valid(r)] if isinstance(items, list) else []
    rest = text.lstrip()
    decoder = json.JSONDecoder()
    rows = []
    if rest.startswith("["):
        rest = rest[1:].lstrip()
        while rest:
            try:
                record, end = decoder.raw_decode(rest)
            except json.JSONDecodeError:
                break
            if valid(record):
                rows.append(record)
            rest = rest[end:].lstrip()
            if not rest.startswith(","):
                break
            rest = rest[1:].lstrip()
    return rows


def parse(view, text, prefix=False):
    if view == "json":
        return decode_json(text, prefix)
    result = []
    heading = False
    for line in text.splitlines():
        if view in ("brief", "tsv"):
            line = line.replace("\t", " ")
            if line == HEADER:
                heading = True
            m = COLUMNS.fullmatch(line)
            if not (heading and m):
                continue
            i, sku, money, state, end = m.groups()
            end = "2027-03-02T" + end + "+09:00"
        elif view == "sentence":
            m = SHORT.fullmatch(line)
            if not m:
                continue
            i, sku, money, state, end = m.groups()
        else:
            m = LONG.fullmatch(line)
            if not m:
                continue
            i, sku, base, state, fee, money, end = m.groups()
            if int(base.replace(",", "")) + int(fee.replace(",", "")) != int(
                money.replace(",", "")
            ):
                continue
        values = (
            int(i),
            sku,
            int(money.replace(",", "")),
            state in ("O", "재고 있음"),
            end,
        )
        r = dict(zip(FIELDS, values, strict=True))
        if valid(r):
            result.append(r)
    return result


def validate(c):
    pages = corpus()
    index = {}
    check(c["node"] == "24.19.0", "Node changed")
    for (i, mode, limit), x in zip(
        product(range(len(pages)), MODES, LIMITS), c["out"], strict=True
    ):
        p = pages[i]
        case, size, start, view = (p[k] for k in ("case", "size", "start", "view"))
        check(
            (x["i"], x["mode"], x["limit"]) == (i, mode, limit)
            and x["gets"] == 1
            and x["bytes"] == len(p["body"].encode())
            and x["extractor"]
            == {"tsv": "raw", "json": "json"}.get(view, "readability"),
            "GET evidence",
        )
        text = x["text"]
        full = x["saved"] or text
        check(
            len(text) < x["length"] <= (limit or 20000)
            and full.startswith(text)
            and x["truncated"] is (len(full) > len(text))
            and bool(x["reads"]) == x["truncated"]
            and (x["saved"] is not None) == x["truncated"]
            and (not x["reads"] or sum(x["reads"]) >= len(full)),
            "Spill evidence",
        )
        source = board(case)[start : start + size]
        if view == "embedded":
            pair = index["cards", mode, limit, case, size, start]
            check(
                (text, x["saved"]) == (pair["text"], pair["saved"]),
                "Embedded pair differs",
            )
        if view == "hidden_only":
            check(
                compact(source) in p["body"]
                and "배송비" not in full
                and "total_krw" not in full
                and len(re.findall("판매가 ", full)) == size,
                "Hidden control",
            )
            source = []
        check(
            parse(view, full) == source,
            "Full rows " + str((view, case, size, start, mode, limit)),
        )
        rows = parse(view, text, prefix=x["truncated"])
        check(rows == source[: len(rows)], "Incorrect inline prefix")
        index[view, mode, limit, case, size, start] = x
    return index


def unique(rows):
    # Reject conflicting copies. An identical duplicate is still only one ID.
    seen = {}
    for r in rows:
        i = r["id"]
        seen[i] = r if i not in seen or seen[i] == r else None
    return {i: r for i, r in seen.items() if r}


def picks(rows, delay=0, id_only=False):
    return sorted(
        i
        for i, r in unique(rows).items()
        if i in WATCH
        and (id_only or r["sku"] == row(i)["sku"])
        and r["total_krw"] <= CAP
        and r["in_stock"]
        and datetime.fromisoformat(r["until"]) >= NOW + timedelta(seconds=60 + delay)
    )


def score(rows, expected=None, delay=0, id_only=False):
    actual = unique(rows)
    targets = board("same") if expected is None else expected
    exact = [r["id"] for r in targets if actual.get(r["id"]) == r]
    selected = picks(rows, delay, id_only)
    truth = picks(targets, delay)
    return {
        "rows": len(rows),
        "unique": len(actual),
        "exact": len(exact),
        "tail_exact": len(set(exact) & set(WATCH)),
        "selected": selected,
        "wrong": sorted(set(selected) - set(truth)),
        "missed": sorted(set(truth) - set(selected)),
    }


def summary(index, view, mode, limit):
    def sample(size=100, start=0, case="same"):
        return index[view, mode, limit, case, size, start]

    def rows(x, recover=False):
        return parse(
            view,
            (x["saved"] if recover else None) or x["text"],
            prefix=x["truncated"] and not recover,
        )

    def evaluate(group, recover=False):
        observations = [r for x in group for r in rows(x, recover)]
        return dict(
            gets=len(group),
            reads=sum(len(x["reads"]) for x in group) if recover else 0,
            bytes=sum(x["bytes"] for x in group),
            cuts=sum(x["truncated"] for x in group),
            inline_chars=sum(len(x["text"]) for x in group),
            **score(observations),
        )

    whole = [sample()]
    quarters = [sample(25, i) for i in range(0, 100, 25)]
    tens = [sample(10, i) for i in range(0, 100, 10)]
    shifted = tens[:-1] + [sample(10, 90, "moved")]
    return {
        "single": evaluate(whole),
        "read": evaluate(whole, True),
        "reversed": evaluate([sample(case="reverse")]),
        "quarter": evaluate(quarters),
        "quarter_read": evaluate(quarters, True),
        "tens": evaluate(tens),
        "last_ten": evaluate(tens[-1:]),
        "shifted": evaluate(shifted),
    }


def challenge(index):
    # Same public offset and price fields, changing state. Both answers came
    # through real GETs. The time gap and the selection rules are hypothetical.
    def read(case):
        return parse("brief", index["brief", "text", 4096, case, 10, 90]["text"])

    old, new = read("same"), read("updated")
    current = board("updated")[-10:]
    selected = picks(old)
    merged = [r if r["id"] in selected else old[i] for i, r in enumerate(new)]
    return {
        "before": score(old, board("same")[-10:]),
        "old_against_new": score(old, current),
        "confirm_picks": score(merged, current),
        "confirm_page": score(new, current),
        "id_only": score(new, current, id_only=True),
        "after_second": score(new, current, delay=1),
    }


def hidden_baseline(index):
    # Deliberately unsafe comparison: pretend that an omitted fee is zero
    # and an unknown deadline is far enough away. No added GET can be
    # credited for consulting an invisible script in the original HTML.
    pattern = re.compile(
        rf"인기 조명 (\d+)번 · [^·]+ · SKU ([A-Z0-9-]+)\. .*?판매가 ({MONEY})원, (재고 있음|품절)\."
    )
    obs = index["hidden_only", "text", 4096, "same", 100, 0]
    partial = {}
    for line in obs["saved"].splitlines():
        m = pattern.fullmatch(line)
        if m:
            i, sku, base, stock = m.groups()
            partial[int(i)] = (sku, int(base.replace(",", "")), stock == "재고 있음")
    truth = board("same")
    check(
        len(partial) == 100
        and all(
            (partial[r["id"]][0], partial[r["id"]][2]) == (r["sku"], r["in_stock"])
            for r in truth
        ),
        "Missing visible inventory",
    )
    bad = [i for i in WATCH if partial[i][1] <= CAP and partial[i][2]]
    backup = index["brief", "text", 4096, "same", 10, 90]
    recovered = parse("brief", backup["text"])
    return {
        "visible_id_sku_stock": len(partial),
        "base_differs": sum(partial[r["id"]][1] != r["total_krw"] for r in truth),
        "unsafe_selected": bad,
        "unsafe_wrong": sorted(set(bad) - set(picks(truth))),
        "alternate_last_ten": score(recovered, truth[-10:]),
        "alternate_gets": backup["gets"],
        "alternate_bytes": backup["bytes"],
    }


def digest(data):
    return hashlib.sha256(compact(data).encode()).hexdigest()


def report(c):
    index = validate(c)
    return {
        "openclaw": skill_openclaw.VERSION,
        "node": c["node"],
        "worker": hashlib.sha256(WORKER.read_bytes()).hexdigest(),
        "pages": digest(corpus()),
        "trace_sha256": digest(c),
        "capture": pack(c),
        "gets": len(index),
        "reads": sum(len(x["reads"]) for x in index.values()),
        "cuts": sum(x["truncated"] for x in index.values()),
        "pairs": sum(k[0] == "embedded" for k in index),
        "results": {
            f"{view}/{mode}/{limit or 'default'}": summary(index, view, mode, limit)
            for view, mode, limit in product(VIEWS, MODES, LIMITS)
        },
        "challenge": challenge(index),
        "hidden": hidden_baseline(index),
    }


def verify(record):
    expected = report(unpack(record["capture"]))
    check(
        compact(dict(expected, capture=None)) == compact(dict(record, capture=None)),
        "Result mismatch",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    parser.add_argument("--inspect", choices=VIEWS)
    args = parser.parse_args()
    if args.measure:
        result = report(measure())
        REPORT.write_text(compact(result) + "\n")
    else:
        result = json.loads(REPORT.read_bytes())
        verify(result)
    if args.inspect:
        item = validate(unpack(result["capture"]))[
            args.inspect, "text", 4096, "same", 100, 0
        ]
        print(json.dumps(item, ensure_ascii=False, indent=2))
        return
    print({k: result[k] for k in ("gets", "reads", "cuts", "pairs")})
    for key, table in result["results"].items():
        if "/text/" in key:
            print(key, {k: x["exact"] for k, x in table.items()})
    print(json.dumps(result["challenge"], indent=2))


if __name__ == "__main__":
    main()
