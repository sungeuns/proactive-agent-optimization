"""Observe a real local plugin output and compare controlled edits of its wrapper and placement."""

import argparse
import json
import re
import tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from itertools import product
from pathlib import Path

from optional import counter_agent as agent
from optional import counter_woo, placement
from optional.return_agent import check, compact
from tools import counter

REPORT = agent.REPORT.with_name("counter-reader.json")
PHP = REPORT.parents[1] / "woocommerce/offerwatch-counter/offerwatch-counter.php"
BLOCK = re.compile(r'<(aside|div) class="offerwatch-counter"[^>]*>.*?</\1>', re.DOTALL)
TAG = ("aside", "div")
STATE = ("shipping", "fee")
PARAS = (0, 3, 80)


def make_variants(page):
    (m,) = BLOCK.finditer(page)
    _, cart, anchor, _ = agent.positions(page)
    check(m.end() <= cart, "Not in summary")
    words = placement.COPY["ko"]
    for n in PARAS:
        desc = "".join(f"<p>{i + 1}. {words[i % len(words)]}</p>" for i in range(n))
        for placement_name in ("summary", "front") if n else ("summary",):
            for tag in TAG:
                b = (
                    m.group()
                    .replace("<" + m[1] + " ", "<" + tag + " ")
                    .replace("</" + m[1] + ">", "</" + tag + ">")
                )
                head = b if placement_name == "summary" else ""
                first = b if placement_name == "front" else ""
                article = (
                    f"<article><h2>상품 설명</h2>{first}{desc}</article>" if n else ""
                )
                body = (
                    page[: m.start()]
                    + head
                    + page[m.end() : anchor]
                    + article
                    + page[anchor:]
                )
                yield f"{n}/{placement_name}/{tag}", body


def insert(shop, folder):
    began = counter.now()
    policy = {
        "origin": counter.client.LAB,
        "product": [11, "LEAD-B"],
        "until": began // 1000 + 180,
        "interval": 5,
        "budget": 1,
        "ttl": 90,
    }
    counter.begin(folder, policy)
    cart = shop("cart:11")
    q = {
        "began": began,
        "ready": counter.now(),
        "expires": began + 90000,
        "values": [cart[k] for k in ("unit", "shipping", "fee", "total")],
    }
    with counter.state.exclusive(folder) as fd:
        counter.state.save(
            folder,
            fd,
            counter.current(folder) | {"spent": 1, "last": began, "quote": q},
        )
    record = shop(("insert", 11, folder))
    counter.stop(folder)
    page = record.pop("html")
    (m,) = BLOCK.finditer(page)
    return {
        "tag": m[1],
        "quote": q,
        "source": agent.sha(page),
        "theme": record["theme"],
    }, page


def capture():
    specs = {}
    pages = {}
    php = agent.sha(PHP.read_text())
    with tempfile.TemporaryDirectory() as tmp, counter_woo.fixture() as shop:
        for stage in counter_woo.STEPS:
            shop(stage)
            if stage not in STATE:
                continue
            spec, page = insert(shop, Path(tmp) / stage)
            specs[stage] = spec
            for key, body in make_variants(page):
                pages[stage + "/" + key] = body
            check(
                pages[f"{stage}/0/summary/{spec['tag']}"] == page, "Modified original"
            )
            if stage == "fee":
                break
    check(php == agent.sha(PHP.read_text()), "Plugin changed")
    result = agent.openclaw(list(pages.values()))
    for row in result["out"]:
        for key in ("text", "saved"):
            raw = row.pop(key)
            row[key] = [
                s.strip()
                for s in (raw or "").splitlines()
                if any(
                    v in s
                    for v in (
                        "한국 비회원",
                        "시험 배송지",
                        "한국 시각",
                        "추가비",
                        "결제 전",
                    )
                )
            ]
            row[key + "_hash"] = agent.sha(raw) if raw else None
    return {"php": php, "specs": specs, "pages": list(pages), "openclaw": result}


def expected(q):
    def kst(ms):
        return datetime.fromtimestamp(
            ms // 1000, timezone(timedelta(hours=9))
        ).strftime("%Y-%m-%d %H:%M:%S")

    _, ship, fee, total = q["values"]
    return [
        f"한국 비회원 1개 · LEAD-B · 배송 포함 {total:,}원",
        f"시험 배송지 04524 · 배송비 {ship:,}원 · 추가비 {fee:,}원 · 쿠폰 없음",
        f"한국 시각 {kst(q['ready'])} 확인 · {kst(q['expires'])}까지 참고 · 결제 전 재확인",
    ]


def report(c):
    check(re.fullmatch("[0-9a-f]{64}", c["php"]), "No plugin digest")
    names = [
        f"{stage}/{n}/{pos}/{tag}"
        for stage in STATE
        for n in PARAS
        for pos in (("summary", "front") if n else ("summary",))
        for tag in TAG
    ]
    check(names == c["pages"], "Missing or swapped condition")
    for stage, fee in zip(STATE, (0, 2200), strict=True):
        spec = c["specs"][stage]
        q = spec["quote"]
        check(spec["tag"] in TAG and spec["theme"] == "ipsum", "Unexpected output")
        check(q["values"] == [97500, 2500, fee, 100000 + fee], "Not the selected cart")
        check(
            q["began"] <= q["ready"] < q["expires"] == q["began"] + 90000,
            "Wrong lifetime",
        )
    result = {}
    full = {}
    for x, (i, mode, limit) in zip(
        c["openclaw"]["out"],
        product(range(len(names)), agent.MODES, agent.LIMITS),
        strict=True,
    ):
        check(
            (x["i"], x["mode"], x["limit"], x["actual"], x["extractor"], x["gets"])
            == (i, mode, limit, mode or "markdown", "readability", 1),
            "Unexpected tool result",
        )
        stage, arm = names[i].split("/", 1)
        row = result.setdefault(arm, Counter())
        lines = expected(c["specs"][stage]["quote"])
        row["requests"] += 1
        row["complete"] += int(x["text"] == lines)
        row["amount"] += int(lines[0] in x["text"])
        row["empty"] += int(not x["text"])
        if limit is None:
            check(not x["truncated"], "Unexpected default clipping")
            full[i, mode] = x["text"]
        if x["truncated"]:
            check(
                len(x["reads"]) == 1 and x["saved"] == full[i, mode],
                "Different recovered lines",
            )
            row["reads"] += 1
            row["recovered"] += int(x["text"] != lines and x["saved"] == lines)
        else:
            check(
                not x["reads"] and not x["saved"] and x["text"] == full[i, mode],
                "Unexpected spill",
            )
    return {"capture": c, "results": result}


def verify(data):
    previous = data["previous"]
    check(previous == report(previous["capture"]), "Previous summary differs")
    check(
        data == report(data["capture"]) | {"previous": previous},
        "Current summary differs",
    )
    for sample, tag in ((previous, "aside"), (data, "div")):
        check(
            all(spec["tag"] == tag for spec in sample["capture"]["specs"].values()),
            "Wrong native tag",
        )
    check(
        previous["capture"]["php"] != data["capture"]["php"],
        "Expected two distinct versions",
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    data = json.loads(REPORT.read_bytes())
    verify(data)
    if cli.parse_args().measure:
        data = report(capture()) | {"previous": data["previous"]}
        verify(data)
        REPORT.write_text(compact(data) + "\n")
    print(compact(data["results"]))


if __name__ == "__main__":
    main()
