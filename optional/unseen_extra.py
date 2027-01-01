# ruff: noqa: ISC004
"""두 번째 독립 평가용 합성 문구.

판독 결과를 보지 않고, 문의 답변이나 가격표 주석처럼 같은 판매 조건을
달리 설명하는 문장을 작성했다. 언어가 달라도 금액과 시각은 그대로 쓴다.
"""


def templates():
    """한 문장에 한 가지 판매 조건을 담아 고정된 순서로 반환한다."""
    yield (
        "extra-01",
        "여기서 ‘{price}원’은 {validFrom}에 시작해 {validThrough}에 끝나는 "
        "기획전(행사번호 {identifier})에서 책정한 상품 {sku}의 판매가입니다"
        " (금액 단위 {priceCurrency}).",
    )
    yield (
        "extra-02",
        "언제부터 이 가격인지 궁금하시다면, {validFrom}을 기준으로 보시면 됩니다"
        "〔행사가 {priceCurrency} {price} • 품번 {sku} • 행사 번호 {identifier} • 마감 {validThrough}〕.",
    )
    yield (
        "extra-03",
        "「{identifier}」 행사는 {validThrough}까지 진행하며 "
        "{validFrom}부터 {price}원에 판매하는 제품의 코드는 {sku}입니다(통화 단위 {priceCurrency}).",
    )
    yield (
        "extra-04",
        "가격표 읽는 법 ㆍ {priceCurrency} 기준으로 표시한 {price}는 상품번호 {sku}에 "
        "적용되는 행사 판매가입니다〈행사번호 {identifier} ㆍ {validFrom}–{validThrough}〉.",
    )
    yield (
        "extra-05",
        "행사 마감은 {validThrough}, 품번 {sku}의 판매가로 {price}원({priceCurrency})을 "
        "적용하기 시작하는 시각은 {validFrom}입니다(행사 번호 {identifier}).",
    )
    yield (
        "extra-06",
        "이 상품〔{sku}〕을 행사 가격으로 구매하실 수 있는 기간은 {validFrom}부터 "
        "{validThrough}까지예요 ❘ 행사 {identifier} ❘ 판매가 {priceCurrency} {price}.",
    )
    yield (
        "extra-07",
        "안내드린 금액({price} {priceCurrency})으로 판매하는 행사의 번호는 "
        "{identifier}입니다 — 시작 {validFrom} · 해당 품목 {sku} · 마감 {validThrough}.",
    )
    yield (
        "extra-08",
        "기획전 번호가 {identifier}인 경우, {validFrom}부터 상품 코드 {sku}에 적용되는 "
        "판매가 {price}원은 {validThrough}까지 유효합니다(표시 단위 {priceCurrency}).",
    )
    yield (
        "extra-09",
        "판매가 안내({priceCurrency}) ┃ 행사가 끝나는 {validThrough}까지 "
        "상품 {sku}의 가격은 {price}입니다〔행사 개시 {validFrom} · 참조할 행사 번호 {identifier}〕.",
    )
    yield (
        "extra-10",
        "상품을 구분하는 품번은 {sku}, 해당 기획전 번호는 {identifier}입니다"
        "(행사가 {price} {priceCurrency} 적용 구간 {validFrom}…{validThrough}).",
    )
    yield (
        "extra-11",
        "‘{validFrom} 개시’로 안내한 행사의 판매가는 {price}원이며, "
        "종료 시각은 {validThrough}입니다〔통화 {priceCurrency}／행사 식별번호 {identifier}／제품코드 {sku}〕.",
    )
    yield (
        "extra-12",
        "행사 번호 {identifier}로 문의하신 가격은 {priceCurrency} 기준 {price}입니다"
        " (대상 품번 {sku}, 적용 종료 {validThrough}, 적용 시작 {validFrom}).",
    )
    yield (
        "extra-13",
        "마감 안내 ▶ {validThrough}에 판매가 {price}원({priceCurrency})의 적용이 끝나요"
        " 〔대상 제품 {sku} • 해당 행사 {identifier} • 시작 시각 {validFrom}〕.",
    )
    yield (
        "extra-14",
        "상품번호 {sku}에 표시된 금액의 단위는 {priceCurrency}이며, "
        "{validFrom}에 개시하는 기획전 {identifier}의 판매가 {price}는 {validThrough}까지 유효합니다.",
    )
    yield (
        "extra-15",
        "Il prezzo del prodotto «{sku}» è di {price} {priceCurrency} fino al "
        "{validThrough}, nell’ambito della campagna {identifier} in partenza il {validFrom}.",
    )
    yield (
        "extra-16",
        "Vanaf {validFrom} geldt voor actie {identifier} een prijs van "
        "{price} {priceCurrency} voor artikel {sku}, geldig tot en met {validThrough}.",
    )
    yield (
        "extra-17",
        "Kampanjahinta {price} {priceCurrency} koskee tuotetta {sku} ajalla "
        "{validFrom}–{validThrough} (kampanjatunnus {identifier}).",
    )
    yield (
        "extra-18",
        "Do {validThrough} za produkt o kodzie {sku} zapłacisz {price} {priceCurrency} "
        "w ramach promocji {identifier} trwającej od {validFrom}.",
    )
    yield (
        "extra-19",
        "V rámci akce {identifier} platí od {validFrom} do {validThrough} "
        "cena {price} {priceCurrency} za zboží s kódem {sku}.",
    )
    yield (
        "extra-20",
        "Harga bagi produk berkod {sku} sepanjang kempen {identifier} ialah "
        "{priceCurrency} {price}, mulai {validFrom} hingga {validThrough}.",
    )
    yield (
        "extra-21",
        "Từ {validFrom} đến {validThrough}, giá bán của sản phẩm mã {sku} "
        "trong chương trình {identifier} là {price} {priceCurrency}.",
    )
    yield (
        "extra-22",
        "{identifier} numaralı kampanyada {sku} kodlu ürünün {price} {priceCurrency} "
        "olan fiyatı {validFrom} ile {validThrough} arasında geçerlidir.",
    )
    yield (
        "extra-23",
        "Prețul de {price} {priceCurrency} din campania {identifier} este valabil "
        "pentru produsul cu codul {sku} în perioada {validFrom} – {validThrough}.",
    )
    yield (
        "extra-24",
        "Fins al {validThrough}, el preu de l’article {sku} en la campanya "
        "{identifier}, iniciada el {validFrom}, és de {price} {priceCurrency}.",
    )
    yield (
        "extra-25",
        "For varenummer {sku} gjelder kampanjeprisen på {priceCurrency} {price} "
        "fra og med {validFrom} til og med {validThrough} (kampanje-ID {identifier}).",
    )
    yield (
        "extra-26",
        "ตั้งแต่ {validFrom} สินค้ารหัส {sku} ในแคมเปญหมายเลข {identifier} "
        "มีราคา {price} {priceCurrency} จนถึง {validThrough}.",
    )
    yield (
        "extra-27",
        "Kampanj {identifier} avslutas {validThrough} och priset "
        "{price} {priceCurrency} gäller från {validFrom} för artikelnummer {sku}.",
    )
    yield (
        "extra-28",
        "A termék ára {price} {priceCurrency} a következő időszakban "
        "({validFrom} – {validThrough}), cikkszáma {sku}, a kampány azonosítója {identifier}.",
    )
