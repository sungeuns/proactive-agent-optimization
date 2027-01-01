# OfferWatch 관찰자 실습

**첫 실습**　docs/launch.ko.html에서 예시로 먼저 시험하세요. Google 상품 파일 검사는 브라우저에서 끝납니다. 에이전트는 `python3 -I -B OfferWatch-Launch.zip demo`로 일정을 비교할 수 있습니다. 사용법은 pilot/launch.ko.md에 있습니다.

**공지를 한 번 읽어 여러 등록 확인하기**　docs/dispatch.ko.html에서 상품 수와 공유 범위를 바꿔 보세요. Node.js 24에서 `node tools/dispatch_demo.cjs`를 실행하고 pilot/dispatch.ko.md에서 판매자와 에이전트의 연결을 확인하세요.

**배송비 변경 신호**　docs/switch.ko.html에서 행사 마감과 매장 배송 등급 변경을 확인하세요. 연동 안내는 pilot/switch.ko.md에 있습니다.

**지역별 배송 실습**　docs/zone.ko.html에서 매장 파일 두 개를 점검하고 관심 상품 한 개와 두 개를 비교하세요. 연동 예시는 pilot/zone.ko.md에 있습니다.

**배송비 변경 비교**　docs/fare.ko.html에서 마감 전에 놓치는 상품을 찾아보세요. 판매자와 에이전트 실습은 pilot/fare.ko.md에 있습니다.

**할인 마감 실험**　docs/fold.ko.html에서 공지 길이와 누락에 따른 화면 차이를 확인하세요. Node.js 24 실습과 연동 예제는 pilot/fold.ko.md에 있습니다.

**25개 동시 할인 실습**　docs/tray-display.ko.html을 열어 1초 동안 보인 금액을 확인하세요. 통신량과 응답 손실은 docs/tray.ko.html에서 비교합니다. Node.js 24로 직접 실행하는 방법은 pilot/tray.ko.md에 있습니다.

**첫 확인을 놓쳤다면**　docs/refill.ko.html에서 구독 방식과 실패 조건을 바꿔 보세요. Node.js 24에서는 `node tools/refill_demo.cjs --allow-local`로 로컬 카트 기록을 재생하세요. 설정은 pilot/refill.ko.md에 있습니다.

**다시 연결되는 에이전트**　`node tools/rejoin_serve.cjs demo 4782 --allow-local`로 실습용 서버를 시작하고 표시된 주소를 여세요. 같은 기기의 다른 사용자도 예시 상품 공지를 읽을 수 있습니다. 설정과 중지 방법은 pilot/rejoin.ko.md에 있습니다.

**배송비를 매장에서 직접 읽으려면**　docs/aisle.ko.html의 ‘매장 연결’에서 WooCommerce 설정을 매번 읽는 방식을 고르세요. 지원 조건과 명령은 pilot/meter.ko.md에 있습니다.

**가격표를 자동으로 쌓으려면**　docs/aisle.ko.html의 ‘매장 연결’에서 예시를 열어 보세요. WooCommerce 공개 단품을 읽는 방법은 pilot/bounds.ko.md에 있습니다.

**배송비가 달라진다면**　docs/aisle.ko.html의 ‘배송비 포함’에서 가격 조건을 바꿔 보세요. node tools/frontier_agent.cjs demo로 첫 신호 유실과 복구를 확인하세요. 등록 시점이 다른 기기는 pilot/frontier-groups.ko.md에 예제가 있습니다.

**정상가와 할인 상품이 함께 있다면**　docs/aisle.ko.html의 ‘상품 피드’에서 최초 예고를 만드세요. 에이전트는 python3 -I -B tools/mixed_agent.py demo로 복원을 확인하세요. 자세한 방법은 pilot/mixed-python.ko.md에 있습니다.

**메시지가 하루 늦을 때**　docs/aisle.ko.html의 ‘예약 확인’에서 배송비 인하와 기기 중단을 비교하세요. 에이전트 설정은 pilot/aisle.ko.md에 있습니다.

**첫 가격 변동을 놓쳤다면**　docs/aisle.ko.html의 ‘가격 변동 알림’에서 배송 조건 변경을 시험하고 node tools/carry_agent.cjs demo로 재시작을 확인하세요.

**확인 횟수가 제한되면**　docs/aisle.ko.html의 ‘할인 일정’에서 예고 변경을 시험합니다. 에이전트는 node tools/mend_agent.cjs demo로 정정 후 남은 조회를 확인하세요.

**현재가만 있다면**　docs/aisle.ko.html에서 Shopify 상품 CSV 한 장으로 실습하세요. ZIP을 풀어 관심 상품을 읽는 방법은 pilot/aisle.ko.md에 있습니다.

