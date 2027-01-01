"""Offline Korean price cards. Read only this exact, local JSON-LD template."""

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta

from tools import offerwatch_renew_digest as digest

cal, check, encode = digest.cal, digest.check, digest.encode
SCRIPT = b'<script type="application/ld+json">'
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f3f5f1;color:#183532;font:16px/1.6 system-ui,sans-serif;word-break:keep-all;overflow-wrap:anywhere}
main{max-width:980px;margin:auto;padding:clamp(16px,4vw,48px)}
header{padding:clamp(18px,4vw,36px);background:#103d37;color:#fff;border-radius:20px}
h1{font-size:clamp(25px,5vw,40px);margin:8px 0;letter-spacing:-.04em}
p,h2,dl,dd{margin:0}header b{color:#beefd1}header p{color:#e0eee7}
section{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(min(100%,365px),1fr));margin:22px 0}
article{background:white;border:1px solid #d6e1dc;border-radius:18px;padding:22px}
h2{font-size:18px}strong{font-size:32px;letter-spacing:-.03em}
dl{margin:10px 0;display:grid;grid-template-columns:auto 1fr;gap:4px}
dt,footer{color:#49615c}dd{text-align:right;font-weight:600}
article p{background:#f1f3f1;border-radius:9px;padding:10px 12px}
article .lower{color:#145734;background:#dff6e7}small,time{font-size:14px}
time{font-variant-numeric:tabular-nums}small{display:block;margin-top:10px}
footer{font-size:14px}
"""


def interval(a, b):
    def stamp(ms):
        return (
            (EPOCH + timedelta(milliseconds=ms))
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )

    left, right = stamp(a), stamp(b)
    return f'<time datetime="{left}">{left}</time> ~ <time datetime="{right}">{right}</time>'


def product(row):
    sku, regular, unit, *proof = row
    offer = {
        "@type": "Offer",
        "price": unit,
        "priceCurrency": "KRW",
        "ow:regularKRW": regular,
    }
    if proof:
        a, b, prior = proof
        offer["ow:lastRegular"] = {"ow:fromMs": a, "ow:toMs": b, "ow:unitKRW": prior}
    return {"@type": "Product", "sku": sku, "offers": offer}


def card(row):
    sku, regular, unit, *proof = row
    lower = False
    if proof:
        left, right, price = proof
        history = f"{price:,}원"
        when = f"<small>정상가 관측 시간<br>{interval(left, right)}</small>"
        lower = unit < price
        if lower:
            note = f"마지막으로 관측한 정상가보다 {price - unit:,}원 낮습니다."
        elif unit == price:
            note = "표시 정상가보다 낮지만 마지막으로 관측한 정상가와 같습니다."
        else:
            note = f"표시 정상가보다 낮지만 마지막으로 관측한 정상가보다 {unit - price:,}원 높습니다."
    elif regular == unit:
        history, note, when = "현재 관측", "현재 단가와 표시 정상가가 같습니다.", ""
    else:
        history, note, when = (
            "기록 없음",
            "이전 정상가를 관측하지 못해 재할인 여부를 알 수 없습니다.",
            "",
        )
    return f"""<article><h2>SKU · {sku}</h2>
<strong>{unit:,}원</strong>
<dl><dt>현재 표시 정상가</dt><dd>{regular:,}원</dd>
<dt>마지막 정상가 관측</dt><dd>{history}</dd></dl>
<p class="{"lower" if lower else "other"}">{note}</p>{when}</article>"""


def render(packet, *, store):
    """Render only canonical typed records. Store and SKU come from ASCII allowlists."""
    digest.valid_store(store)
    a, b, rows = packet
    check(type(a) is int and type(b) is int and 1 < a <= b <= cal.MAX)
    check(type(rows) is list and 1 <= len(rows) <= 100)
    last = ""
    for row in rows:
        check(type(row) is list and len(row) in (3, 6))
        digest.check_record(*row[:3])
        check(last < row[0])
        last = row[0]
        if len(row) == 6:
            check(all(type(n) is int and 1 <= n <= cal.MAX for n in row[3:]))
            check(row[3] <= row[4] < a and row[2] < row[1])
    linked = encode(
        {
            "@context": {
                "@vocab": "https://schema.org/",
                "ow": "urn:offerwatch:renew:1:",
            },
            "@type": "ItemList",
            "ow:store": store,
            "ow:fromMs": a,
            "ow:toMs": b,
            "itemListElement": [product(r) for r in rows],
        }
    ).decode("ascii")
    cards = "\n".join(card(row) for row in rows)
    page = f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{store} · 단가 관측 기록</title><style>{STYLE}</style>
<script type="application/ld+json">{linked}</script>
</head><body><main><header>
<b>{store} · 상품 {len(rows)}개</b>
<h1>지금 가격과 마지막 정상가</h1>
<p>단가 관측 시간 · UTC<br>{interval(a, b)}</p></header>
<section aria-label="상품별 가격 근거">
{cards}
</section>
<footer>원화 기준으로 같은 상품의 판매 단가와 표시 정상가가 같았던 시점을 기록했습니다.
표시 정상가는 바뀔 수 있습니다. 관측 시간은 행사 시작일이나 종료일을 뜻하지 않습니다.
재고와 결제 가능 여부는 확인하지 않았습니다.</footer></main></body></html>
""".encode()
    check(len(page) <= cal.LIMIT)
    return page


def publish(raw, *, store, sku=None):
    a, b, rows = json.loads(cal.pack(raw))
    if sku is not None:
        rows = [r for r in rows if r[0] == sku]
    return render([a, b, rows], store=store)


def unique(pairs):
    result = dict(pairs)
    check(len(pairs) == len(result))
    return result


def extract(raw, *, store):
    """Round-trip equality checks internal consistency, never authorship or freshness."""
    check(type(raw) is bytes and len(raw) <= cal.LIMIT and raw.count(SCRIPT) == 1)
    data = raw.split(SCRIPT)[1].split(b"</script>", 1)[0]
    try:
        doc = json.loads(data.decode("ascii"), object_pairs_hook=unique)
        rows = []
        items = doc["itemListElement"]
        check(type(items) is list and 1 <= len(items) <= 100)
        for item in items:
            offer = item["offers"]
            row = [item["sku"], offer["ow:regularKRW"], offer["price"]]
            if "ow:lastRegular" in offer:
                prior = offer["ow:lastRegular"]
                row.extend([prior["ow:fromMs"], prior["ow:toMs"], prior["ow:unitKRW"]])
            rows.append(row)
        packet = [doc["ow:fromMs"], doc["ow:toMs"], rows]
        check(render(packet, store=store) == raw)
        return packet
    except (KeyError, TypeError, RecursionError, OverflowError) as exc:
        raise ValueError("Invalid evidence page") from exc


def unpack(raw, *, store):
    a, b, rows = extract(raw, store=store)
    active = [row for row in rows if len(row) == 6 and row[2] < row[5]]
    return encode([digest.VERSION, store, a, b, active]), [
        a,
        b,
        [row[:3] for row in rows],
    ]


def read_page(raw, *, store):
    """Convert the page to active-1, without evaluating private preferences."""
    return unpack(raw, store=store)[0]


def review(raw, *, store, sample, watches, now, until, consent, limit):
    body, expected = unpack(raw, store=store)
    # Check every current price, including SKUs omitted from the active digest.
    a, b, rows = json.loads(digest.restore(body, store=store, sample=sample))
    check([a, b, [row[:3] for row in rows]] == expected)
    return digest.review(
        body,
        store=store,
        sample=sample,
        watches=watches,
        now=now,
        until=until,
        consent=consent,
        limit=limit,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["page", "read-page", "review-page"])
    parser.add_argument("store")
    parser.add_argument("--sku")
    args = parser.parse_args()
    try:
        check(args.sku is None or args.action == "page")
        raw = sys.stdin.buffer.read(cal.LIMIT + 1)
        check(len(raw) <= cal.LIMIT)
        if args.action == "page":
            out = publish(raw, store=args.store, sku=args.sku)
        elif args.action == "read-page":
            out = read_page(raw, store=args.store) + b"\n"
        else:
            data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
            check(type(data) is list and len(data) == 7 and type(data[0]) is str)
            page, sample, watches, now, until, consent, limit = data
            out = (
                encode(
                    review(
                        page.encode("utf-8"),
                        store=args.store,
                        sample=sample,
                        watches=watches,
                        now=now,
                        until=until,
                        consent=consent,
                        limit=limit,
                    )
                )
                + b"\n"
            )
        sys.stdout.buffer.write(out)
    except (ValueError, TypeError, OverflowError, RecursionError, OSError):
        print('{"status":"hold"}')
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
