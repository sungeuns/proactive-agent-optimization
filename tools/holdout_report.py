"""A static comparison of independently authored pages and the recorded display evidence."""

import argparse
import json
import re

from optional.holdout_pages import LANES, MODES, ROUTES, SKU, pages
from optional.woo import holdout_trial as trial
from pilot.display_cli import compare

from .offer_line import note, parts
from .receipt_pairs import screen_pair
from .slot_report import ROOT, render

TEMPLATE = ROOT / "tools/holdout-report.tpl"
OUTPUT = ROOT / "docs/holdout.ko.html"
CARD = ROOT / "docs/offer-line.ko.html"


def source(repeat):
    return json.loads((trial.REPEATED if repeat else trial.REPORT).read_bytes())


def study(data, route, mode):
    if route not in ROUTES or mode not in MODES[1:]:
        raise ValueError("Change one factor only")
    rows = [dict(r, cart=[{"time": r["opened"]}], case=r["kind"]) for r in data["rows"]]
    return screen_pair(
        {"rows": rows}, route + "_html", route + "_" + mode, {"live"}, trial.DURATION
    )


def panel(repeat):
    data = source(repeat)
    summary = trial.verify(data, repeat=repeat)
    paired = {}
    for route in ROUTES:
        for mode in MODES[1:]:
            key = route + "_" + mode
            pair = study(data, route, mode)
            report = compare(json.dumps(pair).encode())
            for lane, arm in ((route + "_html", "A"), (key, "B")):
                if (
                    report["arms"][arm]["single_timely"]["hit"]
                    != summary[lane]["success"]
                ):
                    raise ValueError("Disagreement on display boundaries")
            paired[key] = {
                "pairs": report["eligible_single_timely"],
                "bounds": report["B_minus_A_bounds_pp"],
            }
    records = []
    for row in data["rows"]:
        docs = pages(row["layout"], SKU, 100000, row["epoch"] + row["end"] // 1000)
        excerpts = {
            k: x["results"]["text"]["text"]
            for k, x in zip(MODES, row["reader"]["samples"], strict=True)
        }
        lanes = {}
        for k in LANES:
            item = row["screens"][k]
            score = item["score"]
            lanes[k] = {
                "read": row["readings"][k],
                "decision": row["decisions"][k]["status"],
                "grade": score["outcome"] if score["coverage"] else "unknown",
                "brackets": score["brackets"],
                "samples": item["samples"],
            }
        records.append(
            {
                "id": row["layout"],
                "kind": row["kind"],
                "start": row["opened"],
                "end": row["end"],
                "epoch": row["epoch"],
                "total": row["cart"]["total"],
                "docs": docs,
                "texts": excerpts,
                "lanes": lanes,
            }
        )
    return {"summary": summary, "pairs": paired, "records": records}


def note_template():
    example = SKU, 100000, "2031-06-05T03:04:05+09:00"
    return note(*example).replace(parts(*example)["line"], "__LINE__")


def card():
    """Reuse the exact tested form and comparison logic in a single portable file."""
    page = TEMPLATE.read_text(encoding="utf8")
    start = page.split("<header>", 1)[0].replace(
        "할인이 어떻게 읽혔을까", "상품 공지 만들기"
    )
    form = (
        page.split('<section id="prepare">', 1)[1]
        .split("</section>", 1)[0]
        .replace("3. 내 상품의 공개 문구를 시험해 보세요", "공개 상품 조건")
    )
    (script,) = re.findall(r"<script>(.*?)</script>", page, re.DOTALL)
    script, count = re.subn(
        r"// begin comparison\n.*?// end comparison\n", "", script, flags=re.DOTALL
    )
    if count != 5:
        raise ValueError("Missing isolated comparison blocks")
    intro = "<header><div><strong>OFFERWATCH　 /　 판매자용</strong><h1>상품 공지 만들기</h1><p>공개용 가격과 기한을 넣고, 시험용 에이전트가 같은 값으로 읽었는지 확인하세요. 이 파일은 인터넷 없이 실행됩니다.</p></div></header>"
    source = f"{start}{intro}<main><section>{form}</section></main>\n<script>{script}</script>\n</body>\n</html>\n"
    return render(TEMPLATE, "__HOLDOUT__", {"note": note_template()}, source=source)


def generate():
    template = note_template()
    return render(
        TEMPLATE,
        "__HOLDOUT__",
        {"first": panel(False), "repeat": panel(True), "note": template},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    if parser.parse_args().check:
        if OUTPUT.read_bytes() != generate() or CARD.read_bytes() != card():
            raise SystemExit("Stale holdout viewer")
    else:
        OUTPUT.write_bytes(generate())
        CARD.write_bytes(card())
