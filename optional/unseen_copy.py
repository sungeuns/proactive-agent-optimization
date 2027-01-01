# ruff: noqa: ISC004
"""Original synthetic seller notices for a blind evaluation."""


def templates():
    """Yield stable case IDs and plain-text templates, one offer per sentence."""
    yield (
        "copy-01",
        "품번 {sku} 상품은 {validFrom}부터 {validThrough}까지 "
        "{price}원({priceCurrency})에 판매합니다(행사 번호 {identifier}).",
    )
    yield (
        "copy-02",
        "【기획전 {identifier}】{priceCurrency} {price}에 만나보세요"
        " (상품코드 {sku} · 적용 기간 {validFrom} ~ {validThrough}).",
    )
    yield (
        "copy-03",
        "{validThrough}에 종료되는 프로모션 {identifier}의 "
        "{price} {priceCurrency} 행사가는 {validFrom}부터 상품 {sku}에 적용됩니다.",
    )
    yield (
        "copy-04",
        "행사 기간({validFrom}∼{validThrough}) 중 상품 번호 {sku}의 판매가는 "
        "{price}원입니다 [통화 {priceCurrency} | 행사 ID {identifier}].",
    )
    yield (
        "copy-05",
        "행사가 {priceCurrency} {price} 적용 대상은 기획전 {identifier}의 "
        "품목 {sku}입니다(시작 {validFrom}, 종료 {validThrough}).",
    )
    yield (
        "copy-06",
        "제품 코드 {sku} ／ 프로모션 번호 {identifier} ／ "
        "{validFrom}부터 {validThrough}까지 판매가는 {price} {priceCurrency}입니다.",
    )
    yield (
        "copy-07",
        "{validFrom}에 시작하는 행사(번호 {identifier})에서는 "
        "상품 {sku}의 가격을 {validThrough}까지 {price}원({priceCurrency})으로 정했습니다.",
    )
    yield (
        "copy-08",
        "구매 전 행사 종료 시각({validThrough})을 확인해 주세요 "
        "ⓘ 품번 {sku} · 판매가 {priceCurrency} {price} · 시작 {validFrom} · 행사 번호 {identifier}.",
    )
    yield (
        "copy-09",
        "이벤트 번호 {identifier}에 해당하는 상품 {sku}의 행사 가격은 "
        "{price} {priceCurrency}입니다(적용 시각 {validFrom} → {validThrough}).",
    )
    yield (
        "copy-10",
        "표시 통화는 {priceCurrency}이며, 품번 {sku}의 행사 판매가는 "
        "{price}입니다(행사 {identifier}, {validFrom}부터 {validThrough}까지).",
    )
    yield (
        "copy-11",
        "{validFrom}부터 판매가 {price}원({priceCurrency})이 적용되는 "
        "품번 {sku}의 행사는 {validThrough}에 끝나요(행사 ID {identifier}).",
    )
    yield (
        "copy-12",
        "[품목번호 {sku}] {price} {priceCurrency}에 구매하실 수 있는 기간은 "
        "{validFrom}부터 {validThrough}까지입니다 — 기획전 번호 {identifier}.",
    )
    yield (
        "copy-13",
        "프로모션 {identifier} 종료 시각은 {validThrough}입니다 "
        "〔시작 {validFrom}｜대상 상품 {sku}｜행사 판매가 {priceCurrency} {price}〕.",
    )
    yield (
        "copy-14",
        "{validFrom} ~ {validThrough} 사이에 진행하는 행사 {identifier}에서 "
        "{price}원({priceCurrency})에 선보이는 상품의 품번은 {sku}입니다.",
    )
    yield (
        "copy-15",
        "상품 {sku}에 {validFrom}부터 적용하는 행사 가격은 {priceCurrency} {price}이며, "
        "해당 행사(번호 {identifier})는 {validThrough}에 종료합니다.",
    )
    yield (
        "copy-16",
        "행사 번호 {identifier}의 적용 기간은 {validFrom}부터 {validThrough}까지예요 "
        "(행사가 {price} {priceCurrency}, 대상 SKU {sku}).",
    )
    yield (
        "copy-17",
        "From {validFrom} through {validThrough}, shop item {sku} for "
        "{priceCurrency} {price} under promotion {identifier}.",
    )
    yield (
        "copy-18",
        "The {price} {priceCurrency} price for SKU {sku} ends at {validThrough} "
        "(campaign {identifier}, starts at {validFrom}).",
    )
    yield (
        "copy-19",
        "Offer {identifier} starts at {validFrom} and runs through {validThrough} "
        "— get product {sku} for {priceCurrency} {price}.",
    )
    yield (
        "copy-20",
        "Item number {sku} is priced at {priceCurrency} {price} during campaign "
        "{identifier} (valid {validFrom} – {validThrough}).",
    )
    yield (
        "copy-21",
        "商品番号{sku}の期間限定価格は{price}{priceCurrency}です"
        "（実施期間 {validFrom}～{validThrough}、キャンペーン番号 {identifier}）。",
    )
    yield (
        "copy-22",
        "【{validThrough}まで】キャンペーン{identifier}では"
        "{validFrom}から品番「{sku}」を{priceCurrency} {price}で販売します。",
    )
    yield (
        "copy-23",
        "{validFrom}より、商品コード{sku}の販売価格は{price} {priceCurrency}となります"
        "（キャンペーンID {identifier}／終了日時 {validThrough}）。",
    )
    yield (
        "copy-24",
        "活动编号{identifier}对应的商品（货号{sku}）自{validFrom}起至{validThrough}止，"
        "活动价为{priceCurrency} {price}。",
    )
    yield (
        "copy-25",
        "本次活动价为{price}{priceCurrency}，适用于{validFrom}至{validThrough}"
        "参加活动{identifier}的商品（商品编码{sku}）。",
    )
    yield (
        "copy-26",
        "【活動編號 {identifier}】自{validFrom}起，貨號{sku}的商品"
        "以{price} {priceCurrency}販售，活動至{validThrough}截止。",
    )
    yield (
        "copy-27",
        "El precio de {price} {priceCurrency} estará vigente del {validFrom} al "
        "{validThrough} para el artículo {sku} de la campaña {identifier}.",
    )
    yield (
        "copy-28",
        "La promoción {identifier} para el artículo {sku} termina el {validThrough} "
        "(precio de {priceCurrency} {price} desde el {validFrom}).",
    )
    yield (
        "copy-29",
        "Für Artikel {sku} gilt im Aktionszeitraum {validFrom} bis {validThrough} "
        "ein Preis von {price} {priceCurrency} (Aktionsnummer {identifier}).",
    )
    yield (
        "copy-30",
        "Du {validFrom} au {validThrough}, retrouvez l’article {sku} à "
        "{price} {priceCurrency} dans le cadre de l’opération {identifier}.",
    )
    yield (
        "copy-31",
        "Na campanha {identifier}, o preço de {priceCurrency} {price} para o "
        "produto {sku} vale de {validFrom} até {validThrough}.",
    )
    yield (
        "copy-32",
        "Mulai {validFrom}, dapatkan produk dengan kode {sku} seharga "
        "{priceCurrency} {price} hingga {validThrough} (ID kampanye {identifier}).",
    )