**어제 배송비가 비쌌다면**　docs/twin.ko.html에서 ‘배송비가 비싸서 보류한 뒤 다시 확인’을 보세요. pilot/twin.ko.md에서 가격 파일 일부만 받아도 되는 기기와 전체가 필요한 기기를 비교합니다.

**어제 할인을 놓쳤다면**　docs/twin.ko.html에서 ‘하루 늦게 봐도 할인을 찾을 수 있을까요?’를 여세요. `node tools/pricewindow_agent.cjs demo`로 예제 크기를 비교하세요. 매장 CSV 세 장과 개인 에이전트 연결은 pilot/twin.ko.md에 있습니다.

**원본이 늦으면**　docs/twin.ko.html의 ‘원본이 아직 도착하지 않았다면’에서 깨어난 시각과 원본 도착을 바꿔 보세요. `node tools/clearwin_agent.cjs demo`로 매장 파일을 비교할 수 있습니다. 실제 파일 검사와 재시작은 pilot/twin.ko.md에 있습니다.

**지역마다 배송비가 다르면**　docs/twin.ko.html에서 ‘배송비가 달라지면 최저가 쿠폰도 바뀔까요?’를 여세요. `node tools/splitfare_agent.cjs demo`로 두 쿠폰을 모두 쓸 수 없을 때 승인한 원본에서 찾는 과정을 확인합니다.

**여러 쿠폰이 겹친다면**　docs/twin.ko.html에서 ‘쿠폰이 겹치면 언제 다시 확인할까요?’를 여세요. `node tools/relaytime_agent.cjs demo`로 세 기기의 확인 시각, 사용 불가 쿠폰 한 장과 철회를 대조합니다.

**쿠폰을 내보내기 전에**　docs/twin.ko.html에서 ‘쿠폰을 쓰면 오히려 더 비싸질까요?’를 여세요. 무료 배송을 잃는 상품과 기준을 낮출 때 새로 영향을 받는 상품을 확인합니다. `node tools/twin_agent.cjs voucher`는 쿠폰 변경과 철회를 대조합니다.

**배송 조건이 바뀌었다면**　docs/twin.ko.html에서 ‘판매자용 배송비 파일 만들기’ 또는 ‘배송 조건 예시 바로 계산’을 여세요. `node tools/twin_agent.cjs postage`는 무료 배송이 시작된 뒤 같은 가격에서 후보가 바뀌는 과정을 확인합니다.

**Shopify 상품 가격이 내렸다면**　docs/twin.ko.html에서 상품 CSV 두 장을 비교하세요. 파일 없이도 예시와 하루 조회 한도 실험을 진행할 수 있습니다. ‘내가 요청한 옵션만 다시 확인’의 예시 3건을 계산하세요. 에이전트는 `node tools/twin_agent.cjs personal`로 1원 차이까지 확인합니다. 기본 실습은 `node tools/twin_agent.cjs demo`입니다. Google 상품 파일의 마감 순서와 카트가 다른 경우는 `node tools/twin_agent.cjs deadlines`로 시험합니다. 자세한 설명은 pilot/twin.ko.md에서 확인하세요.

**감시를 시작한 뒤 생긴 할인**　docs/shift.ko.html에서 ‘새로 등록한 뒤 연기’를 열고 1차와 2차를 바꿔 보세요. `python3 -I -B OfferWatch-Shift.zip demo`로 같은 상품을 기다리는 모의 에이전트를 실행합니다. 매장 설정은 pilot/shift.ko.md에 있습니다.

**상품 설명과 할인 알림 구분**　docs/nativewatch.ko.html에서 첫 변경에 반응한 경우와 현재 할인만 고른 경우를 비교합니다. `python3 -I -B OfferWatch-Native.zip demo`로 모의 서명 검증과 중복 차단을 시험합니다. 연결 절차는 pilot/nativewatch.ko.md에 있습니다.

**카트 확인 직후 가격 변경**　docs/swift.ko.html의 ‘확인 뒤 가격이 바뀌면’ 항목에서 배송비가 오르는 경우와 같은 가격을 다시 저장하는 경우를 비교하세요. 후속 표시 제어는 시험 기록으로만 체험하며 소형 ZIP은 카트 후보까지만 만듭니다.

**저장부터 화면 표시까지**　docs/wire.ko.html에서 여섯 방식의 결과를 비교하세요. OfferWatch-Wire.zip은 시험용 WooCommerce 가격 진단 도구입니다. 설정과 결과 읽는 법은 pilot/wire.ko.md에 있습니다. 이어서 docs/swift.ko.html에서 배송지 설정과 상품 추가를 한 번에 보냈을 때 마감 전에 표시됐는지 비교하세요. 오프라인 실행법은 pilot/swift.ko.md에 있습니다.

