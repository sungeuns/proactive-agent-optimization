# 비서가 재고를 다시 확인해야 할 때만 상품이 보이는가

**판매자가 재확인 시각을 앞당긴 상품은 다음 읽기에 나타났고, 연기한 상품과 관심을 철회한 상품은 빠졌다.** OpenClaw 세션을 다시 열었을 때도 같은 목록이 유지됐다. 마감 전이라도 확인을 끝낼 시간이 부족하면 목록에 남지 않았다.

## 관측 방법

판매자 도구에 [실습과 같은 선점 자료](../examples/renew-rechecktime/example.csv)를 넣고 합성 상품 5개에 대해 시각 정보 7건을 만들었다. 각 응답에는 `reviewAt` 필드 하나만 있었다. 첫 선점 만료는 1,200ms 뒤다. 재고가 8개일 때 5개를 확보하려면 2,600ms를 기다려야 한다. 1초 단위로 올린 재확인 시각은 3,000ms 뒤다.

기기에서는 [로컬 등록 목록](../pilot/renew-rechecktime-agent.ko.md)에 시각 정보와 동의 상태, 마감, 예상 소요 시간을 기록했다. 실제 OpenClaw 세션 런타임이 MCP 리소스 `offerwatch://local/recheck`를 읽었다. 응답에는 상태와 지금 다시 확인할 상품 코드만 담겼다.

## 세션 3개에서 관측한 9회 읽기

표의 A는 OW-A를 뜻한다. D는 재확인 시각 3,000ms에 소요 시간 600ms를 더하면 마감 3,600ms와 같았다. 판매자 도구가 `reviewAt`을 비웠고 어떤 목록에도 D가 나타나지 않았다.

| 읽기 | 세션 | 로컬 입력 또는 경과 시간 | 상태 | 다시 확인할 상품 |
| --- | --- | --- | --- | --- |
| 1 | 1 | A와 C의 재확인 시각이 이미 지남 | 준비 | A, C |
| 2 | 1 | B의 보유량을 12개로 바꿔 시각을 앞으로 이동 | 준비 | A, B, C |
| 3 | 1 | A의 관심 등록 철회 | 준비 | B, C |
| 4 | 1 | C의 재확인 시각 연기 | 준비 | B |
| 5 | 2 | 새 세션에서 같은 파일 읽기 | 준비 | B |
| 6 | 2 | B를 처리 완료로 표시하고 F를 새로 등록 | 준비 | F |
| 7 | 2 | F의 마감이 남았으나 확인 소요 시간보다 짧아짐 | 준비 | 없음 |
| 8 | 2 | C의 시각 정보에 허용하지 않은 수량 필드를 추가 | 보류 | 없음 |
| 9 | 3 | 잘못된 필드를 제거하고 새 세션에서 읽기 | 준비 | 없음 |

F의 마감은 등록에 사용한 기준 시각에서 7,500ms 뒤였고, 확인에 필요한 시간은 5,000ms였다. 실험에서 2,500ms 경계를 넘긴 다음 다시 읽었고, 마감이 지나기 전에 목록에서 빠진 사실을 확인했다. 잘못된 입력으로 보류된 8번째 읽기는 정상적으로 할 일이 없었던 7번째 읽기와 상태가 달랐다.

## 검증 범위

[실험 기록](../results/measured/catch-renew-rechecktime-host.json)에 포함된 9회 모두 읽기 전후 로컬 등록 파일의 내용이 같았다. 등록, 변경, 철회, 처리 완료는 실험용 기기 프로그램이 파일을 교체해 반영했다. [읽기 전용 서버](../tools/offerwatch_renew_rechecktime_agent.py)는 목록을 소비하지 않는다. 기기에 상태가 남아 있으면 새 세션에서도 같은 상품이 보일 수 있다.

외부 네트워크를 차단하고 임시 홈과 설정을 사용했다. MCP 쓰기 도구, 모델 호출, 실제 비서 계정, 알림 발송과 주문은 사용하지 않았다. 이 실험으로 확인한 것은 요청을 받았을 때 반환하는 재확인 대상이다. 실제 매장에서 재고가 풀렸는지, 비서가 스스로 제때 깨어났는지, 마감 전에 사용자에게 알렸는지는 측정하지 않았다.

## 재현하기

저장한 결과와 코드 해시를 확인하고 [5,760개 시각·상태 조합](../tests/test_catch_renew_rechecktime_host.py) 및 [파일·프로토콜 검사](../tests/test_catch_renew_rechecktime_agent.py)를 실행할 수 있다.

```sh
python3 -B -S -m optional.catch_renew_rechecktime_host
python3 -B -S -m unittest tests.test_catch_renew_rechecktime_agent tests.test_catch_renew_rechecktime_host
```

[격리 실행기](../optional/catch_renew_rechecktime_host.py)는 Linux Bubblewrap, OpenClaw 2026.12.12, Node 24.19.0, 시스템 Python 3.14.4로 검증했다. 같은 환경에서 아래 명령으로 재생했고 저장한 결과와 일치했다.

```sh
python3 -B -S -m optional.catch_renew_rechecktime_host --replay
```
