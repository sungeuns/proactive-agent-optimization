# OfferWatch Bell · 비회원 배송 합계 변경 시험

Linux, Python 3.12 이상, 운영자가 승인한 HTTPS 시험 매장에서만 쓴다. 단순 상품 하나, 대한민국 우편번호 04524, 원화, 비회원 수량 1, 정액 배송 또는 무료 배송, 쿠폰·세금 없음에 한한다. 계정 로그인·주문·구매·외부 알림 전송은 하지 않는다. 아래 명령은 ZIP을 풀지 않고 실행한다.

## 오프라인으로 비교

```sh
python3 -I -B OfferWatch-Bell.zip demo
```

한도 10만 원, 확인 네 번을 가정한 모형이다. notice는 변경마다 확인해 17초에 한 번, total은 현재 합계로 불필요한 확인을 건너뛰어 17초와 72초에 알린다. lost는 첫 면제 종료 소식을 놓쳤다. recover는 60초에 카트를 직접 확인한다. 이 예시는 로컬 가격 배열을 사용한다.

## 매장에 연결할 때

먼저 시험용 WooCommerce에 주문·통계·외부 연동을 끄고 원치 않는 요청이 생기지 않는지 확인한다. 판매자와 사용자는 각각 자기 설정과 권한을 관리한다. 아래의 같은 호스트 파이프 예시는 통제된 실습 환경을 전제로 한다. 작업 폴더는 공개 웹 경로 밖에 둔다.

1. 판매자는 별도 OfferWatch-Counter.zip의 안내대로 매장 설정과 승인 기한, 비용 한도를 등록한다. 매장 요금 변경이 실제로 반영된 뒤에 Counter의 tick으로 새 카트를 만들고 sampled가 나왔는지 확인한다. Bell의 publish는 이미 저장된 한 건만 읽는다. 만료 전에도 새 요금을 반영하지 못한 파일이 있을 수 있다. 변경에 따른 호출은 매장 작업에 별도로 연결한다.
2. 사용자는 자기만 읽을 수 있는 grant.json에 아래 예시를 수정해 저장한다. origin은 직접 승인한 시험 매장이다. item은 상품 번호와 SKU, 배송 포함 한도 순이다. until은 지금부터 24시간 이내의 종료 Unix 초로 바꾼다. budget은 실패와 등록을 포함해 1~100회, interval은 카트 요청 시작 사이의 최소 1~3,600초다. 설정 예시 자체로는 연결되지 않는다.
3. start로 개인 설정을 등록하고 visit으로 실제 카트를 처음 확인한다. 이미 한도 안인 경우에는 알리지 않는다. 처음 한도 밖에서 안으로 들어갈 때 한 번만 준다. 다음 이탈을 확인한 후 두 번째 진입까지 원할 때만 start에 --twice를 붙인다.

```json
{"origin":"https://shop.example","item":[11,"LEAD-B",100000],"until":1900000000,"budget":4,"interval":2}
```

```sh
umask 077
python3 -I -B OfferWatch-Bell.zip start ./buyer --guest-cart --twice < grant.json
python3 -I -B OfferWatch-Bell.zip visit ./buyer
```

## 매장 작업 후 신호 한 줄 처리

```sh
python3 -I -B OfferWatch-Counter.zip tick ./seller
# sampled인 경우에만 이어서 실행한다.
python3 -I -B OfferWatch-Bell.zip publish ./seller | python3 -I -B OfferWatch-Bell.zip hear ./buyer
```

publish의 --omit-total은 같은 시각의 변경 사실만 남긴다. 한 줄에는 origin, product 배열, ready·expires Unix 밀리초, 선택적인 total 원화 정수만 허용한다. 총액이 없으면 직접 확인한다. 총액이 있으면 한도 안팎이 마지막 개인 카트와 바뀔 때만 확인한다. 같은 알림 한도를 유지하므로 복귀를 놓치면 다음 행사도 놓칠 수 있다. 사용자의 관심과 한도는 신호에 넣지 않는다. 카트 조회에서는 매장이 접속 시각과 상품, 시험 배송지를 볼 수 있다.

hear는 줄바꿈으로 끝낸 한 줄과 입력 종료를 기다린다. 연속 입력은 listen으로 받으며 각 줄마다 상태 한 줄을 출력한다. 입력은 소유자가 관리하는 신뢰된 파이프만 쓴다. 문자열의 매장 주소 대조만으로 발행자를 인증할 수 없다. 인터넷 수신기와 재접속·재시도·예약 기능은 들어 있지 않다. 정상 형식의 만료된 입력은 expired 상태로 건너뛴다. 승인 만료·형식 오류는 처리를 종료한다. 처리 전 원문을 검증하고 정상 결과를 확인한 뒤에만 소비 위치를 저장한다. 중복·역순은 old, 너무 이른 확인은 wait로 남겨 자동 예약하지 않는다. 카트 요청은 실패해도 한도를 사용하고 같은 시각은 다시 처리하지 않는다. 카트마다 Store API 요청 세 번이 필요하다.

```sh
python3 -I -B OfferWatch-Bell.zip recover ./buyer
python3 -I -B OfferWatch-Bell.zip stop ./buyer
```

recover는 마지막 카트가 한도 안일 때만 재확인한다. 사용자가 정한 시각에 직접 호출한다. 할인이 진행 중이면 추가 확인이 남은 예산을 소진할 수 있다. visit은 조건과 관계없이 승인 범위에서 한 번 확인한다. stop은 로컬 상태를 철회한다. 이미 나간 요청이나 외부 작업은 회수할 수 없으며 별도 구독·대기 중인 입력 프로세스와 판매자 작업은 따로 중단한다. 출력은 개인 에이전트가 읽는 판정 결과다. 알림 표시 직전에도 남은 권한·시각·기한을 확인한다. 중단이나 출력 장애 시 알림 복구를 보장하지 않는다.