**카트 확인 도중 포장비가 바뀔 때**　docs/settle.ko.html에서 ‘저장이 느릴 때’와 ‘예고가 없을 때’를 비교하세요. `python3 -I -B OfferWatch-Settle.zip demo`는 오프라인 예제입니다. 실습 설정은 pilot/settle.ko.md에 있습니다. 별도 OfferWatch-Settle-Extras.zip과 pilot/settle-device.ko.md에 마감과 매장 캐시 보완 예제를 담았습니다.

**포장비가 바뀌는 매장**　docs/notice.ko.html에서 ‘남은 시간에 맞춰 36건’을 선택하고 ‘두 신호 유실과 늦은 저장’을 열어 보세요. 아래 계산기에서 상품별 전달과 하루 묶음을 바꿀 수 있습니다. `python3 -I -B OfferWatch-Notice.zip demo`로 30개 모의 조합을 재현합니다. pilot/notice.ko.md에 연결 예제가 있습니다.

**표시 직전 조건 확인**　docs/handoff.ko.html에서 ‘놓친 변경 보기’를 누른 뒤, ‘준비 후 인상·품절’로 비교하세요. Linux와 Python 3.12 이상에서 `python3 -I -B OfferWatch-Handoff.zip demo`를 실행하면 포장비 면제 사례를 실습할 수 있습니다. 기기 연결은 pilot/handoff.ko.md에 있습니다.

**재고 한 개를 여러 곳에서 기다릴 때**　docs/scarcity.ko.html에서 ‘24번째부터 가능’을 누르세요. pilot/scarcity.ko.md와 tools/scarcity.py로 매장 한 곳이 알림 횟수를 관리하는 과정을 재현할 수 있습니다.

**기기별 전송량 확인**　docs/next.ko.html의 ‘포장비’에서 ‘새 기능을 요청한 기기에만 보내면 얼마나 절약될까요?’를 열어 보세요. 파일에 담긴 두 실습판은 모두 Sprint를 포함합니다. OfferWatch-Packing.zip에서 Select와 Packing 중 하나를 선택하고 화면에서 같은 이름으로 명령을 맞춥니다.

**담기 직전 다시 선택**　docs/next.ko.html의 ‘포장비’에서 A의 포장비 면제를 목록 조회 뒤와 B를 담은 뒤로 바꿔 보세요. OfferWatch-Packing.zip과 pilot/packing.ko.md에서 같은 실습을 준비할 수 있습니다. 후보는 한 매장에 10개까지입니다.

**후보 세 개 중 하나만 알리기**　docs/next.ko.html의 ‘후보’에서 ‘카트에만 보이는 포장비’를 선택해 보세요. 설정 파일을 만들거나 OfferWatch-Bouquet.zip의 demo로 연습할 수 있습니다. 매장 연결과 권한은 pilot/bouquet.ko.md에서 확인하세요.

**선호 시각과 마감이 겹칠 때**　docs/next.ko.html의 ‘마감’에서 단축 소식을 놓친 경우와 공개 조회 뒤 바뀐 경우를 비교하세요. 아래 계산기에서 조기 확인을 끄고 켜 보세요. OfferWatch-Evening.zip의 demo는 매장 없이 실행할 수 있습니다. 매장 설정은 pilot/evening.ko.md에 있습니다.

**예약을 앞당겼을 때**　docs/next.ko.html의 ‘수정’에서 조회 기회를 하나만 남기고 ‘원래 시각으로 다시 연기’와 ‘10초에 수정’을 비교하세요. 수정 신호를 제때 받는 조건과 비용을 살펴보고 OfferWatch-Retime.zip과 pilot/retime.ko.md에서 실행 방법을 확인하세요.

**매장 예약 시간에 맞춰 확인하기**　docs/next.ko.html의 ‘예약’에서 늦은 작업과 앞당긴 행사를 번갈아 확인하세요. 15분 안에 발견하는 경우와 한 주 동안 한 번 발견하는 경우에 어떤 방법이 유리한지 비교할 수 있습니다. OfferWatch-Agenda.zip의 demo는 인터넷 없이 실행합니다. 로컬 시험 매장 연결은 pilot/agenda.ko.md에 설명했습니다.

