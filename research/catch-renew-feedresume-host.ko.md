# FeedResume · 새 글을 발견한 직후 비서가 멈추면

**재시작 시 새 글 수가 0이어도 미처리 글은 남아 있을 수 있습니다.** [NowFeed에서 사용한 구독기](catch-renew-nowfeed-adoption.ko.md)를 다시 실행해 보니 Blogwatcher의 미독 목록에는 할인 공지가 네 장면 모두 남았습니다. Hermes의 감시 스크립트는 같은 글을 다시 출력하지 않았습니다. 별도 읽기 도구로 피드에 남은 글을 찾을 수 있었고, 찾은 뒤에도 최신 금액을 다시 확인해야 했습니다.

## 새로 발견한 글, 처리할 글, 지금 유효한 글

제1호 정상가 289,000원을 등록한 뒤 제2호 279,400원을 게시했습니다. 각 구독기에서 제2호를 발견한 뒤 **비서 처리기에는 출력을 전달하지 않았습니다.** 이후 같은 임시 상태에서 도구를 새 프로세스로 다시 열었습니다. 한도는 28만 원입니다. 표의 번호는 공지 순번이고, 미독 목록은 비교를 위해 로컬 글 번호로 정렬했습니다.

| 재시작할 때 피드에 남은 공지 | Blogwatcher 미독 | 먼저 읽음 처리한 미독 | Hermes 감시 출력 | Hermes 최근 글 | 제2호를 다시 써도 되는가 |
|---|---|---|---|---|---|
| 2호 그대로 | 2 | 없음 | 없음 | 2 | 현재도 같은 금액 |
| 정상가 복귀, 3호만 | 2, 3 | 3 | 3 | 3 | 종료됨 |
| 정상가 복귀, 3호와 2호 | 2, 3 | 3 | 3 | 3, 2 | 종료됨 |
| 277,480원으로 추가 인하, 3호만 | 2, 3 | 3 | 3 | 3 | 3호 금액으로 판단 |

**처리 전 중단**과 **발견 전 중단**을 따로 봤습니다. 제2호 스캔 자체를 건너뛴 별도 Blogwatcher는 최신 한 건만 남은 피드에서 사라진 제2호를 복원하지 못했습니다. 두 글을 보관하면 둘 다 읽었습니다. 이때 로컬 2번 글이 판매자 3호이고 로컬 3번 글이 판매자 2호였습니다. 판매자 순번을 그대로 읽음 명령에 넘기면 다른 글을 처리할 수 있습니다.

## 기존 도구를 먼저 활용하는 방법

- [OpenClaw의 Blogwatcher 스킬](https://raw.githubusercontent.com/openclaw/openclaw/main/skills/blogwatcher/SKILL.md)에서 쓰는 [Blogwatcher 원본 명령](https://github.com/Hyaxia/blogwatcher#viewing-articles)은 새 글을 미독 상태로 보관합니다. `scan`의 새 글 수와 무관하게 `articles`를 조회하세요. 두 번 조회해도 미독 상태가 유지됐고, 제2호만 `read`하면 제3호는 남았습니다. 처리 완료 뒤 다시 스캔한 네 장면 모두 미독 0건이었습니다. 반대로 `read-all`은 나중 글까지 없앴습니다. 먼저 읽음으로 바꾼 경우에도 `articles --all`에서 찾아 `unread`로 복원할 수 있었습니다. 읽음 표시만으로 어느 글의 후속 처리가 끝났는지 구별할 수는 없습니다.
- [Hermes Watchers](https://hermes-agent.nousresearch.com/docs/user-guide/skills/optional/devops/devops-watchers)의 [실행 순서](https://raw.githubusercontent.com/NousResearch/hermes-agent/main/optional-skills/devops/watchers/scripts/watch_rss.py)를 보면 새 ID를 저장한 뒤 출력합니다. 네 장면 모두 중단 당시 이미 제2호가 기록돼 있었습니다. 재시작 때 [RSS Feeds의 일회성 읽기](https://hermesagent.com/docs/user-guide/skills/optional/research/research-rss-feeds)로 최근 글을 함께 읽으면, 원문이 남은 두 장면에서 제2호를 찾았습니다. 두 글이 남은 경우에도 `--limit 1`은 제3호만 읽었습니다. 같은 최근 글을 다시 읽으면 매번 그대로 나오므로 완료 기록과 대조하세요. 이 결과는 시험한 스크립트 두 개에 한정합니다.
- **도입 제안**은 처리할 공지의 출처와 판매자 순번을 기기의 지속 저장소에 기록한 다음 그 글만 읽음으로 바꾸는 것입니다. 재시작 때 미처리 목록과 최신 공지를 대조하고 사용자 동의·한도·구매 가능 합계·기한을 다시 확인하세요. 종료된 가격은 소급 표시하지 않습니다. 글의 발견, 읽음, 판단 완료, 실제 화면 노출은 별개입니다. 동시에 둘이 처리하거나 표시 직후 완료 기록을 남기지 못하는 경우의 중복까지 이 실험으로 검증하지 않았습니다.

## 재현

[시험 코드](../optional/catch_renew_feedresume_host.py) · [고정 관측값](../results/measured/catch-renew-feedresume-host.json) · [변조 검사](../tests/test_catch_renew_feedresume_host.py)

~~~sh
python3 -B -S -m optional.catch_renew_feedresume_host
python3 -B -S -m unittest tests.test_catch_renew_feedresume_host
~~~

기본 명령은 설치본이나 네트워크 없이 검산합니다. 원래 경로에 동일한 해시의 실행 파일과 스크립트가 있으면 첫 명령에 `--live`를 붙여 재실행할 수 있습니다. 실습의 핵심 호출은 아래와 같습니다. 시험 코드가 임시 홈과 루프백 피드를 만들고 실행하므로 개인 프로필에서 직접 따라 할 필요는 없습니다.

~~~sh
blogwatcher scan watch
blogwatcher articles
blogwatcher articles --all
blogwatcher read 2
blogwatcher unread 2
python3 -I -B -S watch_rss.py --name trial --url "$LOCAL_ATOM" --timeout 4
python3 -I -B -S feed.py read "$LOCAL_ATOM" --json --limit 20
~~~

구독기 프로세스와 로컬 HTTP는 실제로 실행했고, 할인 합계와 만료는 합성 자료로 판정했습니다. 비서의 처리 전 중단은 관측기가 출력만 수집하고 후속 처리를 생략하는 방식으로 구현했습니다. 저장 도중 전원 차단, 실제 매장 조회, 운영 프로필, 게이트웨이, 사용자 알림과 구매는 포함하지 않았습니다. 네 장면의 비율은 일반 사용자의 성공 확률을 뜻하지 않습니다.
