# OfferWatch Ack · 공지가 저장되면 그만 보내기

Linux, Python 3.12, 외부 패키지 없음. 한 판매처의 상품 한 개와 수신함 한 개를 신뢰된 로컬 파이프로 연결하는 연구용 도구다. 인터넷 서버나 설치 서비스는 없다. ZIP을 풀 필요 없이 아래 첫 줄로 임시 폴더에서 장애 네 가지를 재현한다.

```bash
python3 -I OfferWatch-Ack.zip demo
```

다섯 판을 정상 처리하면 공지 5회, 저장 회신 5회다. 두 판의 첫 전송이 사라지면 각각 7회와 5회다. 회신 한 번을 잃으면 6회와 6회다. 완전히 끊기면 15번 시도해도 저장된 판은 없다. 데모는 가상 시각을 쓴다.

## 내 컴퓨터에서 한 건 연결하기

ZIP이 있는 디렉터리에서 아래를 한 번에 실행한다. 예제는 가상 상점의 공개 총액 한 줄을 저장하고 다시 읽는다. 개인 가격 한도와 알림 권한은 받지 않는다.

```bash
set -eu
work=$(mktemp -d)
ackzip=OfferWatch-Ack.zip
until_s=$(( $(date +%s) + 600 ))
config=$(printf '{"origin":"https://offerwatch.invalid","product":[11,"LEAD-B"],"until":%s,"interval":2,"attempts":3}' "$until_s")
echo "$config" | python3 -I "$ackzip" start "$work/out" --sender
echo "$config" | python3 -I "$ackzip" start "$work/in" --inbox
t=$(date +%s%3N)
printf '{"origin":"https://offerwatch.invalid","product":[11,"LEAD-B"],"ready":%s,"expires":%s,"total":100000}\n' "$t" "$((t+60000))" | python3 -I "$ackzip" queue "$work/out"
python3 -I "$ackzip" next "$work/out" | python3 -I "$ackzip" store "$work/in" | python3 -I "$ackzip" ack "$work/out"
python3 -I "$ackzip" read "$work/in"
python3 -I "$ackzip" stop "$work/out"
python3 -I "$ackzip" stop "$work/in"
```

## 기존 Bell과 연결할 때

* 운영자가 두 폴더를 새로 만든 뒤에 관측한 공지만 허용한다. 설정의 기한은 Unix 초로 24시간 이내다. 간격 2~3600초, 판마다 1~5회다. 인자는 디렉터리이고 입력은 UTF-8 JSON 한 줄과 LF로 최대 1,024바이트다. 종료 코드 2면 회신으로 간주하지 않는다.
* [Bell](bell.ko.md)의 publish 출력을 queue로 보낸다. 즉시 next를 실행한 뒤, 외부 실행기가 정한 간격마다 다시 호출한다. 출력이 비면 아무것도 전달하지 않는다. 내보내기 전에 시도 수를 저장하므로 그 직후 중단되면 기회를 한 번 쓴다. 같은 판을 다시 넣어도 예산과 기한이 늘어나지 않는다. 새 판은 이전 판을 대체한다.
* next가 출력한 한 줄만 store에 넘긴다. 임시 파일 동기화와 교체, 폴더 동기화가 성공하면 store가 해당 판의 임의 번호만 돌려준다. 그 한 줄만 ack로 보낸다. 카트 결과나 누가 읽었는지에 관한 정보는 회신하지 않는다. 접속 상대와 시각은 중개자가 알 수 있다. 번호는 인증 수단이 아니다. 신뢰되지 않은 채널에 노출하지 않는다.
* 저장할 때와 기기 재시작 때 read의 출력이 있으면 별도 허가로 등록·첫 방문을 끝낸 Bell의 hear로 보낸다. Bell이 자기 카트로 검사한다. read는 지우지 않으며 더 새 판이 덮어쓰기 전에만 복구할 수 있다. 저장 성공은 카트 검사, 화면 표시, 사용자 열람을 보장하지 않는다. 개인 카트 처리 도중의 중단과 디스크 파손은 별도 문제다.
* 실험이 끝나면 두 역할과 Bell 각각 stop을 호출한다. 로컬 파일은 비공개 폴더에 둔다. 시스템 시계와 파일시스템 동기화가 정상인 단일 기기를 가정한다. 사용자마다 상점으로 직접 회신하는 운영 형태는 검증하지 않았다.