**첫 기회를 놓친 뒤 복귀**　docs/next.ko.html의 ‘첫 회차’에서 앞선 행사가 100,001원일 때와 100,000원일 때를 비교하세요. 사용자가 첫 회차 자체를 원했는지, 처음 예산에 든 회차를 원했는지 바꿔 봅니다. OfferWatch-Ledger.zip의 demo는 인터넷 없이 실행합니다. 설치 방법과 한계는 pilot/ledger.ko.md에 있습니다.

**관심 저장 뒤 새로 열린 할인**　docs/next.ko.html에서 정상가 공지 유실과 조회 한 번을 선택하세요. OfferWatch-Next.zip의 demo는 인터넷 없이 동작합니다. 매장 플러그인과 승인·철회 절차는 pilot/next.ko.md에서 확인할 수 있습니다.

**연장과 새 할인 구분**　docs/stream.ko.html에서 ‘행사 구분’을 여세요. 첫 행사 연장과 두 번째 행사 조기 종료를 번갈아 보고 인정 기준을 바꿔 보세요. OfferWatch-Cutoff.zip의 demo는 인터넷 없이 실행합니다. pilot/cutoff.ko.md에 표시 기한과 철회 방법이 있습니다.

**마감 직전 배송료 재계산**　docs/stream.ko.html에서 ‘카트 재확인’을 열어 5초 지연과 준비 비용을 바꿔 봅니다. OfferWatch-Sprint.zip의 demo는 인터넷 없이 실행합니다. 개인별 확인을 원할 때는 pilot/sprint.ko.md에 따라 로컬 시험 매장에서만 진행하세요.

**한 공지로 여러 감시 처리**　docs/stream.ko.html에서 HTML에 합계를 한 줄 더했을 때의 알림과 판매자의 발송 비용을 비교합니다. OfferWatch-Stream.zip의 demo는 네 가지 규모를 계산합니다. pilot/stream.ko.md에서 신뢰하는 운영자 한 곳이 두 감시를 등록하고 중단하는 실습을 확인하세요.

**공지 유실 재현**　docs/bell.ko.html의 저장 확인에서 공지와 회신이 따로 사라질 때 알림 화면과 메시지 비용을 비교합니다. OfferWatch-Ack.zip의 demo는 인터넷 없이 동작합니다. pilot/ack.ko.md에서 내 컴퓨터로 공지 한 건을 연결하고 중단하는 방법을 확인하세요.

**짧은 면제 확인**　docs/bell.ko.html에서 신호 내용과 방문 시각별로 할인 마감까지 남은 시간을 비교합니다. OfferWatch-Bell.zip의 demo는 인터넷 없이 실행합니다. 두 번째 알림까지 허용한 경우에 첫 면제 종료 신호를 놓치면 어떻게 되는지도 확인하세요. 시험용 카트 연결과 중단은 pilot/bell.ko.md를 참조하세요.

**자동으로 합계 표시**　docs/lead.ko.html에서 ‘자동 게시’를 열어 비회원 장바구니를 확인하는 방식과 요청 수를 비교합니다. OfferWatch-Counter.zip 안에는 Linux용 확인 프로그램과 로컬 WooCommerce 시험 매장용 플러그인이 있습니다. 개인 고객 정보는 필요하지 않습니다. 실제 카트가 생기는 명령은 허가된 매장에서만 사용하세요. 사용 범위와 중단 방법은 pilot/counter.ko.md를 참조하세요.

**가격표가 늦을 때**　docs/lead.ko.html에서 ‘우리 매장 대조’로 이동하세요. ‘늦은 게시 예시’와 ‘예산 소진 예시’를 바꾸거나 같은 조건의 공개액과 실제 확인액을 붙여 넣습니다. 알림 후보가 잡힌 줄과 쓴 장바구니 수를 비교하고, 아래 게시 지연 계산을 열어 확인 시간을 바꿔 보세요. 실제 화면 표시는 ‘자동 확인’의 ‘추가 확인 시험’에서 볼 수 있습니다.

**할인 시각을 모르는 에이전트**　docs/lead.ko.html에서 ‘자동 확인’을 열고 ‘지연 시험’으로 바꿔 보세요. Python 3.12 이상을 지원하는 Linux에서 `python3 -I -B OfferWatch-Clock.zip demo`로 판매자 문장과 승인 예시를 확인할 수 있습니다. 허가된 WooCommerce 시험 매장에서만 사용하는 네트워크 명령은 pilot/store-clock.ko.md에 있습니다.

**같은 가격의 두 번째 할인**　docs/lead.ko.html의 ‘두 번째 할인’에서 승인 횟수와 가격표 갱신 방식을 바꿔 보세요. Linux에서 `python3 -I -B OfferWatch-Revisit.zip demo`를 실행하면 외부 접속 없이 중복 방지와 재알림을 비교합니다. 연결 방법은 pilot/revisit.ko.md에 있습니다.

