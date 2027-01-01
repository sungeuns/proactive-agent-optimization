"""Measure whether the generated seller note reaches a text-only reader."""

import argparse
import html
import json
import re
import subprocess
from collections import Counter
from html.parser import HTMLParser
from itertools import product

from optional.slots import RESULTS, ROOT, digest, readability
from optional.slots import panel as cases
from tools.sale_note import read_hint

REPORT = RESULTS / "woo-note.json"

# Distinct product and guide copy, intentionally without any sale details.
COPY = {
    "ko": [
        "퀸 매트리스의 원단과 치수",
        "겉커버는 분리할 수 있습니다. 세탁하기 전 안쪽에 붙어 있는 세탁 표시를 확인하세요. 완전히 마른 다음 지퍼를 채우고 모서리를 정리하세요.",
        "제품을 놓을 곳의 가로와 세로를 먼저 재고 침대 프레임 안쪽 크기와 비교하세요. 서랍을 열 때 필요한 여유 공간도 남겨 두세요.",
        "같은 이름의 상품도 크기에 따라 구성이 다를 수 있습니다. 포장 상자의 크기와 구성품은 상세 설명 아래 표에 적혀 있습니다.",
    ],
    "en": [
        "Cover and dimensions of the queen mattress",
        "The cover can be removed. Read the care label on the inside before washing it. Let it dry fully before closing the zipper and smoothing the corners.",
        "Measure the width and length of the room and the inside of the bed frame before choosing a size. Leave enough room to open the storage drawers.",
        "The included parts depend on the size. The table below the description lists the box dimensions and the contents for each size.",
    ],
    "ja": [
        "クイーンマットレスの生地と寸法",
        "カバーは取り外すことができます。洗う前に内側の洗濯表示を確認してください。完全に乾いてからファスナーを閉め、角を整えてください。",
        "部屋の幅と長さを測り、ベッドフレームの内寸と比較してください。収納の引き出しを開けるためのスペースも確保してください。",
        "同じ名前の商品でも、サイズによって付属品が異なります。説明の下にある表には、各サイズの箱の寸法と内容が記載されています。",
    ],
}
PLACEMENTS = (
    "start",
    "end",
    "aside",
    "header",
    "footer",
    "before",
    "after",
    "table",
    "list",
    "details",
)


class Fields(HTMLParser):
    def __init__(self):
        super().__init__()
        self.times = []
        self.ld = []
        self.script = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "time" and "datetime" in attrs:
            self.times.append(attrs["datetime"])
        if tag == "script" and attrs.get("type") == "application/ld+json":
            self.script = True

    def handle_endtag(self, tag):
        if tag == "script":
            self.script = False

    def handle_data(self, data):
        if self.script:
            try:
                obj = json.loads(data)
            except ValueError:
                return
            if isinstance(obj, dict) and obj.get("sku") == "Q":
                self.ld.append(obj)


def machine(markup):
    data = Fields()
    data.feed(markup)
    times = ["2030-06-13T14:01:00+09:00", "2030-06-13T14:03:00+09:00"]
    fields = {
        "@type": "Offer",
        "priceCurrency": "KRW",
        "price": "700000",
        "validFrom": times[0],
        "validThrough": "2030-06-13T14:02:59+09:00",
    }
    return {
        "times": data.times == times,
        "offer": len(data.ld) == 1 and data.ld[0].get("offers") == fields,
    }


def survived(value):
    # Require all fields from one continuous rendered note. No price arithmetic.
    text = " ".join(html.unescape(value or "").split())
    return (
        "SKU Q · 2030-06-13 · Start 14:01 · End 14:03 · KST · 할인가 700000원 (KRW)"
        in text
    )


def layouts(note):
    for (lang, copy), n, two_columns, placement in product(
        COPY.items(), (0, 1, 3), (False, True), PLACEMENTS
    ):
        title = f"<h1>{copy[0]}</h1>"
        body = "".join(f"<p>{x}</p>" for x in copy[1 : n + 1])
        # Longer sibling text competes with the product for main-content selection.
        sibling = (
            (
                "<section><h2>"
                + copy[0]
                + "</h2>"
                + "".join(f"<p>{x}</p>" for x in reversed(copy[1:]))
                + "</section>"
            )
            if two_columns
            else ""
        )
        post = note if placement == "start" else ""
        suffix = {
            "end": note,
            "aside": f"<aside>{note}</aside>",
            "header": f"<header>{note}</header>",
            "footer": f"<footer>{note}</footer>",
            "table": f"<table><tbody><tr><td>{note}</td></tr></tbody></table>",
            "list": f"<ul><li>{note}</li></ul>",
            "details": f"<details open><summary>Q</summary>{note}</details>",
        }.get(placement, "")
        before = note if placement == "before" else ""
        after = note if placement == "after" else ""
        document = (
            f'<!doctype html><html lang="{lang}"><head><title>{copy[0]}</title></head>'
            f"<body>{before}<main><article>{title}{post}{body}{suffix}</article>"
            f"{sibling}</main>{after}</body></html>"
        )
        yield (lang, n, two_columns, placement), document


def positions(note):
    tests = list(layouts(note))
    run = readability([doc for _, doc in tests])
    rows = run.pop("pages")
    kept = {}
    for ((lang, count, extra, placement), _), extracted in zip(
        tests, rows, strict=True
    ):
        key = f"{lang}-{count}-{int(extra)}"
        kept.setdefault(key, {})[placement] = "".join(
            "?" if not extracted[mode] else "1" if survived(extracted[mode]) else "0"
            for mode in ("markdown", "text")
        )
    return {
        "runtime": run,
        "input_sha256": digest(tests),
        "rows": kept,
        "outcomes": {
            placement: dict(Counter(row[placement] for row in kept.values()))
            for placement in PLACEMENTS
        },
    }


