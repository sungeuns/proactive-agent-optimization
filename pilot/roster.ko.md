# 첫 실습에서 쿠폰 적용 대상을 한 번에 확인하기

[비회원 결제 첫 화면 비교](../docs/lantern-porch.ko.html) · [에이전트가 배송지와 가격을 대조하는 법](../pilot/lantern-porch.ko.md)

[결제 전에 금액과 수량 확인하기](../docs/lantern-desk.ko.html) · [같은 카트와 매장 재계산 실습](../pilot/lantern-desk.ko.md)

[할인 개수를 잠깐 유지하는 카트 비교](../docs/lantern-pledge.ko.html) · [알림과 재확인 실습](../pilot/lantern-pledge.ko.md)

[공지 한 번을 함께 읽을 때의 요청 수 계산하기](../docs/lantern-wave.ko.html) · [개인 카트는 따로 확인하는 100건 실습](../pilot/lantern-wave.ko.md)

[할인 개수 문구 만들고 저장 결과 대조하기](../docs/lantern-limit.ko.html) · [같은 쿠폰의 적용 개수가 바뀌는 실습](../pilot/lantern-limit.ko.md)

[20종 중 두 맛 고르기](../docs/lantern-blend.ko.html) · [선호 순서와 예산으로 알림 실습하기](../pilot/lantern-blend.ko.md)

[같은 쿠폰으로 처음 살 수 있게 되는 순간](../docs/lantern-turn.ko.html) · [알림 사유와 재확인 설정](../pilot/lantern-turn.ko.md)

[두 종류를 섞어 사는 묶음 할인](../docs/lantern-duet.ko.html) · [원하는 조합과 수량만 확인하기](../pilot/lantern-duet.ko.md)

[1만 원 쿠폰을 썼는데 5천 원 더 내는 경우](../docs/lantern-tide.ko.html) · [지금 쿠폰을 쓰는 편이 싼지 확인하기](../pilot/lantern-tide.ko.md)

[원하는 순서대로 할인 하나만 확인하기](../docs/lantern-flock.ko.html) · [한 건만 알리는 에이전트 연동](../pilot/lantern-flock.ko.md)

[쿠폰 한 장이 바뀌면 어디까지 보류할까요?](../docs/lantern-islands.ko.html) · [시험 매장 설정과 복귀 예제](../pilot/lantern-islands.ko.md)

[며칠 뒤에 돌아온 에이전트 실습](../docs/lantern-return.ko.html) · [시험 매장 설정과 관심 상품 20개 함께 확인하기](../pilot/lantern-return.ko.md)

[여러 쿠폰에서 관심 상품 찾기](../docs/lantern-board-digest.ko.html) · [판매자 공지 만들기](../docs/lantern-board.ko.html) · [재시작 실습](../pilot/lantern-board.ko.md)

[한꺼번에 바뀐 상품 442개에서 쿠폰 찾기](../docs/lantern-window.ko.html) · [판매자와 에이전트 실습](../pilot/lantern-window.ko.md)