**설치 없이 가격표 만들기**　docs/lead.ko.html에서 상품가 1원 인하와 무료 배송 조건을 비교하세요. ‘알림 실험’에서 100종을 모두 승인한 경우와 20종만 승인한 경우를 번갈아 보세요. 판매자용 CSV와 개인 기기에서 먼저 읽는 방법은 pilot/lead.ko.md에 있습니다.

**변경 신호 비교**　docs/pin.ko.html에서 ‘변경 신호 비교’를 누르세요. 16가지 조건에서 매장 요청과 기기 수신량을 비교할 수 있습니다. ‘기록 누락 · 3분 할인’을 선택하고 할인 유지 시간에 따라 종료 60초 전에 확인할 기회가 어떻게 달라지는지 살펴보세요.

**매장 한 곳에 여러 사람이 모일 때**　docs/pin.ko.html의 판매자용 계산기에서 참여자 수와 마지막 할인 상품 수를 바꿔 보세요. 직접 확인과 가격표 우선의 비용을 비교합니다. 시험 매장의 공개 가격표 세 가지를 만드는 방법은 pilot/pin.ko.md에 있습니다.

**설치 없이 배송료 실험**　docs/pin.ko.html에서 배송 포함 한도를 움직여 보세요. 판매자용 확인 방법을 펼치고 포장비 변경 전후의 두 지역을 비교하세요. 판매자용 ZIP은 임시 로컬 매장 전용입니다. pilot/pin.ko.md에서 별도 시험 장바구니 대조와 브라우저 설정 순서를 확인하세요.

**상품 주소로 시작**　docs/pin.ko.html은 매장 한 곳 전용 브라우저 확장 ZIP을 오프라인에서 만듭니다. 직접 설치하고 승인하면 실제 공개 상품가를 조회합니다. 반복 조회를 허용한 시험 매장과 별도 프로필에서만 사용하세요. 설치와 삭제는 pilot/pin.ko.md를 참고하세요.

**에이전트용 빠른 시작**　docs/activation.ko.html을 열면 예약 정보가 있을 때 조회 시각을 계산하고, 일정이 없을 때는 승인된 상품 ID를 묶어 조회할 수 있습니다. 주소를 만들 때 사용자의 가격 한도는 기기에 남깁니다.

**판매자용 빠른 시작**　docs/return.ko.html을 열어 상품 하나의 할인 공지를 만들고, 저장 뒤 문장과 HTML이 그대로 읽히는지 확인해 보세요. pilot/return.ko.md에는 에이전트에서 복원하는 방법이 있습니다. 행사 번호 없이 가격과 마감만 적으려면 docs/offer-line.ko.html을 쓰세요.

압축을 풀고 OfferWatch-Pilot 폴더에서 시작하세요. 전체 소스에서도 같은 도구를 쓸 수 있습니다. 가상 매장과 화면에서 실습하며 실제 고객, 실제 주문과 발송은 사용하지 않습니다. 운영자가 보관할 자료입니다. 참여자에게 전체 폴더를 전달하지 마세요.

## 매장이 마감을 바꿨을 때

docs/window.ko.html에서 같은 할인 연장과 취소 후 재등록을 번갈아 고르세요. pilot/window.ko.md에서는 한 번의 승인으로 새 행사에 넘어가지 않는지 확인합니다.

## 알림을 받고 구매할 시간이 부족할 때

docs/mobile.ko.html에서 마감과 필요한 여유를 지정하세요. pilot/mobile.ko.md를 따라 에이전트에서 같은 시각을 계산할 수 있습니다. 실제 감시나 알림은 예약하지 않습니다.

## 브라우저가 꺼져 있을 때

docs/closed.ko.html을 열어 배송비 기준만 달라진 두 행사를 비교하세요. pilot/closed.ko.md를 따라 OfferWatch-Companion.zip으로 화면 표본을 다시 집계하거나 모의 배송 조건을 바꿀 수 있습니다.

## 브라우저를 다시 열어 보는 실습

docs/browser.ko.html을 열고 두 번째 할인만 유효한 상황을 고르세요. 판매자 표가 오래됐을 때 마지막 조회를 남겨 두는 효과를 확인할 수 있습니다. 실습용 모의 알림을 직접 실행하려면 pilot/browser.ko.md를 참고하세요.

## 배송 조건이 바뀌었을 때

docs/mqtt.ko.html에서 배송 조건별 개인 확인 표를 여세요. 무료 배송을 받는 사람을 2명에서 32명으로 변경한 예를 선택하면, 오래된 표를 믿을 때 놓치는 인원과 재확인 비용을 함께 볼 수 있습니다.

