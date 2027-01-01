# 예약 수량 할인 한 건을 관리자 CSV로 시험하기

이미 [Flycart 무료판](https://wordpress.org/plugins/woo-discount-rules/)을 쓰는 매장이라면 **WooCommerce → Discount Rules → Import/Export → Export**에서 시작한다. 2.6.18에서는 규칙을 일괄 내보낼 수 있다. 이 탭에서 CSV를 다시 가져오는 기능은 Pro에 속한다. 첫 시험에 WP-CLI 설치나 비서용 관리자 계정은 필요 없다.

## 판매자 기기에서 두 파일로 확인할 일

1. **상품 하나로 좁힌다.** 예를 들어 A 두 개만 10% 할인하고 B 한 개를 함께 담는다. [Flycart 안내](https://docs.flycart.org/en/articles/3807208-bulk-discounts-or-tiered-pricing)에 따르면 개별 상품 기준은 A를 두 개로 세고, 두 상품을 포함하는 필터 전체 기준은 세 개로 센다. 상품 ID와 SKU는 필요하면 [WooCommerce 상품 CSV](https://woocommerce.com/document/product-csv-importer-exporter/)로 대조한다. 수량 계산법, 중첩 할인, 회원·쿠폰 조건이 불분명하면 보류한다.
2. **예약 저장 직후와 수정 직후에 각각 내보낸다.** 원본은 판매자 기기에 둔다. 아직 공개하지 않은 일정, 관리자 ID, 쿠폰·조건 정보가 함께 들어간다. 매장과 범위, 추출 순서, 전체 규칙 수를 따로 확인한다. 파일명은 분 단위여서 두 번 내려받아도 같을 수 있다.
3. **승인한 일정만 비교한다.** 같은 매장의 규칙 ID로 연결하고 대상·수량·시각·활성 여부가 바뀌면 새 순번을 붙인다. 판매자가 같은 범위의 전체본임을 확인한 뒤에만 사라진 행을 철회로 처리한다. 일부 행만 떼어 냈거나 읽기 실패가 있으면 누락된 행의 상태는 미상이다. 기존 예약에 의한 표시는 보류한다.
4. **비서에는 재확인 시각만 맡긴다.** 예고해도 되는 대상과 수량에 한해 별칭·순번·시작과 만료 또는 철회를 전달한다. 예산과 알림 동의는 기기에 남긴다. 시작 때 새 비회원 카트로 총액을 확인하고 종료·철회 때 표시를 거둔다. 첫 시험은 실제 발송 없이 [동일 횟수로 정기 조회한 경우](catch-renew-rulefeed-plan.ko.md)와 비교한다.

## 내보내기 파일을 읽을 때의 함정

[공식 2.6.18 배포본](https://downloads.wordpress.org/plugin/woo-discount-rules.2.6.18.zip)의 코드를 확인했다. 아래 경로는 `v2/App` 기준이다. PHP에서 번역·인증용 보조 함수를 대체해 `Views/Admin/Tabs/ImportExport.php`를 렌더링하자 무료 설정에서는 Export만, Pro 설정에서는 두 버튼 모두 나왔다. 이 확인은 실제 관리자 로그인이나 Pro 가져오기 실행을 포함하지 않는다.

- `Controllers/ManageDiscount.php`의 `awdrExportCsv`는 고정 30열 머리글 뒤에 조회한 행을 원래 열 순서로 쓴다. 기본 구분자는 쉼표이고 큰따옴표와 역슬래시 설정도 변경할 수 있다. `filters`와 `bulk_adjustments` 등에는 JSON이 들어간다. 쉼표로 직접 나누지 말고 머리글·열 수·내부 형식을 검증한다.
- `Models/DBTable.php`의 관리자 전체 조회는 삭제되지 않은 규칙을 우선순위 순으로 반환한다. 미래·만료·비활성 규칙도 포함한다. 삭제된 규칙은 빠진다. `Controllers/Admin/WDRAjax.php`의 켜기·끄기는 `enabled`만 바꿀 수 있어 `modified_on`과 저장 이벤트만으로 변경을 판정할 수 없다.
- 시작과 종료는 양끝 초를 포함한다. [WordPress 시간 함수](https://developer.wordpress.org/reference/functions/current_time/)가 매장 시차를 더하므로 숫자를 그대로 UTC로 읽으면 안 된다. [서울 매장 실험](catch-renew-warmquote-schedule.ko.md)에서는 종료 다음 초가 첫 비적용 시각이었다. 관리자 입력은 분 단위로 표시된다. 고정 시차를 확인할 수 없는 구간은 별도 검산한다.

## 다른 방법이 더 나을 때

- **현재 가격만 필요할 때** [공개 수량표 실험](catch-renew-quotepulse-table.ko.md)에서는 완전하고 최신인 표로 16판의 합계와 예산 재진입 6건을 모두 맞혔다. 이 조건에서 현재 금액을 알기 위해 관리자 자료를 받을 이유는 없다. 표가 꺼져 있거나 다음 확인 전에 짧은 행사가 끝날 때 일정의 가치가 생긴다.
- **수정이 잦을 때** 수동 파일은 두 추출 사이의 변경을 놓친다. 운영자가 [WP-CLI로 PHP를 실행](https://developer.wordpress.org/cli/commands/eval-file/)할 수 있다면 전체 상태를 주기적으로 대조한다. 단, `exportRuleByName('all')`도 비관리자 분기에서는 현재 활성 규칙만 조회하므로 미래 예약 한 건이 실제로 포함되는지 먼저 확인한다.
- **자동 통지를 검토할 때** [WooCommerce 웹훅](https://woocommerce.com/document/webhooks/)의 Action 설정에는 [주제 검증](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/wc-webhook-functions.php#L118-L182)이 적용된다. 11.4.1의 해당 함수를 기본 필터로 로컬 실행하니 `woocommerce_add_to_cart`는 허용했고 Flycart의 `advanced_woo_discount_rules_after_save_rule`과 `advanced_woo_discount_rules_after_delete_rule`은 거부했다. 전송 시험은 하지 않았다. 별도 연동을 만들더라도 [예약 시각 실험](catch-renew-warmquote-schedule.ko.md)에서 시작·종료 때 저장 신호가 없었으므로 시간에 맞춘 재확인이 필요하다.
