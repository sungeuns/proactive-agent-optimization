# 상품을 저장하지 않고 주문 수량 규칙만 바꾸면

2026년 12월 30일 UTC · LotSync 판매자 실험

**가격과 재고가 같아도 카트가 거절에서 허용으로 바뀌었다.** 수량 규칙을 별도 WordPress 옵션에 둔 실험 매장에서 퀸 2개와 싱글 1개의 구매 제한이 풀린 6건 모두 상품 저장 훅이 조용했다. 같은 6건을 옵션의 수정 성공 훅으로 잡았다. 이 훅만 사용하면 규칙 삭제와 재등록으로 생긴 상태 전환 5건을 놓쳤다. 규칙을 지웠을 때는 구매 가능 여부를 미상으로 돌렸다.

## 실제로 측정한 범위

WordPress 7.2, WooCommerce 11.4.1, PHP 8.5.4를 설치한 독립 임시 매장 두 곳에서 각각 25단계를 실행했다. [LotBell의 실험 규칙](../optional/catch_renew_lotbell_policy.php)을 그대로 사용했다. 두 번째 매장은 규칙 8개의 순서를 뒤집고 마지막을 삭제 대신 옵션별 2개 강제로 바꿨다. 외부 HTTP를 차단했고 고객, 주문, 결제, 유료 플러그인은 없다. 실제 확장 제품이 규칙을 같은 곳에 저장하는지, 저장 시 상품까지 갱신하는지는 확인하지 않았다.

퀸 96,000원과 싱글 97,000원, 초기 개별 재고 5개와 6개로 설정했다. 매 단계 [TwinBell](../tools/offerwatch_renew_twinbell_woo.php)이 읽은 두 단가와 구매 가능 수량 구간은 같았다. 수량 구간 4는 4개 이상이다. 매장마다 비회원 카트 한 개에 퀸 2개와 싱글 1개를 담아 두고, 전체 단계에서 수량 3개와 배송 전 상품액 289,000원이 유지되는지 검사했다. [별도 화면 실험](catch-renew-lotsync-plan.ko.md)과 단가와 배송 조건이 다르다.

