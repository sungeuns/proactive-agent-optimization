# 이미 만든 쿠폰에서 바뀐 조건만 확인하기

[쿠폰 변경 재생](../docs/promotions.ko.html)을 엽니다. 기본 예시인 perk03의 할인액은 11,500원입니다. 11만 원에서 할인하고 15,000원을 더하면 113,500원입니다. 무료 배송을 추가하면 98,500원이 됩니다. 코드와 할인액은 그대로입니다.

‘첫 적격에서 중단’으로 바꿔 몇 번째에 찾는지 보세요. 아래에서 한도를 105,000원으로 올리면 기존 방식도 첫 조회로 통과합니다. 화면에서 내려받는 두 파일은 가상 공개 공지입니다. 개인 한도와 승인 목록은 넣지 않습니다. 실제 매장에 설치하거나 Google에 제출할 파일은 아닙니다.

## 설치 없이 실행하기

Python 3.12 또는 3.14에서 다음 명령 하나로 작은 실습 ZIP을 바로 실행할 수 있습니다. 별도 라이브러리나 계정이 필요 없습니다.

```sh
python3 -B OfferWatch-Promotions.zip
```

원본 프로젝트 또는 전체 파일럿 폴더에서는 `python3 -B -m tools.promo_replay`를 사용합니다. 작은 ZIP을 풀었다면 그 폴더에서 `python3 -B .`을 사용합니다. 가상 시계에서 첫 공지의 후보가 비어 있고 두 번째 공지는 perk03 한 장, 예상액 98,500원이어야 합니다. 순서가 뒤집히고 중복된 공지도 함께 읽습니다. 이 실습은 기기 안에서 확인할 대상까지 고릅니다. 실제 알림과 구매는 실행하지 않습니다.

## 직접 변환하고 검산하기

작은 ZIP을 풀거나 전체 파일럿의 최상위 폴더에서 실행합니다. 예시 매장 기록 당시의 시각을 씁니다. 아래 파일 이름이 비어 있는 연습 폴더를 사용하세요. POSIX 셸 기준입니다.

```sh
python3 -B -m tools.promo_import examples/promotions/permit.json examples/promotions/before.json --at 2026-12-26T05:08:48Z > initial.json
python3 -B -m tools.promo_import examples/promotions/permit.json examples/promotions/after.json --at 2026-12-26T05:08:48Z > updated.json
python3 -B -m tools.resend publish initial.json --campaign LAMP-003 --revision 1 > initial.html
python3 -B -m tools.resend revise initial.html updated.json > updated.html
python3 -B -m tools.resend resume examples/promotions/local.json updated.html initial.html --at 2026-12-26T05:08:52Z
```

## 매장의 입력과 기기의 입력

- `permit.json`은 판매자의 별도 공개 허가입니다. 단일 지역 KR, 언어, 상품 코드와 매장 내 상품 ID, 승인한 쿠폰 ID와 코드 쌍, 공개 기간을 확인합니다. Google의 게재 위치나 공개된 할인 코드만으로 승인하지 않습니다.
- `before.json`과 `after.json`은 로컬 매장에서 추출한 실험용 묶음입니다. `promotion` 안쪽만 Google for WooCommerce 3.14.0 변환기의 출력입니다. 바깥쪽의 상품가와 배송 규칙 및 각 쿠폰의 무료 배송 여부는 같은 매장에서 따로 읽습니다. 전체 Google 파일이나 판매자 계정 내보내기를 직접 넣을 수 없습니다.
- `unrestricted`는 원본과 대조한 매장이 발행 중인 단품, 쿠폰 한 장, 제한 없는 사용 대상, 정확한 금액과 명시적 기한을 확인했다는 가정입니다. 매장 추출기는 대상·상한·횟수·계정·상품 제한이 다르면 중단합니다. 사람이 미확인 값을 참으로 바꾸지 마세요. 고정액은 원 단위, 정률은 원본 정수 `native_percent`와 일치할 때만 처리합니다. 이 묶음에는 서명이나 최신성 증명이 없습니다. 본인 소유의 합성 실습 데이터만 사용하세요.
- `rule`은 할인 뒤 최소액 도달 또는 승인된 무료 배송 쿠폰이라는 한 가지 규칙만 지원합니다. 세금이 추가되는 경우, 다른 배송 지역, 여러 장 중복과 묶음 할인은 범위 밖입니다. 누락·충돌·비공개 조건이 있으면 묶음 전체를 중단합니다.
- `local.json`은 에이전트만 읽는 가상 허용 목록과 예산입니다. 판매자에게 주지 않습니다. `seller.json`은 첫 실험의 세 번째 변경 직후 나온 공개 예시입니다. 두 번째 실험은 별도 기한을 갖습니다.

## 시간과 철회

판매자 승인, 실제 적용, 별도 노출 기간이 모두 열린 시점에만 변환합니다. 시작은 포함하고 끝은 제외하며 가장 이른 종료를 씁니다. 확정한 오프셋을 먼저 읽고 UTC로 변환하세요. 날짜만 있거나 시차를 모르면 중단합니다.

생성된 공지에는 종료 시각만 남습니다. 재시작·재사용·시계 역행 시 원래의 기간과 최신 승인으로 다시 변환하세요. 요청자가 철회했거나 최신 가격과 유효기간을 확인하지 못하면 알림을 보류합니다. 도착한 메일의 본문은 구매 권한을 주지 않습니다.
