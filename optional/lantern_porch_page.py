"""Rebuild an offline exercise with the measured times and no cart identifiers."""

import argparse
import base64
import hashlib
import json
from pathlib import Path

from . import lantern_porch as study
from . import lantern_porch_cost as cost

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "artifacts/OfferWatch-Porch.ko.html"


def timings(rows):
    return [
        {
            "width": r["width"],
            "first": r["first"],
            "zero": r["zero"],
            "checked": r["checked"],
            "details": r["details"],
            "within": r["verdict"] == "within",
        }
        for case in rows.values()
        for reports in case.values()
        for r in reports
        if not r["reduced"]
    ]


def once(text, marker, replacement):
    if text.count(marker) != 1:
        raise ValueError("Expected exactly one " + marker)
    return text.replace(marker, replacement)


def build():
    def source(suffix):
        return (ROOT / "docs" / ("lantern-porch" + suffix)).read_text(encoding="utf-8")

    data = timings(study.check(study.load()))
    result = cost.summary(cost.check(cost.load()))
    sizes = {k: result[k] for k in ("cart", "page", "sorted")}
    html = source(".ko.html")
    code = source(".js")
    for name, section, marker, payload in (
        ("time", "study", "__PORCH_TIMES__", data),
        ("cost", "cost", "__PORCH_COST__", sizes),
    ):
        fragment = source(f"-{name}.fragment.html")
        head, sep, body = fragment.partition("</style>")
        if not sep or not body.lstrip().startswith(f'<section id="{section}"'):
            raise ValueError("Missing study controls")
        html = once(html, "</head>", head + sep + "\n</head>")
        html = once(
            html, '<section class="context">', body + '<section class="context">'
        )
        code += "\n" + once(
            source(f"-{name}.js"), marker, json.dumps(payload, separators=(",", ":"))
        )
    html = once(
        html,
        "</header>",
        '<a href="#study">시간별 실측 ↓</a><a href="#cost">전송량 계산 ↓</a></header>',
    )
    html = once(
        html,
        'href="lantern-desk.ko.html">장바구니를 다시 계산하는 실습',
        'href="#cases">다른 상황 살펴보기 ↑',
    )
    html = once(html, '<script defer src="lantern-porch.js"></script>', "")
    if "</script" in code.lower():
        raise ValueError("Unexpected end of script")
    digest = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode("ascii")
    html = once(html, "script-src 'self'", f"script-src 'sha256-{digest}'")
    return once(html, "</body>", "<script>" + code + "</script>\n</body>").encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--write", action="store_true")
    flags.add_argument("--check", action="store_true")
    args = parser.parse_args()
    out = build()
    if args.write:
        TARGET.parent.mkdir(parents=True, exist_ok=True)
        TARGET.write_bytes(out)
    if args.check and TARGET.read_bytes() != out:
        raise SystemExit("Offline replay differs from the measured study")
    print(TARGET.name, len(out), "bytes")
