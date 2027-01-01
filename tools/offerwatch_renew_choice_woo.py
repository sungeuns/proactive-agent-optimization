"""Convert public, single-zone WooCommerce product snapshots into delivered KRW totals."""

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

COLUMNS = [
    "ID",
    "Type",
    "SKU",
    "Published",
    "Visibility in catalog",
    "Date sale price starts",
    "Date sale price ends",
    "Tax status",
    "In stock?",
    "Stock",
    "Backorders allowed?",
    "Sale price",
    "Regular price",
    "Shipping class",
    "Parent",
]
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
MAX_MS = 253_402_300_799_999
MAX_KRW = 999_999_999
MAX_BYTES = 1024 * 1024


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unit(value):
    require(
        re.fullmatch(r"[1-9][0-9]{0,8}(?:\.0{1,6})?", value),
        "상품가는 양의 정수 원이어야 합니다. 통화 기호와 천 단위 구분자를 빼세요.",
    )
    return int(value.partition(".")[0])


def product(row, shipping):
    require(
        row["Type"] == "simple" and not row["Parent"],
        "옵션·묶음·가상 상품을 제외하고 단순 상품만 선택하세요.",
    )
    require(
        row["Published"] == "1" and row["Visibility in catalog"] == "visible",
        "게시 상태가 공개이고 카탈로그에 보이는 상품만 선택하세요.",
    )
    require(
        not row["Date sale price starts"] and not row["Date sale price ends"],
        "예약 할인은 날짜별 실제 적용 가격을 확인해야 합니다.",
    )
    require(
        row["Tax status"] == "none" and not row["Shipping class"],
        "별도 세금이나 배송 등급이 없는 상품만 지원합니다.",
    )
    require(row["Backorders allowed?"] == "0", "예약 주문 상품은 제외하세요.")
    available = row["In stock?"] == "1"
    require(
        row["In stock?"] in ("0", "1")
        and re.fullmatch(r"0|[1-9][0-9]{0,9}", row["Stock"])
        and available == (int(row["Stock"]) > 0),
        "재고 수량과 판매 가능 상태가 일치하는 수량 관리 상품만 지원합니다.",
    )
    price = unit(row["Regular price"])
    if row["Sale price"]:
        sale = unit(row["Sale price"])
        require(sale < price, "할인가는 정상가보다 낮아야 합니다.")
        price = sale
    require(
        price + shipping <= MAX_KRW, "배송비 포함 가격이 999,999,999원을 초과했습니다."
    )
    return {"sku": row["SKU"], "price": price + shipping, "available": available}


def parse(raw, shipping):
    require(
        type(raw) is bytes and 0 < len(raw) <= MAX_BYTES and b"\x00" not in raw,
        "1 MiB 이내의 비어 있지 않은 UTF-8 CSV가 필요합니다.",
    )
    try:
        reader = csv.reader(
            io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True
        )
        fields = next(reader, [])
        require(
            len(fields) == len(COLUMNS) and set(fields) == set(COLUMNS),
            "영문 상품 내보내기에서 지정된 15개 열만 한 번씩 선택하세요.",
        )
        ids, names, items = {}, set(), []
        for index, values in enumerate(reader, 1):
            require(index <= 128, "한 번에 최대 128개 상품을 선택하세요.")
            require(len(values) == len(fields), f"상품 {index}번의 열 수가 다릅니다.")
            row = dict(zip(fields, values, strict=True))
            code, sku = row["ID"], row["SKU"]
            require(
                re.fullmatch(r"[1-9][0-9]{0,9}", code) and LABEL.fullmatch(sku),
                f"상품 {index}번의 ID 또는 SKU 형식을 확인하세요.",
            )
            require(
                code not in ids and sku.lower() not in names,
                "ID 또는 SKU가 중복됐습니다.",
            )
            ids[code] = sku
            names.add(sku.lower())
            try:
                items.append(product(row, shipping))
            except ValueError as exc:
                raise ValueError(f"상품 {index}번에서 중단했습니다. {exc}") from None
    except (UnicodeDecodeError, csv.Error):
        raise ValueError(
            "CSV의 UTF-8 인코딩, 따옴표와 필드 길이를 확인하세요."
        ) from None
    require(items, "상품 행이 하나 이상 필요합니다.")
    return ids, sorted(items, key=lambda p: p["sku"])


def convert(shop, zone, exports):
    """Use an ordered iterable of (observation_ms, shipping_krw, raw_csv_bytes)."""
    require(type(shop) is str and LABEL.fullmatch(shop), "매장 별칭 형식을 확인하세요.")
    require(
        type(zone) is str and re.fullmatch(r"[0-9]{5}", zone),
        "공개 구역은 숫자 다섯 자리입니다.",
    )
    prior, output = 0, []
    for index, (at, shipping, raw) in enumerate(exports, 1):
        require(index <= 64, "파일은 최대 64장까지 변환합니다.")
        require(
            type(at) is int and prior < at <= MAX_MS,
            f"파일 {index}번의 관측 시각이 잘못됐습니다. 과거부터 서로 다른 밀리초로 입력하세요.",
        )
        require(
            type(shipping) is int and 0 <= shipping < MAX_KRW,
            f"파일 {index}번의 배송비를 0 이상의 정수 원으로 확인하세요.",
        )
        try:
            ids, items = parse(raw, shipping)
        except ValueError as exc:
            raise ValueError(f"파일 {index}번에서 중단했습니다. {exc}") from None
        if not output:
            initial = ids
        require(
            ids == initial,
            f"파일 {index}번의 상품 목록이나 ID와 SKU의 연결이 첫 파일과 다릅니다.",
        )
        prior = at
        output.append({"shop": shop, "zone": zone, "at": at, "items": items})
    require(output, "파일이 한 장 이상 필요합니다.")
    return output


def load(spec):
    parts = spec.split(":", 2)
    require(
        len(parts) == 3
        and re.fullmatch(r"[1-9][0-9]{0,14}", parts[0])
        and re.fullmatch(r"0|[1-9][0-9]{0,8}", parts[1]),
        "관측시각:배송비:CSV경로 형식으로 입력하세요.",
    )
    path = Path(parts[2])
    require(path.is_file(), "상품 CSV 파일을 확인하세요.")
    with path.open("rb") as f:
        return int(parts[0]), int(parts[1]), f.read(MAX_BYTES + 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shop", required=True, help="Public store alias")
    parser.add_argument("--zone", required=True, help="One five-digit shipping zone")
    parser.add_argument(
        "--output", type=Path, help="New JSON file. Defaults to stdout."
    )
    parser.add_argument("inputs", metavar="MS:KRW:CSV", nargs="+")
    args = parser.parse_args()
    try:
        snapshots = convert(args.shop, args.zone, map(load, args.inputs))
        raw = json.dumps(snapshots, separators=(",", ":")).encode() + b"\n"
        if args.output:
            with args.output.open("xb") as out:
                out.write(raw)
        else:
            sys.stdout.buffer.write(raw)
    except ValueError as exc:
        parser.error(str(exc))
    except OSError:
        parser.error("입력 파일을 읽을 수 있는지, 출력 파일이 새 경로인지 확인하세요.")


if __name__ == "__main__":
    main()
