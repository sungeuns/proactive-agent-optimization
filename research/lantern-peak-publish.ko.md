# WP-CLI로 비회원 카드 이력을 발행하는 절차

[두 임시 매장의 실측](../results/measured/lantern-peak-publish.json)에서 Tag 0.3.0의 최종 카드 판독은 0/12건, 0.3.1은 **12/12건**이었다. 두 버전에서 판매자가 저장한 판과 HTML 본문은 같았다. 기존 판독기는 변경하지 않았다. 설치할 때는 0.3.1을 사용하고 일반 상품 페이지와 비회원 카드 양쪽의 최종 응답을 점검한다.

## 실측 전 계획

격리한 WooCommerce 상점에 로컬 Tag 0.3.0 ZIP을 풀고 실제 WP-CLI에서 활성화한다. 외부 HTTP, 이메일, 자동 cron, 외부 DB 접속은 차단한다. 웹 요청에 사용하는 설정 파일과 WP-CLI 설정을 동일하게 유지한다. 비회원 카드는 별도 PHP 프로세스에서 실제 WordPress 첫 진입 파일을 불러와 읽는다.

상품 10, LOC01, 단가 95,000원에 정액 운임만 5,000원 → 5,001원 → 5,000원으로 바꾼다. 발행 전과 변경 후 미발행, 정상 발행, 이전 판 번호 재사용, 로그인한 발행자, 이력 비활성화, 다른 시리즈로 이전 기록에 덮어쓰기, 플러그인 비활성화, 로컬 이력 삭제, 새 시리즈의 첫 발행을 비교한다. 각 발행에 사용한 판 번호와 반환값, 저장 옵션, 비회원 카드의 가격과 이력, 별도 카트를 대조한다. 종료 시각은 실험 내내 같은 고정값을 쓴다. 관리자와 에이전트 사이의 외부 전송은 수행하지 않는다.

## 첫 실행에서 확인한 최종 응답 문제

이력 저장에는 성공했지만 0.3.0에서는 원본 비회원 카드 12개를 기존 판독기가 모두 거절했다. 우커머스 11.4.1의 `woocommerce/src/Internal/StructuredData/OpenGraph.php`를 로컬 설치 ZIP에서 확인했다. `handle_template_redirect()`가 WordPress의 `wp_template_enhancement_output_buffer`에 콜백을 연결한다. 템플릿 생성 뒤 `</head>` 앞에 링크 미리보기용 태그가 붙었다. 상품의 실제 단가는 95,000원인데 `og:price:amount`는 정상가 111,000원이어서 첫 가격 태그를 읽는 단순한 해결법도 위험하다.

전체 응답을 확인하기 위해 PHP에 비회원 GET 환경을 설정하고 `index.php`부터 실행했다. 프로세스가 종료될 때까지 기다려 표준 출력 그대로를 저장했다. WP-CLI와 이 비회원 프로세스에는 같은 임시 `wp-config.php`를 제공했다. 별도 카트 검증기는 자체 부트스트랩을 사용하므로 실행 전후 그 설정 파일을 제거했다. WordPress·WooCommerce 설치 파일에는 변경이 없다.

## 후속 시험

0.3.0의 12개 원본을 보존하고 0.3.1 ZIP을 별도 임시 매장에 설치해 같은 절차를 반복한다. [카드 전용 필터](../woocommerce/offerwatch-tag/peak-card.php)가 `woocommerce_enable_open_graph`를 승인된 짧은 카드에만 적용한다. 기존 판독기에 최종 HTML을 그대로 보내고, 일반 상품 페이지에서 링크 미리보기 태그가 남는지 추가로 확인한다.

### 결과

WordPress 7.2, WooCommerce 11.4.1, WP-CLI 3.0.1, PHP 8.5.4에서 각각 별도 임시 상점으로 실행했다. 상품 변경과 카트는 동일한 입력을 사용했다.

| 관측 | 0.3.0 | 0.3.1 |
|---|---:|---:|
| 성공한 이력 발행 | 4/4 | 4/4 |
| 사전에 정한 잘못된 발행 거절 | 4/4 | 4/4 |
| 이력 있는 카드 판독 | 0/4 | 4/4 |
| 현재가만 있는 카드 판독 | 0/8 | 8/8 |
| 카드 전체 HTML 크기 | 1,340~1,524바이트 | 430~614바이트 |
| 주문 | 0 | 0 |

