"""Build a local dual-use archive. Open the extracted form or run the zip with Python."""

import argparse
import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZIP = ROOT / "artifacts/OfferWatch-Card.zip"
LINK = '<a href="window.ko.html">연장된 할인과 새 행사를 구분하는 실습 →</a>'
ENTRY = """import sys
import json
from importlib.resources import files
from tools import sale_card

if sys.argv[1:2] == ["watch"]:
    from tools import woo_watch
    del sys.argv[1]
    woo_watch.main()
elif sys.argv[1:2] == ["pulse"]:
    from tools import pulse
    del sys.argv[1]
    pulse.main()
elif sys.argv[1:2] == ["publish"]:
    from tools import publish_board
    del sys.argv[1]
    publish_board.main()
elif sys.argv[1:2] == ["board"]:
    from tools import board
    del sys.argv[1]
    board.main()
elif sys.argv[1:2] == ["delivery"]:
    from tools import delivery_check
    del sys.argv[1]
    delivery_check.main()
elif sys.argv[1:] == ["demo"]:
    example=files("tools")
    print(json.dumps(sale_card.compare(
        example.joinpath("offer.html").read_text(encoding="utf-8"),
        example.joinpath("sentence.txt").read_text(encoding="utf-8"))))
else:
    sale_card.main()
"""
README = """OfferWatch · 할인 공지 확인

판매자
압축을 푼 뒤 OfferWatch.html을 여세요. 인터넷 연결이나 프로그램 설치가 필요 없습니다.
공개할 상품과 행사 번호, 상품가와 한국 시각을 정하고 HTML을 저장하세요.
판매자 편집기에 넣은 뒤 저장된 공지 한 건 또는 추출문을 다시 대조하세요.
고객 정보, 키, 개인 가격 한도는 넣지 마세요.

실험 매장의 배송 포함 예상액 대조
python3 -I -B OfferWatch-Card.zip delivery product.json guest-cart.json REQUEST_MARKER
공개 상품 1개를 담은 배열과 방금 확인한 한국 비회원의 시험용 장바구니를 사용합니다.
마지막 인자에 공개 상품 요청의 offerwatch_check 원래 값 32자리를 넣으세요.
상품 응답 후 20초 이내에 검사합니다. 결과는 일치 시 sample_matches, 추가비가 있으면 extras,
자료가 없거나 조건이 다르면 그 이유만 돌려줍니다. 실제 고객의 자료를 넣지 마세요.
표본이 일치해도 다른 주소나 이후 변경된 조건까지 보장하지 않습니다.

실험 매장의 배송 포함 공개 가격표
컴퓨터 안의 HTTPS 시험 매장에 연결할 때는 다음 명령을 사용합니다.
python3 -I -B OfferWatch-Card.zip publish shop.example 42,43 ./public-demo
신뢰할 수 있는 로컬 시험용 매장 이름과 허용한 상품 번호, 빈 전용 폴더로 바꾸세요.
127.0.0.1에만 접속합니다. 로컬 인증서가 필요하면 --ca test-ca.pem을 지정합니다.
이 명령은 offerwatch-board.json, offerwatch-board.html, offerwatch-board.txt를 교체합니다.
기본은 한 번입니다. 시험 중에만 --rounds 6을 더하면 10초 간격으로 6회 갱신합니다.

변경이 드문 매장을 위한 선택 실험
OfferWatch Delivery와 Pulse를 활성화한 로컬 매장에서만 시도하세요.
python3 -I -B OfferWatch-Card.zip pulse shop.example ./private ./public-demo --rounds 180
매장과 같은 사용자로 실행합니다. 웹 경로 밖의 0700 폴더에 있는 pulse.json은 비공개입니다.
빈 전용 출력 폴더의 세 가격표 파일과 offerwatch-pulse.json만 같은 매장에서 공개하세요.
publish와 동시에 실행하지 마세요. 2초마다 변경 여부를 살피고 최대 5분마다 다시 읽습니다.
변경이 누락되면 그 사이의 짧은 할인을 놓칠 수 있습니다. 종료한 뒤 실험용 파일을 내리세요.
같은 명령 끝에 --changes를 붙이면 원본 재확인 간격을 90초로 줄입니다.
신호 파일에는 달라진 상품의 최신 공개 행을 최대 16개 담습니다.
1분 안에 두 판본이 바뀌면 두 변경을 합쳐 16개 이내일 때만 함께 제공합니다.
HTML과 텍스트 전체 목록은 최근에 달라진 행을 먼저 보여 줍니다.
상품 구성이 달라지거나 변경이 많을 때에는 기기가 전체 가격표를 받습니다.
구형 확장이 새 신호를 읽으면 개별 직접 확인으로 돌아갑니다.

저장한 공개 응답을 인터넷 연결 없이 검사할 때는 아래처럼 실행합니다.
python3 -I -B OfferWatch-Card.zip board products.json REQUEST_MARKER > next.json
뒤에 --format html 또는 --format text를 더하면 사람이 읽는 표를 받습니다.
장바구니 검사를 마친 단일 HTTPS 로컬 시험 매장의 공개 상품 배열만 사용하세요.
같은 요청 표식으로 한 번에 받은 최대 100건에서 상품 번호·SKU·상품가·배송료·기한을 추립니다.
명령이 성공하면 next.json을 같은 매장의 /offerwatch-board.json으로 교체합니다.
개인별 응답을 넣지 마세요. 15초 넘은 자료는 기기에서 무시하고 매장에 다시 묻습니다.
수정 직전의 가격표로 짧은 할인을 놓칠 수 있어 기본 설정은 개별 매장 직접 조회입니다.

에이전트 운영자
Activation.html에서 일정을 비교하고 상품 ID로 공개 조회 경로를 만들 수 있습니다.
Python 3.12 이상에서 압축을 풀지 않고도 실행할 수 있습니다.
python3 -I -B OfferWatch-Card.zip demo
python3 -I -B OfferWatch-Card.zip create LAMP-1 event-4 95000 2027-01-18T09:00:00+09:00 2027-01-19T09:00:00+09:00
python3 -I -B OfferWatch-Card.zip check original.html
python3 -I -B OfferWatch-Card.zip text extracted.txt
python3 -I -B OfferWatch-Card.zip compare original.html extracted.txt
python3 -I -B OfferWatch-Card.zip reread original.html reviewed.html current.txt
python3 -I -B OfferWatch-Card.zip reread original.html first.txt current.txt --cue-text
python3 -I -B OfferWatch-Card.zip store product.json 14 P-BOTH --end 2030-08-31T13:55:39Z
python3 -I -B OfferWatch-Card.zip wake original.html --now 2027-01-18T00:00:00Z --expires 2027-01-18T03:00:00Z --checks 3
python3 -I -B OfferWatch-Card.zip watch plan watches.json
python3 -I -B OfferWatch-Card.zip watch review watches.json products.json

wake는 승인된 공지의 조회 시각을 계산합니다. 예약이나 전송은 하지 않습니다. 남은 시각이 없으면 코드 3입니다.
watches.json은 한 매장에서 조회를 승인한 단순 상품의 로컬 목록입니다. 배열 예시는 다음과 같습니다.
[{"id":14,"sku":"P-BOTH","limit_krw":98000,"max_discount_krw":0}]
watch plan은 상품 ID 최대 100개씩 공개 경로를 만듭니다. 한도와 가능한 추가 할인 상한은 기기에 남깁니다.
products.json은 각 경로의 공개 상품 목록 응답입니다. 여러 페이지라면 요청 순서대로 파일을 지정합니다.
watch review의 confirm_cart는 장바구니 재확인 후보입니다. unknown은 추가 확인이 필요합니다.

demo는 내장된 공개 예시 두 개를 대조합니다. create는 HTML을 표준 출력에만 씁니다.
original.html과 extracted.txt는 직접 지정한 공지 한 건과 추출문 경로입니다.
compare는 여섯 값이 같으면 0, 읽기 실패 시 1, 값이 달라지면 2로 종료합니다.
create에 --style cue를 붙이면 행사 번호 앞에 #를 표시합니다.
reread는 처음 신뢰한 원문과 직접 검토한 첫 문단으로 같은 상품의 새 문장을 읽습니다.
매장 문장을 직접 쓰면 HTML과 대조용 기본 양식을 따로 저장하세요. 대조용 기본 양식이
original.html입니다. 첫 공지의 문장만 남았고 행사 번호 앞에 #를 붙인 경우 --cue-text를 씁니다.
가려지거나 잘린 자료를 쓰지 마세요. 행사 번호가 달라지면 새 행사로 판단하세요.
store는 기본 양식으로 작성한 공개 WooCommerce 단일 상품 JSON의 상품 번호, SKU, 현재 판매가와
상품 설명 한 문단을 대조합니다. 마지막 인자는 매장에서 별도로 확인한 실제 종료 시각입니다.
차이는 2, 차이가 없지만 종료 미입력은 3, 입력과 일치는 0, 판독 실패는 1로 종료합니다.
예시의 상품 번호와 값은 내 상품에 맞게 바꾸세요. 현재 재고와 배송 포함 총액은 따로 확인하세요.
지원하지 않는 문장, 모순, 8,192바이트가 넘는 자료는 보류합니다. 구조가 사라진
문장만으로 발행 형식이나 최신성을 확인할 수 없습니다. 구매, 알림 발송이나 예약을 하지 않습니다.
"""


