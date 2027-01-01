# OfferWatch Swift · 한 상품의 배송 포함 할인 확인

**테스트용 매장과 별도 승인 폴더만 사용하세요.** 이 실습은 비회원 장바구니를 새로 만들고 한국 배송지의 국가·우편번호를 설정한 뒤 단순상품 한 개를 담습니다. 매장 세션이나 장바구니가 남을 수 있습니다. 주문, 결제, 고객 로그인, 실제 메시지 전송은 하지 않습니다.

## 먼저 오프라인 예제 실행하기

```sh
python3 -I -B OfferWatch-Swift.zip demo
```

모의 상품과 카트 응답만 사용합니다. 약 2초 안에 정가 확인, 정정 수신, 10만 원 후보 한 번, 중복 확인 종료 순으로 표시합니다. 응답 번호도 모의 입력입니다. 실제 매장 지원 여부는 따로 확인해야 합니다.

## 매장과 사용자 승인

직접 통제하는 HTTPS 시험 매장에 ZIP의 offerwatch-agenda 폴더를 플러그인으로 설치하고 상품 11의 할인 증거를 제공하도록 설정합니다. local 환경에서 wp-config.php에 `define('OFFERWATCH_AGENDA', [11]);`을 지정합니다. 새 카트 발급, Store API 일괄 요청, 두 내부 경로의 Cart-Token 처리와 할인 증거 제공을 검증한 곳에서만 사용합니다. 원화 정수 가격, 배송국 KR과 우편번호 04524, 단순상품 한 개, 세금 및 쿠폰 없음 조건입니다.

사용자가 상품과 가격 상한, 공개 조회 2회, 매장 정정 반영, 비회원 카트 1회, 주소 갱신과 상품 추가를 한 요청으로 전송하는 것에 모두 동의했을 때만 등록합니다. 기존 Native 승인 폴더를 재사용하지 않습니다. 프로그램에서 `swift.begin` 호출은 이 동의를 이미 확인했다는 뜻입니다.

아래 grant.json의 주소는 설명용입니다. 직접 통제하는 시험 매장 주소, 실제 상품 및 만료 시각으로 바꿉니다. until은 다음 확인과 검증 여유를 포함하여 지금부터 30일 안의 Unix 초입니다.

```json
{"origin":"https://offerwatch.invalid","item":[11,"LEAD-B",100000],"shipping":2500,"budget":1,"reads":2,"interval":1,"cadence":40,"until":1956619000}
```

```sh
python3 -I -B OfferWatch-Swift.zip begin trial --guest-cart --recheck --updates --batch --moves 4 < grant.json
python3 -I -B OfferWatch-Swift.zip tick trial
python3 -I -B OfferWatch-Swift.zip notice trial < filtered.json
python3 -I -B OfferWatch-Swift.zip pending trial
python3 -I -B OfferWatch-Swift.zip tick trial
python3 -I -B OfferWatch-Swift.zip stop trial
```

신뢰하는 호스트가 최초 tick 이후 반환된 next에 맞춰 다음 tick을 호출합니다. next와 hide_by는 Unix 밀리초이며 next가 null이면 종료합니다. notice는 검증된 로컬 입력에만 사용합니다. 매장 전용 검증기가 서명, 출처, 상품과 시각을 확인한 뒤 `tools.nativewatch.receive`의 반환값만 전달하세요. 매장과 사용자가 미래 일정 제공에 함께 동의했을 때만 검증기의 disclose와 등록 옵션 --schedule을 켭니다. 표시 직전에 동의와 기한을 다시 확인하고 기한 안에 닫습니다. 중지하면 표시도 정리하세요.

## 일괄 요청의 한계

공개 상품에서 새로운 할인과 예상 상한을 확인한 뒤에만 비회원 카트 예산을 먼저 차감합니다. 빈 카트를 GET으로 확인하고, 그 카트의 토큰으로 `/wp-json/wc/store/v1/batch`에 주소 갱신과 상품 추가를 순서대로 제출합니다. 응답 207과 내부 200·201, 주소, 상품, 배송비와 총액, 시간 증거를 검증합니다. 두 요청은 각각 실행될 수 있습니다. 중간 실패나 전송 중 철회가 이미 접수된 변경을 취소하지 않습니다. 상태가 불명확하거나 일부만 성공하면 알리지 않고 예산을 복구하지 않습니다. 같은 요청을 자동으로 다시 보내거나 개별 쓰기로 재시도하지 마세요.