## 같은 상품을 여러 에이전트가 지켜볼 때

docs/mqtt.ko.html에서 개별 구독과 한 기기에서 나누는 방법의 비용을 바꿔 보세요. pilot/mqtt.ko.md에는 발행 실패와 중복 처리를 연습하는 방법이 있습니다. 전체 폴더에서는 `python3 -B -m tools.mqtt_demo`를 실행하세요.

## 다음 행사도 같은 주소에서 받으려면

docs/subscribe.ko.html에서 구독 주소를 준비하고 마지막 조회 뒤에 시작하는 사례를 살펴보세요. pilot/subscribe.ko.md의 순서대로 `python3 -B -m tools.sub_demo`를 실행하면 컴퓨터 안에서만 등록, 변경 수신과 해지를 연습할 수 있습니다.

## 이미 발행한 쿠폰을 재사용할 때

docs/promotions.ko.html을 열고 배송 조건이 바뀐 쿠폰과 비교 방법을 선택하세요. pilot/promotions.ko.md에 오프라인 변환과 승인 확인 절차가 있습니다. 전체 폴더에서 `python3 -B -m tools.promo_replay`로 예시를 실행할 수 있습니다.

## 상품 가격이 그대로인 쿠폰 행사

docs/perks.ko.html에서 할인 후 배송비와 허용 코드를 바꿔 보세요. pilot/perks.ko.md에서 공개 조건을 저장하고 개인 기기에서 장바구니 후보를 고르는 과정을 실습합니다.

## 이미 보낸 쿠폰을 고칠 때

docs/perks.ko.html의 발송 후 변경에서 전달 순서와 공개 페이지 지연을 바꿔 보세요. pilot/resend.ko.md에서 이전 공지 수정과 기기 재시작 후 최신판 선택을 실습합니다.

## 중간 공지가 빠진 경우

docs/catchup.ko.html에서 재입고와 초기 동기화 비용을 비교합니다. pilot/option-updates.ko.md는 WooCommerce 기본 응답을 대조하고 마지막 메일 한 통으로 누락을 복구하는 실습입니다.

## 승인한 여러 크기 중 한 번만 알릴 때

docs/variants.ko.html에서 옵션 가격·재고·무료 배송 기준을 바꾸고 공개 파일을 저장합니다. pilot/variants.ko.md에서 기기의 승인 목록과 결제액을 대조합니다.

## 할인 상품을 한 통에 담을 때

docs/digest.ko.html에서 공개 가격표를 비교하고 간단한 표를 저장하세요. pilot/digest.ko.md에서 관심 상품만 기기에 남기는 방법과 긴 공지를 나누는 방법을 확인합니다.

## 여러 상품에 같은 배송 규칙이 적용될 때

docs/rules.ko.html에서 최초 가격표와 복구 비용을 비교하고 가상 공지를 저장하세요. pilot/rule-notice.ko.md와 pilot/rule-watch.ko.md에서 매장의 공개 원본과 에이전트의 개인 조건을 분리해 검증할 수 있습니다.

## 배송비가 바뀌는 매장이라면

docs/inbox.ko.html에서 ‘배송비 변경 실험’을 열고 ‘무관한 변경이 먼저 온 8쌍’과 ‘예비 조회 후속 16쌍’을 각각 확인하세요. 판매자 공지를 생성하고 에이전트의 재확인 시각을 계산하려면 pilot/shipping-update.ko.md를 따라 하세요.

## 행사 시작 시각을 모른다면

docs/inbox.ko.html에서 ‘불시 할인 24쌍’과 ‘예외 8쌍’을 비교하세요. docs/offer-line.ko.html에서 배송 조건이 바뀔 시각을 넣고, 시험용 원본 두 개의 일치 여부를 검사할 수 있습니다. 과거 기록으로 조회 시각을 정하려면 pilot/surprise-plan.ko.md를 참고하세요.

## 메일이 도착한 뒤 어디서 늦었는지 보려면

docs/inbox.ko.html을 열고 ‘매장 실험 24쌍’을 누르세요. 20번은 더 일찍 읽은 쪽이 바뀐 배송 조건을 놓친 예입니다. pilot/inbox.ko.md에서 개인정보 없이 두 경로를 비교하는 방법을 확인하세요.

## 이미 가격 알림을 쓰는 매장이라면

docs/compare.ko.html에서 같은 두 행사의 결과를 비교하세요. 상품가와 배송비 포함 결제액 중 어느 요청인지 먼저 고릅니다. pilot/compare.ko.md는 메일 발송 기록과 기기 확인을 나눠 보는 방법을 설명합니다. pilot/price-bands.ko.md로 상품가 목표 하나로 표시할 수 없는 가격 구간도 찾을 수 있습니다.

