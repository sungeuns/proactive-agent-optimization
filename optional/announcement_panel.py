"""Matched public lab announcements. No real products, registrations or URLs."""

import re
from datetime import datetime, timedelta, timezone

from tools.sale_times import ID, iso, parse_time, render

STYLES = ("plain", "time", "markup", "utc", "stamp")
PREFIX = " 할인 시작 예정 · "
KST = timezone(timedelta(hours=9))
TEMPLATE = """<!doctype html><html lang="ko"><head><meta charset="utf-8">
<title>시험 매장 · 이번 주 행사</title></head><body><main><article>
<h1>매트리스 행사 안내</h1>
<p>한 번만 진행하는 할인입니다. 사이즈를 확인하세요. 배송지별 금액과 쿠폰은 장바구니에서 다시 확인합니다.</p>
{content}
<p>현재 재고는 옵션마다 다를 수 있습니다. 이 페이지는 가상 예시이며 구매할 수 없습니다.</p>
</article></main></body></html>"""
REVIEW = "<p>사용 후기 {0} · 침대 크기에 맞게 고를 수 있었습니다. 배송일은 지역과 물류센터 사정에 따라 달라집니다.</p>"
EMPTY = "<p>Q 할인 예정 · 일정 미정</p>"


def line(sku, stamp, style):
    hint = {"sku": sku, "validFrom": stamp}
    if style == "stamp":
        return f'<p>{sku}{PREFIX}<time datetime="{stamp}">{stamp}</time></p>'
    return render(hint, "plain" if style == "utc" else style, style != "utc")


def document(items, style, layout):
    body = "\n".join(line(sku, stamp, style) for sku, stamp in items)
    if layout == "missing":
        body += "\n" + EMPTY
    if layout == "boxed":
        body = "<aside>" + body + "</aside>"
    if layout in ("buried", "front"):
        reviews = "\n".join(REVIEW.format(i) for i in range(1, 73))
        if layout == "buried" and style != "stamp":
            body = reviews + "\n" + body
        else:
            body = body + "\n" + reviews
    return TEMPLATE.format(content=body)


def panel():
    layouts = (
        "simple",
        "paired",
        "boxed",
        "front",
        "buried",
        "paired",
        "simple",
        "paired",
    )
    out = []
    for n in range(24):
        # Late UTC on January 1 includes a local calendar rollover.
        t = datetime(2032, 1, 1, tzinfo=timezone.utc) + timedelta(
            days=n * 11,
            hours=(n * 7 + 17) % 24,
            minutes=(n * 17 + 4) % 60,
            seconds=(n * 29 + 11) % 60,
        )
        when = iso(t)
        other = iso(t + timedelta(hours=2, minutes=43))
        layout = (
            layouts[n % len(layouts)]
            if n < 16
            else ("other", "missing", "conflict", "prefix")[(n - 16) % 4]
        )
        items = [("Q", when)]
        if layout in ("paired", "boxed", "front", "buried"):
            items.insert(n % 2, ("S", other))
        if layout == "other":
            items = [("S", when)]
        if layout == "missing":
            items = [("S", other)]
        if layout == "prefix":
            items = [("Q-2", other), ("XL-Q", when)]
        if layout == "conflict":
            items.append(("Q", other))
        out.append(
            {
                "id": f"P{n + 1:02d}",
                "kind": layout,
                "items": items,
                "expected": when if n < 16 else None,
                "pages": {s: document(items, s, layout) for s in STYLES},
            }
        )
    return out


def read(text, broad=False, sku="Q"):
    """Accept one full, unambiguous timestamp from a known extracted template."""
    if not isinstance(text, str) or not ID.fullmatch(sku):
        return None
    times = set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith(sku + PREFIX):
            continue
        tail = line[len(sku + PREFIX) :]
        try:
            if re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC", tail):
                t = parse_time(tail[:-4].replace(" ", "T") + "Z")
            elif broad and re.fullmatch(
                r"\d{4}년 \d\d월 \d\d일 \d\d시 \d\d분 \d\d초 \(한국 시각\)", tail
            ):
                t = datetime.strptime(
                    tail, "%Y년 %m월 %d일 %H시 %M분 %S초 (한국 시각)"
                ).replace(tzinfo=KST)
            else:
                t = parse_time(tail)
        except ValueError:
            return None
        times.add(iso(t))
    return next(iter(times)) if len(times) == 1 else None