def read(path):
    p = ROOT / path
    if p.resolve() != p or not p.is_file():
        raise ValueError("Expected a plain source file")
    return p.read_text(encoding="utf-8")


def package():
    page = read("docs/return.ko.html")
    if page.count(LINK) != 1:
        raise ValueError("Update the stand-alone footer")
    entries = {
        "Activation.html": read("docs/activation.ko.html").replace(
            'href="return.ko.html"', 'href="OfferWatch.html"'
        ),
        "OfferWatch.html": page.replace(
            "activation.ko.html", "Activation.html"
        ).replace(LINK, "OfferWatch · 공개 할인 공지 확인 · 로컬 실행"),
        "README.ko.txt": README,
        "__main__.py": ENTRY,
        "tools/__init__.py": "",
        "tools/offer.html": read("examples/return/offer.html"),
        "tools/sentence.txt": read("examples/return/sentence.txt"),
        "tools/sale_card.py": read("tools/sale_card.py"),
        "tools/sale_pair.py": read("tools/sale_pair.py"),
        "tools/sale_wake.py": read("tools/sale_wake.py"),
        "tools/delivery_check.py": read("tools/delivery_check.py"),
        "tools/board.py": read("tools/board.py"),
        "tools/publish_board.py": read("tools/publish_board.py"),
        "tools/pulse.py": read("tools/pulse.py"),
        "tools/woo_watch.py": read("tools/woo_watch.py"),
        "tools/sale_times.py": read("tools/sale_times.py"),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as dest:
        for name, content in entries.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            dest.writestr(info, content.encode("utf-8"))
    return buf.getvalue()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    check = cli.parse_args().check
    if ZIP.resolve() != ZIP:
        raise SystemExit("Expected a local archive")
    data = package()
    if check:
        if not ZIP.is_file() or ZIP.read_bytes() != data:
            raise SystemExit("Missing or stale archive")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(data)
    print(ZIP, len(data))
