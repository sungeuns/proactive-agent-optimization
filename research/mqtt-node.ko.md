# 개인 자동화가 중단된 사이 쿠폰이 철회되면

2026년 12월 26일. [사전 계획과 후속 대조](mqtt-node-plan.ko.md)대로 합성 상품 하나를 정식 Node-RED MQTT In 노드로 구독했다. **판매자가 철회 판을 지우면 처음 보는 옛 할인을 구별하기 어렵다.** 판매자는 철회를 새 판으로 남기고, 에이전트는 처리한 가장 높은 판을 저장하고, 복귀 시 기준 판을 확인할 수 없으면 제안을 보류하는 조합이 이 사례를 막았다.

## 한 번의 측정과 별도 재현

각 행마다 독립된 Mosquitto를 띄웠다. MQTT 3.1.1, QoS 1, clean session, 같은 주제, 구독 때마다 새 Node-RED 프로세스를 사용했다. 각 행에서 브로커는 계속 살아 있었다. 실시간 및 보관 발행을 합쳐 62회, 구독 승인 24회, 함수 출력 54회다. 똑같은 실측을 다시 실행해 세 결과 파일과 바이트 단위로 일치했다. 재현 수는 아래에 더하지 않았다.

| 대조 | 구독 | 발행 | 출력 | 재확인 후보 | 의도하지 않은 후보 |
|---|---:|---:|---:|---:|---|
| [기본 메모리](../results/mqtt-node.json) | 6 | 22 | 19 | 8 | 재시작 중복 2판, 역순 7판 |
| [정상 종료와 파일 저장](../results/mqtt-node.json) | 6 | 22 | 19 | 6 | 없음 |
| [강제 종료와 철회 삭제](../results/mqtt-node-restart.json) | 6 | 9 | 8 | 4 | 재시작 중복 2판, 철회된 3판 |
| [쓰기 완료와 기준 판 확인](../results/mqtt-node-checkpoint.json) | 6 | 9 | 8 | 2 | 없음 |

첫 두 행과 마지막 두 행은 입력이 다르다. 마지막 행은 실패를 본 뒤 같은 시나리오에서 개선을 확인했다. 통계적 우위나 실제 알림률을 추정할 수 없다.

- 구독 전 1판과 2판을 보관하면 2판만 왔다. 연결 중에는 저장 발행이어도 수신 측 retained가 false였다. 이 값으로 발행자의 저장 여부를 판별하면 안 된다.
- 중단 중 7판 할인, 8판 철회, 비저장 9판을 보내면 복귀 시 8판만 왔다. 9판을 저장 발행한 뒤 다시 구독하면 9판이 왔다.
- 빈 값으로 보관분을 삭제하면 연결 중에는 unknown이 나왔다. 중단 중이면 복귀 뒤 수신 자체가 없었다. 구독 승인 로그 뒤 250ms를 관찰하고 다음 발행이 도착하는지 확인했다. 원자료의 null에는 구독자가 없는 동안의 발행도 포함된다.
- 기본 메모리는 정상 재시작 때도 판을 잊었다. 파일 캐시 기록 간격을 1초로 줄이면 정상 종료 때는 충분했다. 그러나 2판 출력 직후 임시 프로세스를 강제 종료하면 파일에는 1판이 남아 2판이 다시 나왔다. 쓰기 확인 후 종료하면 재발하지 않았다. 파일에서 읽은 판 순서는 1, 1, 2, 6이었다.
- 중단 중 3판 할인과 4판 철회까지 지우면 뒤늦은 비저장 3판이 파일의 2판보다 높아 후보가 됐다. 5판 할인과 6판 철회 중 철회를 남기면 늦은 5판을 막았다.
- [보완 예시](../examples/mqtt-node/README.ko.md)는 캐시 없는 저장 완료 뒤 출력하며 새 프로세스에서 보관된 기준 판을 받기 전에는 일반 할인을 보류한다. 파일에서 읽은 판은 1, 2, 2, 6이었다. 보관 공지가 없는 발행자의 정상 할인도 놓칠 수 있다. 쓰기 직후 출력 전에 죽어도 후보를 놓칠 수 있다. 저장 완료 콜백은 전원 장애 내구성 보장이 아니다. 연결만 재수립하는 경우, 브로커 재시작, 여러 게시자의 충돌, 위조, 실제 장바구니와 알림은 시험하지 않았다.

## 재현

오프라인 검산기는 실행기와 별개로 기대하는 각 판·금액·수신 여부와 예시 파일 해시를 대조한다.

```sh
python3 -B -m optional.mqtt_node
python3 -B -m unittest discover -s tests -p test_mqtt_node.py
```

실측은 Linux x86_64의 개인 임시 환경, 일반 사용자, Node v24.19.0에서 수행했다. 임시 경로 아래에 Mosquitto 2.0.22와 같은 버전의 클라이언트, 라이브러리 및 의존성을 Debian 패키지에서 풀고 그 usr 경로를 USR로 지정한다. npm 패키지 준비에만 레지스트리가 필요하다. Node-RED와 공식 노드가 5.0.12, mqtt가 5.15.2였으며 하위 의존성이 달라지면 검산이 실패할 수 있다.

```sh
tmp=$(mktemp -d /tmp/ow-mqttnode-XXXXXXXX)
env HOME="$tmp" npm --cache="$tmp/cache" --prefix="$tmp" --userconfig=/dev/null --no-audit --no-fund --no-update-notifier install --ignore-scripts --omit=optional --save-exact node-red@5.0.12
for mode in '' --holdout --checkpoint
do
  python3 -B -m optional.mqtt_node_lab --usr "${USR:?}" --modules "$tmp/node_modules" --verify $mode || exit 1
done
```

[실행기](../optional/mqtt_node_lab.py)는 비영속 브로커를 127.0.0.1 임시 포트에 띄우고 [내장 실행 코드](../optional/mqtt_node_lab.cjs)는 편집기, HTTP 서버, 원격 측정, 자동 설치를 끄고 해당 포트로만 TCP 연결을 허용한다. 강제 종료 시점은 스케줄링에 따라 달라질 수 있다. 재현 명령은 원자료를 덮어쓰지 않는다.

[Node-RED 공식 배포 안내](https://nodered.org/docs/getting-started/local)와 [내장 실행](https://nodered.org/docs/user-guide/runtime/embedding), [저장소](https://nodered.org/docs/user-guide/context), [함수의 비동기 처리](https://nodered.org/docs/user-guide/writing-functions)를 참조했다. 구독과 저장 삭제 동작은 [공식 MQTT 예제](https://cookbook.nodered.org/mqtt/publish-retained-message)와 [Mosquitto 발행 도구](https://mosquitto.org/man/mosquitto_pub-1.html)에서 확인했다.