## 여러 행사에서 같은 사용자가 밀릴 때

docs/turns.ko.html에서 ‘임시 매장 실측’을 누르고 순서에 따라 첫 알림이 어떻게 바뀌는지 확인하세요. pilot/turns.ko.md에서 이전 행사를 점검하고 pilot/turns-queue.ko.md에서 다음 견적 순서를 정할 수 있습니다.

## 많은 에이전트가 같은 매장을 확인할 때

docs/pool.ko.html에서 등록·전달·개인 견적까지 합친 비용을 계산하세요. pilot/pool.ko.md의 두 달치 집계로 공동 조회의 효과가 줄어드는 시점을 시험할 수 있습니다.

## 쿠폰을 쓰고 결제액이 더 커질 때

docs/basket.ko.html에서 무료 배송을 판정하는 시점을 바꾸고 pilot/basket.ko.md에서 네 가지 견적을 비교하세요. 기존 고객의 장바구니를 사용하지 않습니다.

## 변경 구독과 직접 확인 중에 고르려면

docs/relay.ko.html에서 구독, 문서, 개인 결제액 확인 비용을 각각 바꿔 보세요. pilot/relay.ko.md에는 배송비만 내려가는 사례와 구독 신호가 오지 않는 사례가 있습니다.

## 같은 가격만 반복해서 보인다면

docs/wake.ko.html에서 캐시가 언제 만료되는지 확인하세요. pilot/wake.ko.md에 원본 서버까지 실제로 재조회했는지 점검하는 순서가 있습니다.

## 어떤 상품을 먼저 다시 읽을지 정하려면

docs/sitemap.ko.html을 여세요. 사이트맵을 이전과 비교해 지정한 상품이 첫 조회에 포함되는지 확인합니다. pilot/directory.ko.md에는 여러 매장의 공개 가격 하락과 개인의 한도를 로컬에서 대조하는 실습도 있습니다.

## 판매자 페이지가 어떻게 읽히는지 보려면

docs/holdout.ko.html을 열고 HTML 원본과 OpenClaw 추출문을 번갈아 보세요. pilot/holdout.ko.md를 따라 한 상품의 공개 문구를 만들어 판독기가 제때 읽었는지 확인할 수 있습니다.

## 에이전트 스킬을 처음 쓴다면

docs/agent.ko.html에서 가상 견적 세 장을 확인하세요. 첫 견적과 두 번째 견적은 배송비만 다릅니다. OfferWatch-Agent.zip을 따로 풀고 pilot/agent.ko.md를 따라 실행하면 모델이나 계정 없이 9만 원 후보 한 건을 확인할 수 있습니다. 스킬 ZIP을 쇼핑몰에 설치하지 마세요. 수신기가 재시작되는 실습은 같은 안내의 두 번째 단락에서 시작합니다. 비교 화면에서 12쌍의 가상 관측 기록을 받아 채점할 수 있습니다.

## 수신함에 이미 저장했는데 화면에 나타나지 않았다면

pilot/resume.ko.md에서 시작하세요. docs/resume.ko.html에서 04번과 06번을 비교하면 같은 중단 기록이 한쪽에서는 중복, 다른 쪽에서는 누락으로 이어지는 이유를 알 수 있습니다.

## 관심 상품이 많아 짧은 할인을 놓친다면

docs/sweep-report.ko.html을 엽니다. 한 번에 열 개씩 확인하는 경로와 묶음 HTML을 비교하고 배송비가 바뀌는 경우도 살펴보세요. pilot/sweep.ko.md를 따라 관심 상품의 위치만 넣어 묶음 크기를 계산할 수 있습니다.

## 개인별 배송비와 비용을 비교하려면

docs/personal-report.ko.html에서 P04를 고르고 C에서 E로 바꿉니다. 무료 배송 조건이 바뀌어 살 수 있게 된 상품을 누가 놓쳤는지 확인합니다. pilot/personal.ko.md에서 3분 실습을 따라 하고 pilot/read-cost.ko.md의 계산기로 집계한 조회 수를 비교하세요.

## 일정 변경과 취소를 먼저 시험하려면

docs/recheck-report.ko.html에서 행사와 읽는 방식을 바꾸면 실제 요청 시간, 조회와 화면 관측을 볼 수 있습니다. 화면 아래의 연습 ZIP으로 가상 상품의 예약을 96단계로 확인합니다. pilot/recheck.ko.md에서 도착 순서, 철회와 재시작을 처리하는 법을 확인하세요.