* 수정 버전은 12개 응답 각각에서 910바이트가 줄었다. HTML의 `<body>` 뒤 내용은 두 버전에서 모두 동일했다. 판독기에 전달하기 전에는 태그를 제거하거나 원본을 가공하지 않았다. 0.3.1의 일반 상품 페이지는 165,369바이트였고 미리보기용 Open Graph·상품·Twitter 메타 태그 16개를 모두 유지했다. 이력 스크립트는 없었다. 일반 페이지는 수정 버전에서만 추가로 관측했다.
* 첫 판 100,000원, 두 번째 판 100,001원, 세 번째 판 100,000원에서 각각 별도 Store API 카트의 상품·수량·배송 수단·합계를 확인했다. 0.3.1 첫 판과 세 번째 판만 로컬 에이전트에 넣으면 두 번째 판을 근거로 재진입을 판정했다. 세 번째 판의 카트 확인은 한 번만 성공했고 두 번째 확인과 이전 시리즈에서 새 시리즈를 읽는 시도는 거절됐다.
* 0.3.1에서 이전 판 번호 재사용, 사용자 계정이 지정된 발행, 공개 이력 비활성화, 이전 옵션을 새 시리즈로 덮어쓰기 모두 발행 함수가 0을 반환했다. 아래 래퍼가 이를 종료 코드 1로 바꿨다. 저장 옵션은 그대로였다. 운임을 바꾼 뒤 발행하기 전에는 이전 이력이 카드에 노출되지 않았다.
* 두 매장 모두 첫 활성화가 종료 코드 0인데 실제로는 `inactive`였다. 상태 확인 후 0.3.0에서는 관리자 지정으로 두 번째 활성화를 시도했고 0.3.1에서는 첫 명령 그대로 두 번째 시도를 했다. 둘 다 성공했다. 비활성화 후 재활성화는 모두 첫 시도에 성공했다. 초기 실패의 원인은 확정하지 못했다.

## 판매자용 로컬 재현 순서

이 절차는 판매자가 관리하는 일회용 비공개 매장에서만 사용한다. WP-CLI의 작업 디렉터리는 이 매장의 WordPress 루트다. `wp`는 설치된 WP-CLI이며 실측에서는 로컬 `wp-cli.phar`를 PHP로 실행한다. PHP CLI에서 우커머스가 이미 활성화되어 있어야 한다. 이 예시는 상품 10의 실제 SKU가 LOC01이고 국내 1개 주문에 부가세·추가 수수료·회원가·지역별 예외가 없는 경우에 해당한다. 예전 합계를 공개해도 되는 상품만 등록한다.

1. Tag 0.3.1 ZIP의 `offerwatch-tag` 디렉터리를 `wp-content/plugins/`에 압축 해제한다. 기존 버전이나 기존 설정을 덮어쓰지 않는다. 시험 시작 시 `date -u -d '+1 hour' +%s`로 만료 시각을 한 번만 구한다. 아래의 `0`은 구한 정수로 교체한다. PHP 안에서 요청마다 다시 계산하면 이전 판과 설정이 달라진다.
2. 로컬 매장 설정이 `WP_ENVIRONMENT_TYPE`을 `local`로 지정하고 있는지 확인한다. `wp-config.php`의 `wp-settings.php` 호출 앞에 다음 설정을 한 번만 둔다.

```php
define('OFFERWATCH_TAG', [
    'items' => [10 => 'LOC01'],
    'profile' => 'KR-single-no-extras-v1',
    'until' => 0,  // 발급한 고정 만료 시각으로 변경해야 활성화된다.
    'series' => 'ShopTrial',
    'history' => 'peaks',
]);
```

3. 활성화 후 버전과 상태를 확인한다.

```sh
wp plugin activate offerwatch-tag
wp plugin get offerwatch-tag --fields=status,version --format=json
```

`inactive`라면 위 두 명령을 한 번 더 실행한다. 버전 `0.3.1`과 상태 `active`를 확인한 후에만 첫 판을 발행한다. 발행에는 `--user`를 지정하지 않는다. 아래 코드는 반환값 0을 실패로 바꾼다. 실패하면 발행을 멈추고 기존 판과 적용된 변경부터 확인한다.

```sh
wp eval '$r=OfferWatch\Tag\publish_history(10,0); if (!$r) { WP_CLI::error("Publication refused"); } echo $r;'
wp option get offerwatch_local_history_10 --format=json
```

