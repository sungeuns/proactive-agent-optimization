# OfferWatch를 처음 실행할 때

압축을 푼 폴더에서 시작하세요. 이 실습은 외부에 접속하거나 알림을 보내거나 주문하지 않습니다.

- **판매자**는 `catch-scout.ko.html`의 ‘내 상품 파일’을 여세요. 예시 CSV 세 장을 넣고 배송비가 바뀌는 곳을 찾으세요. ‘공개 가격 이력 받기’로 받은 파일은 동봉된 `Store.jsonl`과 비교할 수 있습니다. 다운로드 파일은 별도 폴더에 저장하세요. 같은 폴더에 같은 이름으로 저장하면 기준 파일을 덮어쓸 수 있습니다. 아래 명령으로 CSV 세 장을 새 파일에 저장하고 원본과 비교해 볼 수도 있습니다.
- **비서 개발자**는 아래 명령으로 첫 신호를 놓친 비서 다섯 대를 비교하세요. Linux, Python 3.11 이상, SQLite와 `openssl` 명령이 필요합니다. 기기 안에서만 임시 HTTPS 서버를 엽니다.

```sh
python3 -I -B -S OfferWatch-Signal.pyz demo
```

약 10초 후 `repeat`가 `local_card`이면 99,000원으로 새 장바구니까지 확인했습니다. `displayed=false`가 정상입니다. 사람이 본 화면으로 세지 않습니다.

## 판매자 파일로 바로 확인하기

```sh
python3 -I -B -S OfferWatch-Signal.pyz save Store Export.jsonl samples/*.csv
cmp Export.jsonl Store.jsonl
```

`saved`가 나오고 `cmp`가 조용히 끝나면 두 파일이 같습니다. `save`는 기존 파일을 바꾸지 않습니다. 다시 하려면 새 이름을 쓰세요. 자세한 내용은 `START-SIGNAL.ko.md`의 2절에 있습니다.

## 이력 파일이 이미 있다면

`START-SIGNAL.ko.md`의 3절을 따라 동봉된 `Store.jsonl`부터 확인하세요. 기기 안의 임시 통신이 허용되지 않거나 `hold permission`이 나오면 아래 명령으로 파일을 검사할 수 있습니다.

```sh
python3 -I -B -S OfferWatch-Signal.pyz inspect Store < Store.jsonl
```

`checked`는 입력 파일 형식을 확인했다는 뜻입니다. 기기가 누락분을 복구했는지는 별도 `replay` 또는 `restore`로 확인하세요.

## 다음 실습 선택하기

| 하고 싶은 일 | 시작할 파일 |
|---|---|
| 과거 가격표 두 장 이상을 한 명령으로 복구 | [신호 누락 실습 2절](catch-signal.ko.md) |
| Node.js 비서가 종료됐다가 다시 켜지면 확인 | [Node.js 비서](catch-signal-node.ko.md) |
| 비서가 복구한 가격을 MCP로 읽기 | [MCP 구독과 원문 대조](catch-signal-bridge.ko.md) |
| 매장에서 지원하는 CSV 열과 관측 시각 확인 | [매장 파일 형식](catch-source.ko.md) |
| 예산, 철회와 최종 결제액 검토 | [장바구니 검증](catch-source-cart.ko.md) |
| 매장 한 곳과 기기 두 대를 연결 | [이력 전달](catch-sync.ko.md) |

내 자료를 쓰면 같은 기기의 다른 프로세스가 가격을 읽을 수 있습니다. 공개해도 좋은 가격표만 사용하세요. 시간 측정 결과 화면과 추가 연동 안내는 전체 실험 묶음에서 볼 수 있습니다.
