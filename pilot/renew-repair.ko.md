# 판매자 가격표에 빈칸이 있을 때 알림 후보 고르기

압축을 풀고 [가게 예시 화면](../docs/renew-repair.ko.html)을 브라우저에서 연다. 컵 행을 되살리고 펜의 할인 표시를 바로잡아 본다. 관심 등록 시각도 바꿔 보자. **화면만 사용할 때는 별도 프로그램이 필요 없다.** 가상 가격표로 연습하며 외부 요청·계정·결제는 없다.

## 판매자와 비서를 따로 실행하기

압축을 풀지 않고도 Python 3.12 또는 3.14와 zlib가 있는 컴퓨터에서 실습할 수 있다. 빈 폴더에 `OfferWatch-Repair.zip`을 두고 터미널에서 실행한다. 첫 명령은 선택과 복구 결과를 한 번에 보여 준다.

```sh
python3 -I -B OfferWatch-Repair.zip demo
```

| 09시 30분에 관심 등록 | 추가 검산할 상품 | 기록 공백이 있는 상품 |
| --- | --- | --- |
| 등록 후 빠진 기록이 있는 상품 보류 | BAG | CUP, PEN |
| 공백 이후 다시 정상가를 확인한 경우 허용 | BAG, PEN | CUP, PEN |
| 원본으로 두 판을 검증해 복원한 뒤 첫 기준 재적용 | BAG, CUP, PEN | 없음 |

BOX는 계속 할인 중이었다. CUP은 중간에 정상가였던 행 하나가 없다. PEN은 할인 표시와 금액이 충돌한 뒤 다시 정상가가 확인됐다. 아래 명령에서 `example`은 두 문제가 있는 가상 입력을, `original`은 별도로 보관했던 완전한 원본을 만든다. 기존 파일을 덮어쓰지 않도록 새 폴더에서만 실행한다. 화면의 기본 조건에서 내려받은 `OfferWatch-repair.json`을 첫 파일 대신 써도 된다.

```sh
python3 -I -B OfferWatch-Repair.zip example > incomplete.json
python3 -I -B OfferWatch-Repair.zip original > original.json
python3 -I -B OfferWatch-Repair.zip publish < incomplete.json > public.json
python3 -I -B OfferWatch-Repair.zip strict 1767227400000 1767240000000 < public.json
python3 -I -B OfferWatch-Repair.zip witness 1767227400000 1767240000000 < public.json
python3 -I -B OfferWatch-Repair.zip recover original.json < incomplete.json > fixed.json
python3 -I -B OfferWatch-Repair.zip strict 1767227400000 1767240000000 < fixed.json
```

`publish`와 `recover`는 판매자 역할이다. `strict`와 `witness`는 사용자의 등록 시각과 현재 검토 시각을 비서 안에서만 적용한다. `check`는 다음에 확인할 상품, `uncertain`은 수집 구간이 불완전한 상품이다. 두 번째 기준에서는 두 목록에 같은 상품이 있을 수 있다. 출력이 비었거나 `hold`가 표시되고 종료 코드가 2이면 그 자료를 사용하지 않는다.

## 자신의 공개 가격 이력을 준비한다면

- 입력 JSON은 `[수집계획, 관측목록]`이다. 수집계획은 `[수집시작, 상품번호목록, 시각목록]`, 각 시각은 `[조회시작, 조회종료, 지문]`이다. 시각은 UTC 밀리초 단위의 정수로 작성한다. 시각 목록은 서로 겹치지 않고 증가해야 한다.
- 관측 목록은 각 시각에 대응하는 `[조회시작, 조회종료, 상품행목록]`을 담는다. 통째로 빠진 관측은 `null`을 쓴다. 각 상품행은 `["상품번호", 정상가, 판매가, 할인여부]`다. 금액은 같은 통화와 단위의 양의 정수, 할인 여부는 JSON의 `true` 또는 `false`로 쓴다. 현재 판은 완전해야 한다. 최대 100개 상품, 5천 칸과 입력당 512KiB까지 받는다.
- 한 상점의 동일한 상품 범위와 통화에만 적용한다. 지문은 당시 확인한 각 판의 행을 상품번호순으로 정렬한 뒤 `tools.offerwatch_renew_repair.frame`이 생성한 JSON 바이트의 SHA-256이다. 지문이 없는 관측은 `null`로 표시하고 조회만 할 수 있다. 복원에는 독립적으로 신뢰하는 원본과 지문을 모두 갖춰야 한다. 공백이 포함된 판의 나머지 행은 판매자 제공값으로 취급한다.
- 원본을 함께 조작했거나 수집 일정에조차 없는 기간의 실제 가격은 판별할 수 없다. 고객 정보, 비서의 예산이나 계정 정보는 넣지 않는다. 이 도구는 후보를 비교하는 연구용이며 알림이나 주문을 하지 않는다. 실제 표시에는 별도 동의, 재고, 배송비 포함 합계와 마감 검산이 필요하다. 외부 재배포 조건은 정해지지 않았다.