4. 첫 반환값은 1이다. 상품이나 배송 변경을 한 번 적용할 때마다 **마지막으로 성공한 판 번호**를 두 번째 인수에 넣는다. 한 번에 한 발행자만 실행하고 완료 후 다음 변경을 진행한다. 실험에서는 판매가 95,000원에 운임을 5,000원으로 시작했다. 다음 두 명령은 각각 운임이 5,001원으로 바뀐 직후와 5,000원으로 복원된 직후에 실행한다.

```sh
wp eval '$r=OfferWatch\Tag\publish_history(10,1); if (!$r) { WP_CLI::error("Publication refused"); } echo $r;'
wp eval '$r=OfferWatch\Tag\publish_history(10,2); if (!$r) { WP_CLI::error("Publication refused"); } echo $r;'
```

5. 각각 반환값 2와 3을 확인한다. 상품의 공개 고유주소에 `ow_card=1`을 붙인 주소를 쿠키와 인증 헤더 없이 불러온다. 이 매장의 경로는 `/?product=example-loc01&ow_card=1`이다. 마지막 HTML의 `ow-history`에서 `rev`는 3이고 `prior`에는 `[[2,100001]]`이 남아야 한다. 공개 카드에서 시리즈나 현재 금액이 맞지 않으면 알림을 보류한다.

## 공개 중단과 초기화

* 이력만 숨기려면 `OFFERWATCH_TAG`에서 `history`와 `series`를 뺀다. 공개 가격 카드와 저장된 옵션은 남는다. 비활성화로 저장된 정보까지 지워지지는 않는다.
* 시리즈가 달라졌거나 만료 시각을 바꿨거나 누락된 변경이 있으면 기존 판 번호를 이어 쓰지 않는다. 발행자를 멈추고 기존 비공개 실험 이력의 삭제를 결정한 경우에만 아래 절차를 쓴다. 이 명령은 상품 10의 이력을 지운다. 이미 다른 곳에서 저장한 카드나 복제본은 회수할 수 없다.
* `wp-config.php`에서 이전 시리즈와 구별되는 새 공개 별칭을 설정한다. 예를 들어 `series`를 `NextTrial`로, `history`를 `peaks`로 지정한다. 새 설정만으로 기존 옵션을 덮어쓸 수 없다. 해당 옵션이 남아 있는지 확인하고 폐기 가능한 실험 매장에서 다음을 실행한다.

```sh
wp plugin deactivate offerwatch-tag
wp option get offerwatch_local_history_10 --format=json
wp option delete offerwatch_local_history_10
wp eval 'echo wp_json_encode(get_option("offerwatch_local_history_10",null));'
wp plugin activate offerwatch-tag
wp plugin get offerwatch-tag --fields=status,version --format=json
wp eval '$r=OfferWatch\Tag\publish_history(10,0); if (!$r) { WP_CLI::error("Publication refused"); } echo $r;'
```

삭제 직후에는 `null`, 새 발행에서는 1을 확인한다. 에이전트도 새 시리즈를 승인한 뒤 새 기준점으로 감시를 시작한다. 이전 시리즈의 판 번호와 연결하지 않는다.

## 검산과 측정 한계

저장된 [검산 코드](../optional/lantern_peak_publish.py)와 [음성 대조 시험](../tests/test_lantern_peak_publish.py)은 네트워크나 WordPress 설치 없이 실행할 수 있다. 새로 측정하려면 두 ZIP 중 시험할 버전, [기존 격리 실행 환경](../optional/woo/runtime.py), 로컬 `artifacts/woo/wp-cli.phar`와 유닉스 소켓 사용 권한이 필요하다. 재측정 시에는 존재하지 않는 새 출력 경로를 사용한다.

```sh
python3 -B -m optional.lantern_peak_publish
python3 -B -m unittest tests.test_lantern_peak_publish
python3 -B -m optional.lantern_peak_publish --measure /tmp/publish-031-new.json
python3 -B -m optional.lantern_peak_publish --original --measure /tmp/publish-030-new.json
```

측정 중 WP-CLI에는 `--skip-packages --no-color`도 지정했다. 판매자 명령과 카트 확인은 한 번에 하나씩 실행했다. 판 번호 검사는 오래된 입력을 거절하는지 시험했다. 동시 쓰기 충돌을 막는다는 보장은 없다. 이 시험은 로컬 PHP가 WordPress의 응답 처리를 끝낸 뒤의 본문을 다룬다. 실제 웹 서버, 중간 캐시, 압축, 다른 테마와 확장 기능이 적용된 응답은 별도 검증해야 한다. 운영 환경에서 실시간 전달이나 모든 변경의 자동 수집 여부는 검증하지 않았다.
