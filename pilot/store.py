"""Build one local, non-transactional test storefront snapshot for three arms."""

import json
from argparse import ArgumentParser
from datetime import datetime, timedelta, timezone
from pathlib import Path


def utc(text):
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Specify Z or an explicit offset.")
    return dt.astimezone(timezone.utc)


def render(arm, now, advertised, delay=0, duration=45, cancelled=False):
    if arm not in "ABC" or len(arm) != 1 or duration <= 0:
        raise ValueError("Choose A, B or C and a positive duration.")
    actual = advertised + timedelta(minutes=delay)
    active = not cancelled and actual <= now < actual + timedelta(minutes=duration)
    price = 700000 if active else 1000000
    schema = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "테스트 매트리스 퀸",
        "sku": "Q",
        "offers": {
            "@type": "Offer",
            "priceCurrency": "KRW",
            "price": str(price),
            "availability": "https://schema.org/InStock",
        },
    }
    markup = (
        ""
        if arm == "A"
        else '<script type="application/ld+json">'
        + json.dumps(schema, ensure_ascii=False)
        + "</script>"
    )
    schedule = ""
    if arm == "C":
        schedule = f"<p>할인 시작 예정 시각 {advertised.isoformat()} (변경 가능)</p>"
        if cancelled:
            schedule = "<p>예정된 할인 행사가 취소되었습니다.</p>"
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>연구용 매트리스 퀸</title>{markup}</head><body>
<main><p>알림 연구용 가상 상품입니다. 구매할 수 없습니다.</p>
<h1>테스트 매트리스 퀸</h1><p>옵션 Q / 재고 있음 / 무료 배송</p>
<p>현재 총액 <span class="current">₩{price:,}</span></p>
{schedule}</main></body></html>"""


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument(
        "--start",
        type=utc,
        required=True,
        help="Advertised ISO timestamp with UTC offset",
    )
    parser.add_argument(
        "--at", type=utc, help="Simulated time, defaults to current UTC"
    )
    parser.add_argument("--delay", type=int, default=0)
    parser.add_argument("--duration", type=int, default=45)
    parser.add_argument("--cancelled", action="store_true")
    args = parser.parse_args()
    now = args.at or datetime.now(timezone.utc)
    dest = Path(__file__).resolve().parent / "local"
    dest.mkdir(exist_ok=True)
    for arm in "ABC":
        html = render(arm, now, args.start, args.delay, args.duration, args.cancelled)
        (dest / (arm + ".html")).write_text(html, encoding="utf-8")
    print("Wrote local snapshots for", now.isoformat())