## 할인 예고가 어디서 사라졌는지 보려면

docs/announcement-report.ko.html에서 6번 행사와 짧은 HTML을 선택합니다. 한국 시각 판독으로 바꿔 문장과 조회 시각을 비교합니다. pilot/announcement.ko.md를 따라 한 상품의 연습 공지를 만들고 실제 읽기 도구가 반환하는 문구를 대조할 수 있습니다.

## 처음에는 브라우저만 있으면 됩니다

1. docs/frames.ko.html을 열고 ‘가상 화면으로 실습하기’를 선택합니다. 퀸 매트리스 700,000원과 700,001원이 구분되는지 먼저 확인합니다.
2. 10쌍, 화면 520장, 누락된 조건 3건, 오표시 10장, 미상 5장이 나옵니다. 실습 A와 B는 오류를 찾아내는 연습용입니다. 페이지 형식의 효과나 실제 기기 수신률로 해석할 수 없습니다.
3. 작은 실습 ZIP에서 독립적으로 해보려면 ‘직접 관측한 테스트 화면 넣기’를 열고 demo/plan.txt 전부를 붙입니다. 최대 간격에 75를 입력하고 demo/png 안의 PNG 523장을 한 번에 선택합니다. 비교 결과가 2번과 같은지 봅니다. 이 파일도 가상 자료입니다.
4. 실제 시험에서는 사전 동의한 시험 기기 한 곳에서 고정된 영역만 관찰합니다. 시작 직전과 직후부터 종료 이후까지 같은 시계로 기록하고, 실습 파일과 분리하세요. 알림 기록과 가격·재고·동의는 각각 독립적으로 확인합니다. 제공 도구는 녹화하거나 발송하지 않습니다.

## 판매자가 참여하기 전에 확인합니다

- docs/start-card.ko.html에서 ‘가상 예시 넣기’를 눌러 같은 시각을 서로 다른 시간대로 확인합니다. docs/start-report.ko.html에서 예정대로 시작한 행사와 일정이 바뀐 행사를 비교해 보세요. 매장별 주소와 상품 ID 대조는 pilot/sale-times.ko.md에 나옵니다.
- docs/woo.ko.html에서 시각과 입력 형식을 미리 확인하세요. 판매자 원본 계획과 가져온 뒤 별도로 읽은 실제 저장값을 분리합니다. 저장값을 양쪽에 쓰면 원래 계획과의 차이를 알아낼 수 없습니다.
- 설치 없이 두 UTC 파일을 대조하려면 pilot/merchant-join.ko.md의 두 줄 실습을 먼저 해보세요. 누락된 행은 관찰자가 권한과 자료 범위를 독립적으로 확인합니다.
- 두 행사 시험은 pilot/merchant-reuse.ko.md, pilot/merchant-batches.ko.md, pilot/merchant-scoring.ko.md 순서로 읽습니다. 매장 설치가 승인된 경우에만 research/woo-preflight.ko.md를 따릅니다. 실습 ZIP에는 격리된 스테이징 전용 설치 파일 offerwatch-woocommerce-0.1.0.zip이 있습니다. 전체 ZIP을 설치하지 마세요.

## 사전 점검 명령

Python 3.10 이상으로 압축을 푼 폴더에서 실행합니다. 첫 명령은 작은 실습 ZIP에 포함된 가상 화면 기록을 재채점합니다. 두 번째는 판매자 5팀의 가상 장부를 검사합니다.

```sh
python3 -B -m pilot.display_cli demo/practice-display.json
python3 -B -m pilot.merchant_reuse examples/merchant/synthetic-reuse.csv
```

화면은 적격 8쌍 중 3쌍을 확정할 수 없습니다. 장부의 검사 시간 중앙값은 예시로 10배이지만 오경보 한 건 때문에 목표 미달입니다. 실제로 참여한 팀은 없습니다.

## 동의한 시험을 준비할 때만 실행합니다

```sh
python3 -B -m pilot.merchant_cases private/merchant-kit
python3 -B -m pilot.merchant_reuse pilot/merchant-reuse.csv --assignments private/merchant-kit/private/assignments.csv
```

첫 명령은 새 폴더에 15묶음을 만듭니다. 배정은 한 번만 합니다. 판매자에게는 해당 묶음의 plan.csv만 제공합니다. 두 번째 명령은 빈 장부에서 시작하므로 판단을 유보해야 합니다. 시험 후에는 입력 경로를 비공개 장부 사본으로 바꿉니다. 실험이 끝나면 사전 합의한 방법으로 화면과 배정표를 보관하거나 폐기합니다.
