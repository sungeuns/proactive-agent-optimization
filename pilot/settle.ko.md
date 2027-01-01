# 편집 중인 포장비를 확인하는 로컬 실습

기존 상품 목록에서 판매자가 포장비를 바꾸고 있는지 읽고 다음 카트 요청을 잠시 미룹니다. 최종 금액과 순위는 비회원 카트로 확인합니다. 새 웹훅·회원 가입·주문이 없습니다. Linux와 Python 3.12 이상을 사용합니다.

## 매장 없이 시작하기

```sh
python3 -I -B OfferWatch-Settle.zip demo
```

750ms에 A 포장비가 올라 한도 10만원 안의 1순위가 B로 바뀝니다. 첫 표는 판매자가 여유 있게 예상한 경우, 두 번째는 너무 짧게 잡은 경우입니다. 결과의 sku는 기기에 넘긴 후보입니다. 이 명령은 화면을 띄우거나 외부에 연결하지 않습니다. plain은 바로 조회하고 html은 고정 한글 문장, data는 숫자 필드를 읽습니다. 기본값 guard는 data에 최종 편집 확인을 더합니다. 예상이 틀리면 기회를 놓칠 수 있습니다.

## 시험 판매자

압축 안 [기기 연결 절차](handoff.ko.md)와 [시험 매장](packing.ko.md)을 따릅니다. 임시 매장의 Next, Sprint, Select에 offerwatch-settle 폴더를 더합니다. WordPress 환경은 local, 한국 원화·한 개·고정 배송비와 상품별 비회원 포장비입니다. OFFERWATCH_PACKING과 같은 공개 상품 그룹 전체를 조회하는 경우만 지원합니다. 주문이나 실사용 고객 세션에 연결하지 마세요.

wp-config.php에서 `define( 'OFFERWATCH_SETTLE', 'guard' );`를 설정합니다. 편집 도구와의 연결은 매장별로 필요합니다. 다음 예시는 독립 시험 매장에서 하나의 예약 변경이 진행 중일 때의 **모의** 공급자입니다.

```php
add_filter( 'offerwatch_settle_snapshot', static function ( $value, $ids ) {
    // 별도 테스트 프로세스가 저장 전후 원자적으로 교체한 파일. 웹 공개 경로 밖에 둡니다.
    $raw = @file_get_contents( '/path/to/local-trial/pending.json' );
    return false === $raw ? null : json_decode( $raw, true, 3, JSON_THROW_ON_ERROR );
}, 10, 2 );
```

처음에 편집이 없다면 `{"_rev":1}`로 시작합니다. 상품 10의 편집 전에 `{"_rev":2,"10":1900000000800}`처럼 예상 종료 Unix 밀리초를 적고 실제 저장이 끝나면 `{"_rev":3}`으로 바꿉니다. 양의 정수 _rev는 매장 내부 변경 번호입니다. 시작·저장·취소마다 증가시키며 재사용하지 않습니다. 매장 전체의 최신 번호와 해당 상품 그룹의 편집 목록을 한 번에 읽고 씁니다. 위 숫자는 예시입니다. 동일 상품 동시 편집은 마지막 작업까지 표시를 유지합니다. 실제 저장보다 먼저 지우지 마세요. 저장 실패 시 불확실하면 공급자는 null을 반환합니다. 한 요청의 오래된 옵션 캐시에서 읽지 마세요. 이 정보는 공개됩니다. 고객 정보·개인 가격·우선순위를 담지 마세요.

- 목록 extensions의 offerwatch-settle.wait_ms는 양의 정수입니다. 진행 중인 상품에만 붙습니다. 1501은 1,500ms 초과로 이번 시도를 보류합니다. 이미 예정을 넘겼으면 1로 표시합니다. 날짜와 시각을 클라이언트로 보내지 않습니다.
- 최종 GET의 같은 이름 아래 clear는 Select가 확인된 응답에서 편집 상태를 처리 전후 두 번 읽어 둘 다 편집이 없고 변경 번호가 같아야 참입니다. 번호 자체는 공개하지 않습니다. 변경 번호를 잘못 재사용한 편집, 누락된 편집, 응답 이후 변경까지 보증하지 않습니다. 편집 공급자가 꺼졌거나 마지막 필드가 없으면 guard는 표시하지 않습니다.
- 대조 실험용 html과 data는 같은 이름의 판매자 모드와 함께 씁니다. html은 price_html에 붙은 고정 문장만 읽습니다. plain은 안내를 무시합니다. 이 셋은 최종 편집 확인을 생략합니다.

## 기기 개발자

docs/next.ko.html의 후보에서 만든 시험용 동의 파일을 사용합니다. 판매자는 정렬된 상품 번호, 시험 주소, 선택한 상품을 알 수 있습니다. 기기와 판매자 사이에서 HTTP 요청은 최대 5개입니다.

```sh
python3 -I -B OfferWatch-Settle.zip begin watch --share-list --guest-cart < bouquet-watch.json
python3 -I -B OfferWatch-Settle.zip pending watch
python3 -I -B OfferWatch-Settle.zip tick watch
python3 -I -B OfferWatch-Settle.zip stop watch
```

로컬 기기 앱이 반환된 next에 tick을 호출해 [기기 승인 계약](handoff.ko.md)을 구현합니다. 주소 설정 직전에만 첫 승인을 묻습니다. 목록 수신부터 가장 긴 예상까지의 나머지 시간 동안 취소를 확인합니다. 1,500ms보다 길면 포기합니다. 동의 취소 시 stop과 기기에서 화면 닫기를 모두 실행합니다. 승인 후 대기 중 기기 상태가 바뀔 수 있어 두 번째 승인이 필요합니다. 오류·중단·보류 시 표시하지 않으며, 지연되거나 오래된 결과로 화면을 갱신하지 않습니다. 단일 카트 기회는 복구되지 않습니다. 시험은 재고를 예약하지 않습니다.
