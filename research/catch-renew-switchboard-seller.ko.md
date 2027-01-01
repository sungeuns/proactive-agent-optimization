# 상품 저장 외의 변화도 한 번의 신호로 알릴 수 있을까

**격리 매장 두 곳에서 같은 실험을 반복했다. 매회 21번의 신호로 공개 행사 정보의 변화 20건을 모두 포착했다.** 상품 저장만 보고 요청당 한 번 깨우는 방식에서는 신호 21번 중 16번만 공개 정보의 변화와 일치했다. 배송료 변경, 상품 암호 설정과 해제, 영구 삭제를 놓쳤다.

[판매자 플러그인](../tools/offerwatch_renew_switchboard_woo.php) · [계획](catch-renew-switchboard-seller-plan.ko.md) · [두 실행 원본](../results/measured/catch-renew-switchboard-seller.json) · [요약](../results/catch-renew-switchboard-seller.json) · [검산 코드](../optional/catch_renew_switchboard_seller.py)

## 같은 작업에서 어떤 신호가 발생했나

매회 WordPress 7.2, WooCommerce 11.4.1, PHP 8.5.4, MariaDB 11.8.6의 새 매장을 만들었다. 판매자가 상품 64개를 승인했고, 별도 상품 64개는 승인 밖에 두었다. 정상 설정에서 읽기를 포함해 28단계를 실행했다. 단계마다 비회원 HTTP로 Bulletin의 행사 목록과 다음 확인 시각을 읽고 가격, 배송료, 재고, 공개 여부, 기간을 검산했다. 응답 생성 시각만 달라진 경우는 변경에서 제외했다.

| 신호 기준 | 횟수 | 변경 20건 중 감지 | 불필요하게 깨운 단계 |
|---|---:|---:|---:|
| Woo 상품 저장마다 | 335 | 16 | 5 |
| 상품을 저장한 요청마다 한 번 | 21 | 16 | 5 |
| Switchboard가 파일을 교체할 때 | 21 | 20 | 1 |

첫 두 줄은 동일한 실행에서 관찰한 `woocommerce_after_product_object_save` 호출을 저장별 또는 요청별로 집계했다. 마지막 줄은 Linux inotify로 실제 `tick` 파일 교체를 세었다. 승인 밖 상품 등록, 승인 상품 제목 수정, 내용이 같은 재저장 각각 64회에서 파일 교체는 없었다. 한 요청으로 64개를 할인하고 다른 요청으로 63개를 취소할 때는 각각 한 번 교체했다. 저장별 335회와 비교하면 신호 수가 약 16분의 1이다. 요청 단위 비교에서 개선된 지표는 감지 범위다. 일괄 편집 비중이 높은 고정 시나리오여서 이 비율로 일반 매장 비용을 추정할 수 없다.

남은 불필요한 신호는 재고가 5개에서 4개로 줄었을 때였다. 상품 한 개의 구매 가능 여부가 유지돼 공개 목록에는 변화가 없었다. 품절·입고를 놓치지 않도록 재고 수량 변화도 계속 감지한다. 같은 4개로 다시 저장하면 신호가 발생하지 않았다. 판매자의 신호 발생은 실제 사용자 알림, 알림 도착 시간, 매출 효과와 별도로 측정한다.

## 비공개 시험 매장에 연결하기

1. [Bulletin 0.2 생성 코드](../optional/catch_renew_bulletin_wide_source.py)의 `plugin()`으로 만든 플러그인과 Switchboard를 함께 사용한다. 실측에서는 두 파일을 격리 매장의 MU 플러그인 하나로 합쳤다. [기본 판매자 문서](catch-renew-bulletin-seller.ko.md)의 단일 사이트·단순 원화 상품 조건을 따른다.
2. PHP 작업자 소유의 전용 로컬 POSIX 디렉터리를 미리 만든다. 권한은 0700으로 설정한다. 실제 절대 경로를 끝 슬래시 없이 사용한다. 웹 루트·WordPress·콘텐츠 폴더 밖에서, 웹 서버 별칭으로 공개되지 않고 상위 경로 또한 신뢰할 수 있는 곳을 고른다. 플러그인이 매장의 모든 웹 서버 별칭을 확인할 수는 없다.
3. WordPress를 불러오기 전에 아래 예시처럼 상수를 지정한다. 웹, 예약 작업, CLI에 같은 설정이 필요하다. 상품 ID는 Bulletin에서 공개할 대상으로 한정한다. Switchboard는 기본 저장 위치를 지정하거나 폴더를 생성하지 않는다.

```php
define('OFFERWATCH_BULLETIN_IDS', [10, 11, 12]);
define('OFFERWATCH_SWITCHBOARD_DIR', '/srv/private/offerwatch');
```

4. 같은 계정의 로컬 읽기 프로세스는 시작할 때 목록을 읽고, `tick` 내용이 달라지면 다시 읽는다. 파일 한 줄은 무작위 16바이트를 소문자 16진수로 표현한 32자리와 LF이며 권한은 0600이다. 상품, 금액, 주소와 관심 사용자 정보는 들어가지 않는다. 파일 변경 시점으로 매장 활동을 추정할 수 있으므로 외부 공개를 피한다. 신청 상품, 재고, 실제 구매가, 유효 기간을 재확인한 뒤 사용자 알림을 판단한다.
5. 기존 파일의 변경 시각만 비교하면 짧은 간격의 편집을 놓칠 수 있다. 정상 파일을 읽기 전후에 토큰이 달라지면 다시 확인한다. 여러 요청이 합쳐질 수 있으며 신호에는 순번과 이력이 없다. 새 쓰기 없이 찾아오는 예약 시작과 종료, 직접 SQL 변경, 설정 파일 변경, 다른 서버에서의 저장, 프로세스 중단에는 별도의 시각 예약과 정기 재확인이 필요하다.

## 실패 조건과 재현

매회 정상 28단계 외에 잘못된 권한의 디렉터리, 형식이 다른 기존 파일, 심볼릭 링크, 하드 링크, 잘못된 파일 권한, 중복 ID, 모의 공개 루트, 디렉터리 링크, 없는 폴더를 차례로 확인했다. **아홉 조건에서 신호 교체 0회, 상품 할인 저장과 HTTP 가격 반영 9회**였다. 정상 폴더 복구 후 재저장하면 다시 신호가 생겼다. 이 구현은 파일 교체를 요청 종료까지 합친다. 장시간 실행하는 한 프로세스, 동시 편집, 전원 장애에 대한 내구성은 검증하지 않았다.

```sh
python3 -B -S -m optional.catch_renew_switchboard_seller
python3 -B -S -m unittest tests.test_catch_renew_switchboard_seller
```

실측에는 저장소의 Woo 오프라인 시험 패키지와 Linux 격리 실행 환경이 필요하다. 아래 두 명령은 서로 다른 새 매장의 원시 관측을 만든다. 관측 파일에는 신호 토큰이나 매장 접근 키를 남기지 않는다.

```sh
work=$(mktemp -d)
sh optional/catch_renew_switchboard_seller_run.sh > "$work/ow-run-1.json"
sh optional/catch_renew_switchboard_seller_run.sh > "$work/ow-run-2.json"
python3 -B -S - "$work" <<'PY'
import json
import sys
from pathlib import Path
from optional.catch_renew_switchboard_seller import repeat
print(repeat([json.loads((Path(sys.argv[1]) / f'ow-run-{i}.json').read_bytes()) for i in (1, 2)]))
PY
```
