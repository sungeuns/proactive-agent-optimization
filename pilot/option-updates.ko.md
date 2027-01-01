# 재입고 공지가 빠졌을 때의 복구 실습

[비교 화면](../docs/catchup.ko.html)에서 누락된 메일 수와 초기 동기화 비용을 바꿔 봅니다. 첫 화면은 1번 크기 재입고를 포함한 두 통이 빠지고 마지막 한 통만 도착한 경우입니다. 가격은 계속 10만 원입니다. 1만 원 쿠폰을 쓰고 무료 배송을 적용하면 9만 원입니다.

## 매장에 이미 있는 정보 확인

압축을 풀고 최상위 폴더에서 Python 3.12 이상으로 실행합니다. 아래 명령은 네트워크에 연결하지 않습니다. 예시는 임시 WooCommerce 매장에서 받은 실제 응답 형식입니다.

```sh
python3 -B -m tools.woo_sizes examples/option-updates/roster.json
python3 -B -m tools.woo_sizes examples/option-updates/roster.json --rows examples/option-updates/after.json --terms examples/option-updates/terms.json
```

1. 첫 명령은 판매자가 확인한 [코드표](../examples/option-updates/roster.json)로 공개 조회 경로만 출력합니다. 상위 상품 ID, 옵션 ID, 상품 코드, 크기를 등록합니다. 개인의 선택과 한도는 넣지 않습니다.
2. 두 번째는 [공개 목록](../examples/option-updates/after.json)과 [응답 행 수·페이지 수 및 판매 조건](../examples/option-updates/terms.json)을 읽어 [현재판](../examples/option-updates/current.json)을 만듭니다. [변경 전](../examples/option-updates/before.json)과 비교해 보세요.
3. 매장에 적용할 때는 승인된 같은 매장의 동일 시점 응답에서 X-WP-Total과 X-WP-TotalPages를 각각 total과 pages에 옮깁니다. 판매자가 따로 제공하는 판 번호·마감·배송 규칙도 그 시점에 맞춰 확인합니다. 수기로 다른 시점의 규칙을 붙이는 실수는 도구가 모두 감지할 수 없습니다.

이 예시는 원화, 한 상품의 size 속성 한 가지, 고정 코드 1~100개, 전체 한 페이지, 정수 원화 배송비와 무료 배송 기준만 지원합니다. 응답의 variation 문자열은 예시와 같은 `size: 1` 형식이어야 합니다. 다른 언어로 표시된 속성, 예약 주문, 품절 행 누락, 여러 페이지, 코드 변경은 보류합니다. 목록이 바뀌면 판매자의 새 전체 목록을 점검하고 승인 범위를 분리해 다시 대조합니다. 상품 페이지의 기본값으로 누락 행을 채우지 않습니다.

## 최근 세 번을 한 통으로 만들기

```sh
python3 -B -m tools.option_updates publish examples/option-updates/history.json
```

[공개 목록 네 판](../examples/option-updates/history.json)의 연속된 세 변경에서 코드별 마지막 값을 한 번씩 넣습니다. 중간 판에서만 다른 값으로 바뀌었다가 원복한 경우도 포함합니다. 결과는 [세 변경을 담은 공지](../examples/option-updates/three.html)입니다. 이 공지는 실습용 고정 양식입니다. 체크섬은 전체 재구성 결과가 같은지 검사하며 판매자의 신원을 인증하지 않습니다.

## 승인한 크기만 확인하기

```sh
python3 -B -m tools.option_updates plan examples/option-updates/local.json examples/option-updates/base.json examples/option-updates/last.html --at 2030-02-10T02:59:00Z
python3 -B -m tools.option_updates plan examples/option-updates/local.json examples/option-updates/base.json examples/option-updates/last.html --at 2030-02-10T02:59:00Z --recover-with examples/option-updates/current.json
python3 -B -m tools.option_updates plan examples/option-updates/local.json examples/option-updates/base.json examples/option-updates/three.html --at 2030-02-10T02:59:00Z
python3 -B -m tools.option_updates plan examples/option-updates/local.json examples/option-updates/base.json examples/option-updates/three.html --at 2030-02-10T02:59:00Z --verify-with examples/option-updates/current.json
```

| 결과 | 다음에 할 일 |
|---|---|
| need_snapshot | 기준판이 1판이고 마지막 공지는 3판에서 시작합니다. 전체를 다시 읽어야 합니다. |
| recovered | 복구할 때만 지정한 파일을 사용합니다. 1번 크기를 확인합니다. |
| merged | 세 단계가 담겨 있어 추가 조회 없이 1번 크기를 찾습니다. |
| verified | 공지보다 더 새 판이 있을 수 있어 지정한 전체 목록까지 확인합니다. |

`--recover-with`는 복구가 필요할 때만 작동합니다. 이미 지난 공지에 제때 반응하려면 `--verify-with`로 현행 목록을 대조합니다. 최신본이라고 받은 자료도 공지보다 오래됐다면 `lagging`으로 보류합니다. 실시간으로 가격이나 재고를 확인해 주는 서비스는 아닙니다.

기기 안의 [승인 예시](../examples/option-updates/local.json)와 [기준판](../examples/option-updates/base.json)은 판매자에게 보내지 않습니다. checks는 실제 개인 견적을 다시 확인할 후보입니다. 이 명령은 기기 상태를 쓰지 않습니다. 이전에 이미 처리한 4판을 기준판으로 주면 repeat가 나옵니다. 매번 1판을 주면 다시 병합합니다. 실제 에이전트는 확인이 남아 있는 승인과 완료한 승인을 따로 저장해야 합니다. [재전달과 한 번의 기록](variants.ko.md)도 확인하세요.

[측정과 한계](../research/fresh.ko.md) · [기존 매장 API 대조](../research/fresh-group.ko.md)
