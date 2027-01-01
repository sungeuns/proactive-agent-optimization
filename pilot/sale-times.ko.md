# 할인 시작 시각 하나만 안전하게 공개할 수 있을까

[문구 도구](../docs/start-card.ko.html) · [가상 할인 결과 보기](../docs/start-report.ko.html) · [판매자 연동 실험](../research/feed-export.ko.md)

목표는 판매자가 이미 공개하기로 한 **특정 옵션의 할인 시작 시각**만 알려 주는 것입니다. 에이전트는 그때 현재 재고, 배송비와 쿠폰을 반영한 실제 총액, 알림 허용 상태를 다시 확인합니다. 이 자료는 구매, 구독, 개별 연락에 대한 허락을 주지 않습니다. 미공개 행사나 일정 공개 승인이 없는 매장은 이 절차를 건너뛰고 적용 후 변경 공지를 시험합니다.

## 브라우저에서 시작하기

1. [시작 문구 도구](../docs/start-card.ko.html)를 열고 ‘가상 예시 넣기’를 누릅니다. 예시 시계는 2032년으로 고정됩니다.
2. 판매자 피드 시각과 매장에서 직접 확인한 시각이 같은지 봅니다. 한국 시각 오전 10시 2분 21초는 같은 날 01시 02분 21초 UTC입니다. 입력이 다르면 출력을 멈춥니다.
3. 해당 SKU와 시각을 공개할 수 있는 경우에만 확인합니다. 연습용으로 일반 문구, HTML time, JSON-LD, JSON 초안을 만들 수 있습니다. 기존 페이지에 같은 상품의 Offer가 있다면 별도 시각 초안을 현재 판매가 설명과 섞지 마세요. 이 도구는 매장이나 검색엔진에 아무것도 제출하지 않습니다.

브라우저 도구는 입력한 두 시각만 비교합니다. 실물 상품과 외부 피드 ID의 연결은 운영자가 확인해야 합니다. 보유한 전체 상품 파일, 고객 자료, 키, 내부 주소를 화면에 붙이지 마세요.

## 승인된 시험 매장 자료로 대조하기

받은 파일을 그대로 공개하지 마세요. [예시 판매자 자료](../examples/start/merchant.json)는 가상 플러그인이 변환한 일부 필드입니다. [독립 확인표](../examples/start/binding.json)에는 매장 담당자가 별도로 확인한 내용을 넣습니다. 피드만 보고 이 표까지 자동으로 만들면 잘못된 매핑도 그대로 통과합니다.

- `offerId`, `feedLabel`, `contentLanguage`는 판매자 연동에 사용하는 값입니다. `sku`는 실제 공개할 정확한 옵션입니다. 두 ID가 다를 수 있고 여러 매장의 ID가 같을 수도 있습니다.
- `link`는 해당 옵션의 공개 HTTPS 주소입니다. 피드의 주소와 쿼리까지 일치해야 합니다. 여러 옵션이 한 주소를 쓰면 상품 ID와 옵션 연결도 직접 확인합니다.
- `savedStart`는 가져온 뒤 매장에서 별도로 읽은 시작 시각입니다. UTC 또는 명시된 시간대가 있어야 합니다. 애매한 현지 시각, 날짜뿐인 값, 추정으로 만든 시각은 사용하지 않습니다.
- `publishStart`는 공개 승인을 별도로 얻었을 때만 true로 둡니다. 이 필드가 권한을 인증하지는 않습니다. 원본의 표시 제한, 엠바고, 채널 계약을 운영자가 먼저 확인합니다.

Python 3.10 이상에서 다음 명령은 가상 자료로만 실행합니다. 첫 명령은 일치 여부만, 두 번째는 한국어 문구와 시간 태그를 출력합니다.

```sh
python3 -B -m tools.sale_times examples/start/merchant.json --input merchant --binding examples/start/binding.json --at 2032-01-01T00:00Z
python3 -B -m tools.sale_times examples/start/merchant.json --input merchant --binding examples/start/binding.json --at 2032-01-01T00:00Z --preview time --korean
```

출력에는 매장 SKU와 시작 시각만 사용합니다. 형식은 `plain`, `time`, `markup`, `json`으로 바꿀 수 있습니다. 실제 점검에서는 가상 시계 `--at`을 생략합니다. 파일은 신뢰할 수 있는 로컬 사본만 사용하고 출처와 최신성을 확인합니다.

[분 단위 TSV 예시](../examples/start/offers.tsv)는 10시 02분입니다. 초 단위 행사보다 21초 빠르므로 앞의 확인표를 쓰면 중단됩니다. [분 단위로 확인한 별도 행사](../examples/start/minute.json)와 비교해야 통과합니다.

```sh
python3 -B -m tools.sale_times examples/start/offers.tsv --input tsv --binding examples/start/minute.json --at 2032-01-01T00:00Z --preview json
```

자료 범위는 UTF-8 4 MiB, 향후 31일, 초 단위까지 정확한 시각입니다. CSV와 TSV는 단일 시장·언어의 `id`, `link`, `sale_price_effective_date` 열을 요구합니다. `feed_label`과 `content_language`가 없으면 제공자가 시장과 언어를 별도로 확인합니다. JSON은 한 건 또는 한 페이지로 완결된 products 배열의 상품 속성을 씁니다. 이 로컬 시험 도구의 제한이며 외부 플랫폼의 등록 요건은 다를 수 있습니다.

## 시작 전 다시 바뀌었을 때

같은 상품과 매장 안에서 순서가 증가하는 변경 번호를 제공하면 지연된 예전 공지를 구별할 수 있습니다. 변경을 통째로 놓친 경우에는 최신본을 직접 다시 확인합니다. 위 문구 생성기는 순번이나 구독을 관리하지 않습니다. [가상 실험](../research/start.ko.md)에서 시각을 다시 조회하는 비용과 누락을 어떻게 비교했는지 확인하세요.
