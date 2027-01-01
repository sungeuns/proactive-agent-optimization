# OfferWatch Launchpad · 상품 한 개로 할인 알림 시험하기

매장은 공개할 상품을 고른다. 사용자가 정상가일 때 비서에 상품 링크, 배송비 포함 한도, 기한을 직접 등록한다. 비서는 등록 이후 시작한 판매 중인 할인 조건이 맞으면 한 번 알린다. 자동 구매, 채팅 발송, 판매자에게 관심 전송은 하지 않는다.

## 먼저 기기 안에서 확인

Linux와 Python 3.11 이상을 사용한다. 압축을 풀지 않고 아래를 실행한다. 첫 명령은 외부 연결 없이 수신 정상과 중간 유실을 재생한다. 두 경우 모두 합계 100,000원 후보를 한 번씩 내보낸다. 두 번째 명령은 조회수가 높은 순서로 두 상품의 ID를 출력한다.

```sh
python3 -I -B -S OfferWatch-Launchpad.zip demo
printf 'id,views\n10,6\n12,35\n11,9\n' | python3 -I -B -S OfferWatch-Launchpad.zip shortlist --limit 2
```

## 판매자가 할 일

1. 백업한 단일 사이트 시험 매장에서 WooCommerce를 활성화한다. HTTPS 소문자 도메인 루트, 기본 포트, 고유주소와 /wp-json/ 경로가 필요하다. WordPress 7.2, WooCommerce 11.4.1, PHP 8.5.4에서 시험했다. 다른 버전과 테마는 별도로 확인한다.
2. 관리자 플러그인 추가 화면에서 **offerwatch-launchpad-woo.zip**만 업로드해 설치하고 활성화한다. 큰 비서 ZIP 안에도 이 파일이 있다. Bulletin과 설치 경로가 같아 0.2.0을 교체한다. 기존 OFFERWATCH_BULLETIN_IDS 상수는 계속 적용되며 관리 화면이 읽기 전용이 된다. 상수를 제거하면 이전에 관리 화면에 저장했던 선택이 다시 적용된다. 기존 매장의 공개 범위와 상품에 추가되는 복사 필드를 먼저 확인한다. 설정을 지우려면 관리 화면에서 공개를 전부 해제한 뒤 비활성화한다. 비활성화만 하면 선택은 보존된다.
3. WooCommerce 메뉴의 **OfferWatch Launchpad**에서 상품 ID 한 개를 입력하고 공개에 동의한 뒤 저장한다. ID와 SKU, 정상가, 현재 가격, 배송비, 재고 여부, 진행 중인 할인과 공통 다음 시작 시각을 비회원에게 공개한다. 저장은 이전 전체 목록을 바꾼다. 상품을 수정하거나 숨겼다가 재공개해도 ID 선택은 유지된다. 영구 철회는 해당 ID를 빼고 저장하거나 공개를 모두 해제한다. 중복 SKU, 비공개 등 부적격 항목이 있으면 새 목록을 거부한다. 공개 해제 후 캐시와 이미 받은 정보는 사라지지 않으므로 페이지 캐시도 확인한다.
4. 비회원 창에서 해당 상품의 **비서용 링크 복사** 필드를 찾는다. 없으면 관리 화면의 링크와 비회원 목록을 대조한다. 테마가 상품 요약과 푸터 훅을 모두 생략하면 상품에 표시되지 않을 수 있다. 지원 대상은 공개된 단순 상품, 고유 영문·숫자 SKU와 일부 기호, 정수 원화, 세금·쿠폰 미사용, 한국 단일 정액 배송 또는 가상 무료 배송이다. 추가 수수료, 개인별 할인, 묶음 결제에는 사용하지 않는다. 구매 전 실제 결제 금액을 확인한다.
5. 아래 예시 주소는 접속되지 않는다. 직접 승인한 매장 도메인으로 바꾼다. check는 전체 목록과 진행 중 할인을 읽는다. ready 및 공개 수량을 대조한다. empty나 오류이면 발행 범위와 HTTPS, 고유주소, 캐시, 시계, 할인 전환 직후의 차이를 확인한다.

```sh
python3 -I -B -S OfferWatch-Launchpad.zip check https://shop.example
```

다음 단계는 10개로 공개 범위를 검토하고, 동의한 상품에서 100개로 28일간 관찰하는 것이다. 직전 7일을 상품별로 집계한 CSV만 사용한다. 헤더 id,views, 중복 없는 상품 ID와 0 이상의 정수 조회수, 최대 10만 행이다. 0회는 제외된다. 사용자 식별자와 원본 로그는 넣지 않는다. 아래 명령은 검토할 ID를 한 줄로 보여 준다. 목록을 확인하고 관리자가 직접 저장해야 공개된다. 최대 1,000개까지 지원한다.

```sh
python3 -I -B -S OfferWatch-Launchpad.zip shortlist --limit 100 < views.csv
```

