# OfferWatch Stream · 한 공지를 여러 감시가 함께 읽기

Linux와 Python 3.12 이상에서 쓰는 시험 도구다. 별도 패키지와 계정이 필요 없다. 아래 명령은 인터넷에 연결하지 않고 한 명만 새 가격에 해당하는 경우의 처리 후보 수를 보여 준다. 개인별 상태를 확인하는 모의 계산이며 실제 알림 수나 처리 시간은 아니다.

```bash
python3 -I -B OfferWatch-Stream.zip demo
```

## 운영자 한 곳, 같은 상품 한 개

신뢰하는 한 운영자가 여러 감시를 맡고 서로 다른 명시적 승인을 관리하는 상황이다. 각 사용자의 관심 한도와 결과는 운영자가 읽을 수 있다. 독립 고객에게 이 디렉터리나 전체 출력을 공유하지 않는다. 판매자는 공개 공지 한 건과 저장 회신 한 건만 교환한다. 카트는 별도다.

첫 실습은 계정 두 개로 수신함을 만들고 공지 한 건을 저장한 뒤 중단한다. 파일을 푼 디렉터리에서 아래 코드를 한 번에 실행한다. 가상 출처를 사용하고 카트나 외부 네트워크에 연결하지 않는다.

```bash
set -eu
work=$(mktemp -d)
dir=$work/group
zip=OfferWatch-Stream.zip
until_s=$(( $(date +%s) + 600 ))
printf '{"origin":"https://offerwatch.invalid","product":[11,"LEAD-B"],"until":%s}\n' "$until_s" | python3 -I "$zip" start "$dir"
for id in one two; do
  cap=100000
  if [ "$id" = two ]; then cap=99999; fi
  printf '{"origin":"https://offerwatch.invalid","item":[11,"LEAD-B",%s],"budget":4,"interval":2,"until":%s}\n' "$cap" "$until_s" | python3 -I "$zip" join "$dir" "$id" --guest-cart --twice
done
t=$(date +%s%3N)
printf '{"tag":"8bc5af042ed8e3c23ae885100ea22e23","event":{"origin":"https://offerwatch.invalid","product":[11,"LEAD-B"],"ready":%s,"expires":%s,"total":100000}}\n' "$t" "$((t+60000))" | python3 -I "$zip" store "$dir"
python3 -I "$zip" run "$dir" --guest-cart
python3 -I "$zip" stop "$dir" two
python3 -I "$zip" stop "$dir" one
python3 -I "$zip" stop "$dir"
```

이 예시는 두 계정에 대해 unregistered를 출력한다. 첫 비회원 카트 검사를 직접 요청하기 전까지 공개 공지는 기기를 작동시키지 않는다.

## 승인된 격리 매장과 연결할 때

1. 운영자와 사용자가 명시적으로 승인한 HTTPS 시험 매장에만 연결한다. 출처·상품·SKU·기한을 두 설정에서 일치시킨다. 기한은 Unix 초이며 최대 하루다. 비회원 한 개, 원화, 쿠폰 없음, 시험 우편번호 04524가 전제다. 수신함당 최대 1,000개 이름을 둔다. 이름은 영문자로 시작하고 영문·숫자·밑줄·붙임표를 포함한 32자 이하다. 이름과 권한을 판매자 공지로 만들지 않는다.
2. join 뒤 공지를 넣기 전에 `python3 -I "$zip" visit "$dir" --guest-cart`로 기준 카트를 한 번 확인한다. 개인별 승인은 한 번이 기본이고 두 번을 명시적으로 허용했을 때만 --twice를 붙인다. 방문도 예산에 포함된다. 주문은 하지 않는다.
3. [Ack](ack.ko.md)의 next 출력 한 줄을 store 입력으로 넣는다. **판매자에게는 store가 내보낸 한 줄만** 보낸다. 같은 판을 다시 보내도 수명은 늘지 않는다. HTML 경로는 총액 없는 공지와 같은 판의 로컬 파일을 `store "$dir" --page 페이지파일`로 넘긴다. [Counter](counter.ko.md)가 표시한 상품과 확인·만료 시각이 맞는 총액 한 줄을 읽는다. 기존 상품 페이지에서 확인할 수 없으면 변경 사실만 쓴다. 운영자가 파일 출처를 먼저 확인해야 한다. 정해진 Counter 블록과 단락을 확인하며 외부 CSS나 자바스크립트 적용 후의 화면은 판독하지 않는다.
4. 저장 직후와 재시작 때 `python3 -I "$zip" run "$dir" --guest-cart`를 실행한다. 독립 확인이 필요한 감시만 새 카트로 검사한다. --broadcast를 추가하면 모든 유효 감시가 개별적으로 공지를 판정한다. 프로세스당 최대 네 작업을 병렬 실행한다. 모든 사용자 상태를 한 번씩 읽는다. 각 결과의 member는 운영자 내부 이름이다. 출력은 신뢰된 로컬 프로그램에서만 소비하고 alerts 중 유효 기간이 남은 결과만 해당 기기에 전달한다. 기기 한 곳의 오류가 다른 기기를 중단시키지 않는다.
5. wait는 기기 확인 간격 이후에 같은 명령을 호출한다. failed는 기기별 저장소와 카트 권한을 확인한다. 이미 시작한 카트가 실패하면 예산이 사용되고 같은 판에서 다시 시도하지 않을 수 있다. 더 새 공지가 덮기 전에만 이전 판을 처리할 수 있다. 누락이나 동시에 들어온 갱신, 출력 중단을 화면 성공으로 간주하지 않는다.
6. 중단하려면 위 예시처럼 이름별 stop과 그룹 stop을 호출한다. 그룹 중단은 추가 실행을 차단하고 수신함을 비우며 개인 파일은 이름별 stop으로 비운다. 처리 중인 네트워크 요청은 이미 시작됐을 수 있다. 전송 계층 인증, 고객 간 접근 격리와 개인 알림의 실제 전달은 운영 환경에서 별도 검증해야 한다.