def notices(example):
    base = example["paragraph"]
    script = example["full"].removeprefix(base)
    if not script.startswith("\n<script"):
        raise ValueError("Missing optional offer block")
    intro = "<h2>" + COPY["ko"][0] + "</h2><p>" + COPY["ko"][1] + "</p>"
    return {
        "description_only": intro,
        "paragraph": base,
        "plain_clock": re.sub("</?time[^>]*>", "", base),
        "paragraph_plus_offer": example["full"],
        "description_plus_offer": intro + script,
        "paragraph_first": base + intro,
        "paragraph_last": intro + base,
        "aside": intro + "<aside>" + base + "</aside>",
    }


def store_cases(request, example, actor, reviews=True):
    panel = notices(example)
    data = request(
        "note", op="render", actor=actor, snippets=list(panel.values()), reviews=reviews
    )
    saved = data.pop("rows")
    if data["actor"] != actor or data["route"] != "product_page":
        raise ValueError("Inconsistent rendering")
    documents = [
        "<!doctype html><html><head><title>Example Q</title></head><body>"
        + item["html"]
        + "</body></html>"
        for item in saved
    ]
    extracted = readability(documents)["pages"]
    result = {}
    for key, row, item in zip(panel, saved, extracted, strict=True):
        result[key] = {
            "saved": machine(row["saved"]),
            "guest": machine(row["html"]),
            "rendered_times": "14:01" in row["html"] and "14:03" in row["html"],
            "in_description": bool(read_hint(row["html"].encode(), "Q")),
            "reviews_in_markdown": "Your rating" in (item["markdown"] or ""),
            "note": {mode: survived(item[mode]) for mode in ("markdown", "text")},
            "empty": [mode for mode in ("markdown", "text") if not item[mode]],
        }
    return {**data, "items": result}


def description(index, spec, schedules):
    minute = spec["start"]
    paragraph = schedules[minute - 1]
    if spec["kind"] == "stale":
        old = schedules[(minute + 2) % 6]
        # Preserve the displayed KST interval. Only the two machine attributes are stale.
        attrs = iter(re.findall(r'datetime="[^"]+"', old))
        paragraph = re.sub(r'datetime="[^"]+"', lambda _: next(attrs), paragraph)
    title, *copy = COPY[spec["lang"]]
    body = "".join("<p>" + x + "</p>" for x in copy[: (3 if spec["twelve"] else 1)])
    heading = "<h2>" + title + "</h2>"
    return heading + (body + paragraph if spec["second"] else paragraph + body)


def followup(request, schedules, reviews):
    plan = cases()
    snippets = [description(i, spec, schedules) for i, spec in enumerate(plan)]
    saved = []
    for offset in range(0, len(plan), 8):
        chunk = request(
            "note",
            op="render",
            actor="manager",
            reviews=reviews,
            snippets=snippets[offset : offset + 8],
        )
        if chunk["reviews"] != reviews or not chunk["kses"]:
            raise ValueError("Different shop configuration")
        saved.extend(chunk["rows"])
    documents = [
        "<!doctype html><html><head><title>Example Q</title></head><body>"
        + row["html"]
        + "</body></html>"
        for row in saved
    ]
    output = readability(documents)["pages"]
    observed = []
    for item, original, row, doc, extract in zip(
        plan, snippets, saved, documents, output, strict=True
    ):
        md = extract["markdown"] or ""
        text = extract["text"] or ""
        if original != row["saved"]:
            raise ValueError("Announcement content changed during save")
        scoped = read_hint(doc.encode(), "Q")
        # A compact copy of the fragment allows offline checks of the actual reader input.
        match = re.search(r'<div[^>]*id="tab-description"[^>]*>.*?</div>', doc, re.DOTALL)
        fragment = match[0].strip() if match else ""
        if not fragment or read_hint(fragment.encode(), "Q") != scoped:
            raise ValueError("Ambiguous product description")
        lines = "\n".join(line for line in md.splitlines() if "SKU Q" in line)
        flat = read_hint(md.encode(), "Q", markdown=True)
        if flat != read_hint(lines.encode(), "Q", markdown=True):
            raise ValueError("Ambiguous extracted note")
        observed.append(
            {
                "id": item["id"],
                "html": scoped,
                "markdown": flat,
                "text": read_hint(text.encode(), "Q", markdown=True),
                "reviews_in_markdown": "Your rating" in md,
                "empty": not md,
                "fragment": fragment,
                "note_lines": lines,
            }
        )
    return observed


def run():
    from .runtime import store

    example = json.loads(
        subprocess.check_output(["node", ROOT / "optional/note_sample.cjs"], timeout=45)
    )
    study = positions(example["paragraph"])
    with store() as request:
        versions = request("versions")
        if not request("note", op="seed")["seeded"]:
            raise ValueError("Missing test product")
        actors = {
            role: store_cases(request, example, role) for role in ("admin", "manager")
        }
        comparison = store_cases(request, example, "manager", False)
        transfer = {
            name: followup(request, example["schedules"], active)
            for name, active in [("reviews", True), ("without_reviews", False)]
        }
    return {
        "example": example,
        "placements": study,
        "woocommerce": versions,
        "actors": actors,
        "comparison": comparison,
        "paired": transfer,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = json.dumps(run(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.save:
        REPORT.write_text(output, encoding="utf-8")
    elif args.check:
        if REPORT.read_text(encoding="utf-8") != output:
            raise SystemExit("WooCommerce sale note changed")
    else:
        print(output, end="")