- 각 단계의 최신 규칙은 WordPress 캐시를 비우고 다시 읽었다. 실제 WooCommerce v3 상품 응답을 만드는 과정에 실험 규칙 네 필드를 더했다. 지원 규칙 41단계 모두 이 필드와 재고에서 계산한 2+1 판정이 Store API의 카트 오류 검사와 일치했다. 같은 규칙을 다른 경로에서 읽은 일관성 검증이다.
- 별도 주문 제한이 걸린 `other` 4단계의 카트는 모두 거절됐다. 공개 판정은 미상으로 유지했다. 옵션이 사라진 5단계는 근거가 없어 카트 규칙 검사를 건너뛰고 미상으로 기록했다. 두 경우 모두 공개 단가와 허용 조합을 숨겼다.
- 전체 50단계는 대상 옵션 변경 38건, 같은 값 재저장 또는 중복 삭제 6건, 상품 저장 양성 대조 4건, 무관한 옵션 수정 2건이다. 동일 값은 [WordPress의 동등성 검사](https://developer.wordpress.org/reference/functions/update_option/)를 거치며, 무변화 6건에서 대상 옵션 훅과 내부 순번 증가가 모두 없었다.

## 어디서 변화를 알 수 있었나

WordPress가 값을 쓰기 전 [추가](https://developer.wordpress.org/reference/hooks/add_option/)·[수정](https://developer.wordpress.org/reference/hooks/update_option/)·[삭제](https://developer.wordpress.org/reference/hooks/delete_option/) 훅 안에서 기존 값을 읽으면 38건 모두 이전 상태였다. 성공 후 [added_option](https://developer.wordpress.org/reference/hooks/added_option/) 4건, [updated_option](https://developer.wordpress.org/reference/hooks/updated_option/) 31건, [deleted_option](https://developer.wordpress.org/reference/hooks/deleted_option/) 3건에서는 새 상태를 읽었다. 옵션 이름이 일치할 때만 기록했다.

WooCommerce의 [부모 상품 저장](https://github.com/woocommerce/woocommerce/blob/trunk/plugins/woocommerce/includes/data-stores/class-wc-product-data-store-cpt.php)과 [변형 상품 저장](https://github.com/woocommerce/woocommerce/blob/trunk/plugins/woocommerce/includes/data-stores/class-wc-product-variation-data-store-cpt.php)에 쓰이는 `woocommerce_update_product`, `woocommerce_update_product_variation`과 공통 `woocommerce_after_product_object_save`를 관측했다. 대상 옵션이 바뀐 38건에서 세 훅과 세 상품의 `post_modified_gmt` 변화는 0건이었다. 별도 대조에서 부모 또는 퀸을 직접 저장한 4건은 매번 해당 저장 훅과 공통 훅이 실행됐다.

## 변경 한 번씩 분리한 비교

매장별 최초 옵션 추가 1건씩을 뺀 36번의 전환마다 **직전 상태를 정확히 알고 있었다**고 두고 새로 읽을 계기가 있는지 비교했다. 4개 주문 조합의 공개 표가 34번 변했고, 그중 2+1의 가능·불가·미상은 26번 변했다. 가능에서 불가로 7번, 가능에서 미상으로 7번 이동했다. 미상에서 가능으로 6번 이동한 경우는 확인된 불가 해제에서 제외했다. 열 사이에는 중복이 있다.

| 새로 읽는 계기 | 놓친 표 변경 /34 | 놓친 2+1 상태 전환 /26 | 놓친 불가 해제 /6 | 놓친 가능 종료 /14 |
|---|---:|---:|---:|---:|
| 상품 저장 | 34 | 26 | 6 | 14 |
| 옵션 수정 성공만 | 5 | 5 | 0 | 3 |
| 초마다 첫 변경 | 33 | 25 | 6 | 13 |
| 초마다 마지막 변경 | 31 | 23 | 6 | 12 |
| 옵션 추가·수정·삭제 성공마다 내부 순번 갱신과 재조회 | 0 | 0 | 0 | 0 |

초마다 마지막 변경은 미래까지 보고 해당 초의 마지막 건을 선택한 비교다. 전환별 누락 수는 장기 누적 오판 횟수나 화면 표시 건수를 뜻하지 않는다.

## 같은 초에 몰릴 때의 민감도

성공 훅 안에서 실제 벽시각을 읽어 매장별 시작 초를 뺀 마이크로초만 기록했다. 매장 A의 19건은 한 초, B의 19건은 두 초에 걸쳤다. 매 초 한 건만 남기면 원래 38건 중 35건이 빠진다. 짧은 간격으로 설정을 반복한 스트레스 실험이라 이 비율을 일반 매장에 적용할 수 없다.

시작 경계의 우연한 영향을 줄이려고, 고정 길이 구간마다 첫 변경만 처리할 때 모든 시작 위치에 걸친 누락 기댓값도 계산했다. 바로 앞 성공 훅과의 간격이 d, 구간이 w이면 같은 구간에 들어갈 비율은 `max(0, 1 - d/w)`다. 이 값을 대상 전환마다 더했다.

| 구간 | 규칙 변경 누락 기댓값 /36 | 불가 해제 누락 기댓값 /6 |
|---|---:|---:|
| 10ms | 0.00 | 0.00 |
| 50ms | 19.58 | 3.11 |
| 100ms | 25.99 | 4.44 |
| 250ms | 31.30 | 5.38 |
| 1초 | 34.75 | 5.84 |

간격이 충분히 벌어지는 이번 10ms 조건에서는 순번으로 얻을 추가 검출이 없었다. 각 단계마다 카트와 상품 판독을 수행해 관측 자체가 쓰기 간격을 늘린다. 새 설치 두 곳으로 다시 검증했을 때도 훅·카트·내부 순번 결과는 같았고 초마다 마지막 변경을 남길 때 불가 해제 누락은 5건으로 달라졌다. 재검증은 표에 합산하지 않았다.

## 내부 순번과 다시 읽기의 역할

1. **판매자 내부에서 변경을 구분한다.** 실험에서는 후속 훅마다 전용 옵션의 순번을 올렸다. 각 매장에서 19에 도달했고 별도 WP-CLI 프로세스로 다시 읽어도 마지막 상태와 순번이 일치했다. 단일 작성자에서만 검증했다. 이 읽기와 쓰기는 원자적이지 않다. 동시 처리나 중간 장애에 대비하려면 순서를 보장하는 기록, 변경 후 재조회, 정기 대조가 필요하다.
2. **허용 표가 같으면 새 알림을 만들지 않는다.** [LotSync](../tools/offerwatch_renew_lotsync.py) 재생에서 내부 변경은 38번, 최초 두 표를 포함한 공개 순번 발급은 36번이었다. 합계 정확히 4개와 각 옵션 정확히 2개가 이번 네 조합에서 같은 표로 귀결됐다. 판매자 내부 순번과 규칙명은 공개 표에 넣지 않았다.
3. **최신 상태를 다시 확인한다.** 순서만 모사한 1단계당 1ms의 논리 시계에서 전부 전달하면 표시 요청과 철회 요청이 각각 6번이었다. 각 매장의 마지막 변경 전달만 누락시키면 두 번 모두 표시 상태가 계속됐다. 새 프로세스의 최신 표를 받으면 두 번 모두 철회했고 뒤늦은 옛 표를 무시했다. 재조회 없이 마지막 관측 후 3초가 되면 둘 다 미상으로 철회했다. 이는 기기 상태 재생 결과이며 벽시각 기준 화면 측정은 별도다.
4. **이미 지나간 변화는 구별한다.** 허용 → 짝수만 허용 → 허용에서 가운데 판을 빼면 기기는 두 매장 모두 순번 공백을 감지한다. 마지막 허용 표만으로는 중간의 불가 상태를 입증할 수 없어 새 해제 알림을 내지 않았다. 모든 순간이 중요하다면 마지막 표 외에 유효 기한이 있는 변경 이력과 연속성 검증이 추가로 필요하다.

## 재현

저장한 [두 설치의 관측값](../results/measured/catch-renew-lotsync-hook.json)을 먼저 SHA-256으로 대조한다. 기본 명령은 설치와 네트워크 없이 전체 집계를 다시 계산한다.

```sh
python3 -B -S -m optional.catch_renew_lotsync_hook
python3 -B -S -m unittest tests.test_catch_renew_lotsync_hook
ruff check optional/catch_renew_lotsync_hook.py tests/test_catch_renew_lotsync_hook.py
```

프로젝트의 격리 실험용 WordPress·WooCommerce·PHP·WP-CLI·MariaDB가 준비된 환경에서는 아래 명령을 실행한다. [LocalShop](../optional/catch_renew_clerk_live.py)이 임시 DB 두 개를 순서대로 만들고 삭제한다. [PHP 측정기](../optional/catch_renew_lotsync_hook.php)는 실험 주소, 로컬 DB 소켓, 외부 HTTP 차단과 비회원 조건을 확인한다. 원본 관측 파일은 덮어쓰지 않는다. 실행마다 실제 간격과 초 경계가 달라진다.

```sh
python3 -B -S -m optional.catch_renew_lotsync_hook --live
```