[판매자가 저장한 공지 찾아보기](../docs/coupon.ko.html#channel) · [재시작 후 한 번만 알리기](../pilot/lantern-channel.ko.md)

[새 쿠폰에 표시 하나 붙이기](../docs/coupon.ko.html) · [코드를 모르는 에이전트로 시험](../pilot/lantern-bulletin.ko.md)

[WooCommerce 기본 카트로 쿠폰 확인하기](../pilot/lantern-cart.ko.md) · [같은 금액에 배송지 바꿔 보기](../docs/cart.ko.html)

[쿠폰 변경을 놓치지 않으려면 언제 다시 읽어야 할까요?](../pilot/lantern-check.ko.md) · [매장별 결과](../docs/refresh.ko.html#check)

[‘한 번 남음’이 사라질 때 원래 일정 지키기](../pilot/lantern-refresh.ko.md) · [한국어 상품 안내, JSON과 실제 알림 비교](../docs/refresh.ko.html)

[에이전트가 쿠폰 도구를 고르고 허용된 감시만 재개하는 예제](../pilot/lantern-discovery.ko.md) · [도구 설명 바꿔 보기](../docs/lantern.ko.html#discovery)

[조명 12개 실습](../docs/roster.ko.html) · [판매자와 에이전트 예제](../examples/roster/demo.cjs) · [Python 연동](../research/roster-reader.ko.md)

[쿠폰 알림 시점과 새 플러그인 0.2.0](../pilot/lantern-timing.ko.md) · [재시작과 동시 처리 실습](../pilot/lantern-clock.ko.md)

**구매자**는 6번과 12번을 번갈아 선택하세요. 카트를 한 번만 확인할 때 어떤 자료로 배송 포함 99,000원 이하의 조명을 찾을 수 있는지 확인합니다. 계산기에서 카트 한도를 12회로 늘리면 정확한 선택 횟수는 같아집니다. 판매자는 화면 아래에서 공개용 예시만 내려받을 수 있습니다. 관측 당시의 합성 자료라서 현재 결제에 사용할 수 없습니다.

**판매자**는 원본 자료에서 어떤 필드를 공개할 수 있는지 먼저 정하세요. 코드를 발급할 때 공개 행사 별칭과 사용자의 쿠폰을 연결하고, 코드가 바뀌면 별칭도 바꾸세요. Google에 자료를 올렸다는 사실만으로 개별 에이전트에 대한 공개가 승인되지는 않습니다. 이 예제는 사용자가 정한 대체 목록 12개 전부를 한 매장이 공개해도 된다고 확인한 경우입니다.

**사용 횟수 한도와 고객별 검사가 필요하면** [Lantern 실습](../pilot/lantern.ko.md)을 참고하세요. 단일 시험용 플러그인과 고객 자격을 따로 확인하는 Node 예제를 제공합니다. 기존 Google 행사 변환기 기준과 다른 입력을 사용합니다.

## 로컬에서 한 번 실행하기

압축을 푼 폴더에서 Node.js 24로 실행합니다. Python 판독기는 Python 3.10 이상과 표준 라이브러리로 작동합니다. 별도 패키지, 계정, 운영 열쇠는 필요 없습니다.

```sh
node examples/roster/demo.cjs
node examples/roster/demo.cjs publish 6 | node tools/roster.cjs
node examples/roster/demo.cjs choose 6 | python3 -B tools/roster_reader.py
node examples/roster/demo.cjs confirm 6 | python3 -B tools/roster_reader.py
```

각 줄이 독립된 예시입니다. 마지막 숫자를 1~12로 바꾸세요. 6번의 선택 결과는 상품 번호 25, 배송 포함 94,200원입니다. 각 명령은 새 조회 표지를 만들고 합성 자료로 필요한 앞 단계를 다시 실행합니다. 다른 실행의 카트를 가져와 표지만 바꾸면 안 됩니다.

- `publish`는 판매자 전용입니다. 이 명령의 파이프 왼쪽에는 **비공개 입력**이 담깁니다. 실제 쿠폰, 발급자 허가 파일, 원본 상품 피드나 카트를 공유하거나 로그에 남기지 마세요. 출력 중 `ready`의 `roster`만 공개 후보입니다. 전체 URL, 상품명·이미지, 배송지, 고객 정보와 쿠폰 코드는 넣지 않습니다. 별칭, SKU와 경로에는 공개 가능한 값만 쓰세요.
- `choose`의 `verify`는 사용자가 허락한 한 개의 새 카트를 확인하라는 뜻입니다. `outside`는 확인한 범위에 적격 상품이 없습니다. 필드를 읽을 수 없거나 기한이 지났을 때의 `hold`는 판단 보류입니다.
- `confirm`은 같은 조회에 묶인 단품 비회원 카트가 일치할 때만 `matched`를 냅니다. 원화, 수량 1개, 비과세, 같은 SKU·할인·배송비·총액이 필요합니다. 5초가 지난 견적은 거절합니다. 소비자 동의와 매장 조건이 그 사이 바뀔 수 있어 사용자가 보는 표시 직전에도 별도 확인이 필요합니다.

## 실제 연동 전에 확인할 경계

[판매자 코드](../tools/roster.cjs)는 로컬 Google for WooCommerce 3.14.0 변환기에서 만든 제한된 행사 입력과 매장 원본을 대조합니다. 계정에서 내려받은 파일을 그대로 업로드하는 서비스는 제공하지 않습니다. [예제의 scenario 함수](../examples/roster/demo.cjs)가 입력 구조 전부를 보여 줍니다.

1. **판매자 내부에서** `permit`에는 공개 허가, 매장 출처, 공개 대상 상품 카드 전체, 행사 번호와 합성 코드의 대응, 별칭, 금액과 기한을 담습니다. `snapshot`에는 상품별 offerId 연결, 행사 자료와 같은 시점의 쿠폰 원본을 담습니다. 할인은 한 장의 공통 정액 쿠폰으로 제한합니다. 금액·코드·기간과 포함·제외 명단이 다르거나 신규 상품을 자동 포함해야 하는 불확실한 상황에서는 발행을 중단하세요.
2. **매장 가격**은 예제와 같은 구조의 최신 단품·배송 관측이 필요합니다. 이 실험은 기존 Delivery와 Allowance가 계산한 값을 씁니다. 세금·지역별 할증·무료 배송 쿠폰·사용 횟수·개인 조건·다른 할인과의 결합을 지원하지 않습니다. 서로 다른 시각의 자료를 조합하지 마세요.
3. **공개 명단**의 `rows`는 상품 번호, SKU, 같은 매장 내 경로, 원화 단가, 해당 할인이 적용될 때의 배송료 순서입니다. `eligible`은 승인 상품 중 적용 가능한 번호의 완전한 집합입니다. 빈 배열은 전부 제외를 뜻하며 필드가 사라지면 보류합니다. 본문에는 적용 조건과 일부 재고·가격 정책이 드러날 수 있습니다.
4. **에이전트 내부에서** `grant`는 조회마다 새로 확인한 동의, 동일한 카드와 순서, 공개 별칭, 필수 할인액, 개인 예산, 기한, 요청 표지, 마지막으로 처리한 순번을 담습니다. `receipt`는 같은 매장과 행사·순번·표지로 확인한 최신 카트입니다. 상품 하나만 승인한 사용자를 대체 후보로 확대하지 마세요.
5. **호스트가 보장할 일**은 발급자와 출처 인증, 단일 관측 구간, 시간 동기화, 재시작 후 순번과 철회 상태 복원, 재전송·중복 알림 방지, 검증 후 바로 표시하거나 취소하는 절차입니다. `check`는 매번 새로 만드는 임의의 16바이트 표지이고 `seq`는 호스트가 관리하는 단조 증가 순번입니다. 자체적으로 진위를 증명하지 않습니다. 두 판독기는 네트워크에 접속하거나 알림을 전송하지 않습니다.

## 연동 검사

```sh
node --test --test-isolation=none tests/roster.test.cjs
python3 -B tests/test_roster_reader.py
python3 -B examples/roster/compare.py
```

[전체 조합 대조](../examples/roster/compare.py)는 12개 중 어느 상품이 포함되는지 4,096가지로 바꾸고 Node와 Python의 선택·확인 결과를 독립적인 가격순 정답과 대조합니다. 한 건도 지정되지 않은 상태에서는 선택 가능한 상품이 없고 이전 카트는 보류됩니다.
