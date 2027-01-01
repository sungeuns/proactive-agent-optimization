"""Render one public size group from a narrow seller CSV. Offline HTML to stdout."""

import html
import json
import re
import sys
from pathlib import Path

SAMPLE = Path(__file__).resolve().parents[1] / "examples/lantern/bridge-seller.csv"
HEADER = "sku,size,price_krw,availability"
MAX_BYTES = 65536
LABELS = {"InStock": "판매 중", "OutOfStock": "품절", "PreOrder": "예약 판매"}


def need(ok):
    if not ok:
        raise ValueError("Invalid public offer group")


def parse(data):
    need(type(data) is bytes and len(data) <= MAX_BYTES)
    lines = (
        data.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    )
    need(lines[0] == HEADER and 2 <= len(lines) <= 101)
    rows = []
    seen = set()
    for line in lines[1:]:
        sku, size, price, status = line.split(",")
        need(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}", sku)
            and sku.lower() not in seen
        )
        need(
            re.fullmatch(r"[A-Za-z0-9가-힣][A-Za-z0-9가-힣 ./_&()-]{0,31}", size)
            and size.strip() == size
        )
        need(re.fullmatch(r"[1-9][0-9]{0,7}", price) and status in LABELS)
        seen.add(sku.lower())
        rows.append((sku, size, int(price), status))
    return rows


def script_data(obj):
    raw = json.dumps(
        obj, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return raw.replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")


def render(data):
    products = []
    cards = []
    for sku, size, price, status in parse(data):
        products.append(
            {
                "@type": "Product",
                "name": sku,
                "sku": sku,
                "size": size,
                "offers": {
                    "@type": "Offer",
                    "price": price,
                    "priceCurrency": "KRW",
                    "availability": "https://schema.org/" + status,
                },
            }
        )
        blocked = "" if status == "InStock" else " blocked"
        cards.append(
            f'<section class="variant"><h2 class="sku">{html.escape(sku)}</h2>'
            f'<span class="size">{html.escape(size)}</span> · '
            f'<data class="amount" value="{price}">{price}</data>원 · '
            f'<span class="availability{blocked}">{LABELS[status]}</span></section>'
        )
    group = {
        "@context": "https://schema.org",
        "@type": "ProductGroup",
        "variesBy": "https://schema.org/size",
        "hasVariant": products,
    }
    return "\n".join(
        [
            "<!doctype html>",
            '<html lang="ko"><head><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width,initial-scale=1">',
            "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">",
            "<title>공개 상품 옵션 미리보기</title>",
            "<style>body{max-width:42rem;margin:auto;padding:1rem;color:#132c3d;background:#f5f8f7;font:1rem/1.6 system-ui,sans-serif;overflow-wrap:anywhere}h1{font-size:1.5rem}section{margin:1rem 0;padding:1rem;background:white;border-left:4px solid #247767}h2{margin:0;font-size:1.1rem}.availability{color:#006958;font-weight:700}.blocked{color:#9d3d22}</style>",
            '<script type="application/ld+json">' + script_data(group) + "</script>",
            "</head><body><main><h1>공개 상품 옵션 미리보기</h1>",
            "<p>상품 코드별 크기와 원화 단가, 판매 상태입니다. 결제 전에 최종 가격과 재고를 다시 확인하세요.</p>",
            *cards,
            "</main></body></html>",
            "",
        ]
    )


def main(args):
    try:
        need(len(args) <= 1)
        path = Path(args[0]) if args else SAMPLE
        need(path.is_file())
        with path.open("rb") as fp:
            result = render(fp.read(MAX_BYTES + 1))
    except (OSError, ValueError):
        print(
            "공개 CSV의 머리글과 SKU, 크기, 단가, 재고 값을 확인하세요.",
            file=sys.stderr,
        )
        return 2
    sys.stdout.buffer.write(result.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