## 짧은 행사 예고하기

```sh
python3 -I -B -S OfferWatch-Launchpad.zip timing --seconds 300 --lead 270 --duration 30
```

비서가 300초마다 확인하는 매장에서 시작 270초 전부터 30초짜리 행사를 예고한다고 가정한다. 각 초마다 서로 다른 시점에 확인을 시작한 300가지 경우 중 종료까지 1초 넘게 남은 시점에 할인가를 읽을 기회가 있는 수를 비교한다. 연결이 끊기지 않고 가격과 재고가 유효하며 응답이 즉시 도착하는 모형이다. 실제 표시율은 별도 기록한다. 방문자마다 시작 직후 재조회가 몰릴 수 있으니 부하 여유를 먼저 확인한다.

## 개인 비서에 등록

링크를 열거나 복사하는 것만으로 구독되지 않는다. 도메인이 승인한 매장과 정확히 일치하는지 확인한다. 아래 예시 링크 전체를 복사한 주소로 교체한다. inspect에서 ID, SKU, 배송비와 합계를 확인한다. 이후 직접 정한 한도와 기간을 지정한다. 실행 인자와 출력은 로컬 셸 기록이나 프로세스 목록에 남을 수 있다. 개인 기기의 비공개 경로와 전용 계정을 쓴다.

```sh
python3 -I -B -S OfferWatch-Launchpad.zip inspect 'https://shop.example/wp-json/offerwatch/v1/catalog#offerwatch=10.CL-01'
python3 -I -B -S OfferWatch-Launchpad.zip watch 'https://shop.example/wp-json/offerwatch/v1/catalog#offerwatch=10.CL-01' --budget 100000 --hours 24 --notify
```

정상 합계보다 낮은 양의 한도와 1~720시간을 지정한다. 한 매장에 최대 100건을 저장한다. --notify는 Linux 알림 세션과 gdbus가 필요하다. 생략하면 후보를 터미널에 출력한다. submitted는 운영체제에 제출했다는 뜻이다. 사용자가 봤는지는 별도 측정한다. 일치한 항목은 전송 전에 소비하며 모호한 결과를 자동 재시도하지 않는다.

- 같은 매장 디렉터리에서 한 소비자만 실행한다. watch는 등록 후 이 디렉터리 전체를 추적한다. 이미 소비자가 실행 중이면 --notify를 빼고 --register-only로 추가한다. 다른 매장은 별도 작업 폴더나 --state를 쓴다. 기본 상태 디렉터리는 .offerwatch-bulletin이며 개인 권한 0700이 필요하다.
- 종료하려면 Ctrl+C를 누른다. 이는 저장된 등록을 삭제하지 않는다. 다시 실행할 때는 follow를 사용한다. 철회는 remove로 한다. 이미 전달된 알림은 취소되지 않는다.
- 기본 300초마다 확인하며 다음 시작 시각이 보이면 그 시각 직후 다시 읽는다. 새로 생긴 짧은 행사는 놓칠 수 있다. 판매자가 허용한 시험에서만 --seconds 30으로 줄여 부하와 누락을 함께 측정한다. 수면·오프라인·시계 차이도 영향을 준다. 로그인과 쿠키를 쓰지 않아도 매장은 IP와 시간, 공개 경로를 볼 수 있다.

```sh
python3 -I -B -S OfferWatch-Launchpad.zip status https://shop.example
python3 -I -B -S OfferWatch-Launchpad.zip follow https://shop.example --notify
python3 -I -B -S OfferWatch-Launchpad.zip remove https://shop.example --id 10
```

## 비서 호스트로 신호 보내기

config로 비공개 신호 폴더와 로컬 MCP 설정을 만든다. 호스트가 지원하는 설정 형식을 확인한 뒤 명시적으로 연결한다. 시험한 OpenClaw 2026.12.12는 반환 객체의 mcpServers 내용을 mcp.servers 아래에 두었다. signal-demo는 임시 후보 신호를 만든다. watch에 --events ./signals를 더하면 같은 폴더에 최신 상태와 짧은 기한만 기록한다. 등록 결과는 터미널에 남는다. 명령의 표준 출력을 MCP 입력으로 연결하지 않는다.

```sh
python3 -I -B -S OfferWatch-Launchpad.zip config ./signals
python3 -I -B -S OfferWatch-Launchpad.zip signal-demo ./signals
```

호스트는 읽기 전용 리소스를 다시 읽어 기한을 확인한다. 단일 최신 파일이라 빠른 연속 신호를 놓칠 수 있다. 재시작 시 같은 신호가 다시 보일 수 있다. 파일 변경 감시 방식은 별도 실험으로 검증했고 이 ZIP은 감시기를 자동 설치하지 않는다. 도구 실행이나 구매 권한을 주지 않는다. 지속 연결 실험용 Switchboard 플러그인은 기본 시험에 필요 없다.
