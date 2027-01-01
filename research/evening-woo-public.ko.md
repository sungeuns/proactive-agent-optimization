# 놓친 마감 변경을 공개 상품에서 다시 확인하기

[공개 조회 모듈](../woocommerce/offerwatch-evening-public/offerwatch-evening-public.php)은 기본적으로 꺼져 있다. [Evening의 두 설정과 플러그인](evening-woo.ko.md)에 아래 승인을 추가하고 공개 모듈을 별도로 활성화한다. 상품의 공개 회차 식별자와 시각을 누구나 비회원으로 읽을 수 있다.

```php
define( 'OFFERWATCH_EVENING_PUBLIC', [ 11 ] );
```

승인한 상품이 실제 할인 중이면 Store API 상품 상세·목록의 `extensions["offerwatch-evening"]`에 `instance, start, end, read`가 나온다. 모두 기존 Window의 회차 UUID와 Unix 초다. 가격 옆에도 같은 네 필드를 담은 `time.offerwatch-evening` 한 개와 UTC 마감 문구가 보인다. 상품 API의 `price_html`에서는 속성 순서가 바뀌었다. 공개 확장 필드를 우선 읽고 HTML은 속성 이름과 사람이 읽는 종료 시각을 함께 대조한다.

**비회원 1개 카트와 별개로 현재 공개 상태만 확인한다.** 로컬 WordPress 7.2와 WooCommerce 11.4.1에 세 플러그인을 실제 활성화했다. 25회 관측마다 가격 HTML, Woo 기본 단품 가격 템플릿, 상품 상세와 목록을 읽었다. 내부 REST와 실제 PHP 템플릿을 사용했다.

- 즉시 시작·마감 연장·지연된 시작 작업 처리 후 3건에서만 네 필드와 종료 문구가 보였다. 연장 후 새 비회원 카트의 Window 회차·시작·마감도 일치했다.
- 기본 미승인, 잘못된 설정, 관리자·로그인 계정, 숨김·비공개·품절, 예약 전, 취소, 만료 등 22건에서는 해당 정보를 확인할 수 없었다. 설정에 따라 필드가 빠지거나 빈 값이었다. 한 상품은 비공개라 상세 조회도 거부됐다.
- 예약 시각이 지났어도 저장가가 정가인 동안은 보류했다. 같은 상품의 시작 작업이 실제 처리되자 표시됐다. 공개 필드 부재만으로 취소를 확정하지 않는다. 이 모듈은 전달 보장, 이력 보존, 결제 견적, 실제 브라우저나 중간 캐시의 최신성을 검증하지 않는다.

[원자료](../results/evening-woo-public.json) · [측정·검산](../optional/evening_woo_public.py) · [회귀검사](../tests/test_evening_woo_public.py)

```sh
python3 -B -m optional.evening_woo_public
python3 -B -m unittest discover -s tests -p 'test_evening_woo_public.py'
```

기존 격리 Woo 환경에서 첫 명령에 `--measure`를 붙이면 공개 모듈 실험만 다시 측정한다.
