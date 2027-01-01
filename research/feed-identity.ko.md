# 가격이 바뀌어도 구독기에 새 글로 보일까

**기존 글의 가격과 날짜를 바꿔도 Newsboat 기본 설정에서는 읽은 글로 남았다.** RSS의 `guid` 또는 Atom의 `id`가 달린 글에서 주소까지 바꿔도 결과가 같았다. 반면 별도 식별자를 가진 새 공지를 내면 글 주소가 같아도 새 글로 표시됐다. WordPress에 포함된 SimplePie의 기본 식별자도 같은 구분을 했다.

[관측 기록](../results/feed-identity.json) · [재현 코드](../optional/feed_identity.py) · [SimplePie 실행 코드](../optional/feed_identity.php) · [오프라인 검증](../tests/test_feed_identity.py)

## 같은 글에서 한 가지만 바꾼 결과

평소 가격 105,000원인 `UTC`의 공지를 읽은 상태로 시작했다. 각 행은 독립된 실험이다. 본문 변경 행에서만 가격을 90,000원으로 바꿨다. RSS 2.0과 Atom 1.0의 공통 조건에서 결과가 모두 같았다.

| 두 번째 조회의 변경 | Newsboat 기본 | 내용 변경 감지 | SimplePie 기본 키 | SimplePie 내용 기반 키 |
|---|---|---|---|---|
| 없음 | 유지 | 유지 | 유지 | 유지 |
| 글 식별자만 변경 | 새 글 | 새 글 | 새 키 | 유지 |
| 글 주소만 변경 | 유지 | 유지 | 유지 | 새 키 |
| 제목만 변경 | 유지 | 유지 | 유지 | 새 키 |
| 글 시각만 변경 | 유지 | 유지 | 유지 | 유지 |
| 본문의 가격만 변경 | 유지 | 새 글 | 유지 | 새 키 |

Newsboat 2.38.0에서는 조회마다 새 프로세스로 실제 구독기를 열었다. 전용 SQLite 파일을 계속 사용하고, 각 조회 뒤에는 구독기 자체의 읽음 목록 가져오기 기능으로 읽음 처리했다. 표의 ‘새 글’은 이 상태에서 다음 조회에 읽지 않은 항목이 생겼다는 뜻이다. 두 번째 설정은 [Newsboat의 reset-unread-on-update](https://newsboat.org/releases/2.38/docs/newsboat.html)를 해당 피드에만 켰다. 기본 설정도 글 식별자를 유지한 채 가격을 수정했을 때 저장된 본문은 90,000원으로 바뀌었다.

WordPress 7.2 배포본의 SimplePie 1.9.0에서는 각 문서를 캐시 없이 파싱해 [get_id()와 get_id(true)](https://simplepie.org/wiki/reference/simplepie_item/get_id)를 호출했다. 새 키 여부는 그 조건에서 앞서 나온 값들과 실험 코드가 비교했다. SimplePie에는 이 실험의 읽음 보관함이 없으며, 이 결과를 WordPress 사용자에게 실제로 보낸 알림으로 볼 수 없다.

**RSS에서 선택 사항인 식별자를 생략하면 구독기 간 차이가 생긴다.** 날짜만 바꾸면 Newsboat 기본 설정에서 새 글이 됐지만 SimplePie 기본 키는 유지됐다. 제목 또는 본문 가격만 바꾸면 Newsboat 기본 설정에서는 조용했고 SimplePie 기본 키가 바뀌었다. 주소만 바꾸면 두 방식 모두 달라졌다. [RSS 2.0 사양](https://www.rssboard.org/rss-specification)은 구독기가 `guid`를 새 항목 판단에 사용할 수 있다고 설명한다. [Atom 사양 4.2.6절](https://www.rfc-editor.org/rfc/rfc4287.html#section-4.2.6)은 항목 식별자의 영속성을 정한다. 같은 공지를 수정할 때는 그 공지의 식별자를 유지한다.

## 오래된 내용이 다시 나타난 경우

처음 등록하고 첫 할인 공지, 동일한 사본, 대상 글 누락, 같은 글 재등장, 가격 변경 전 글의 복귀, 첫 할인 공지 복구, 종료 공지, 두 번째 할인 공지, 두 번째 공지의 동일 사본 순으로 읽었다. 두 할인은 모두 90,000원이다. 가격과 시각만 고치는 방식과 각 시작·종료에 별도 공지를 발행하는 방식을 비교했다. 동일한 공지의 재전송은 식별자와 글 주소를 바꾸지 않았다.

| 판매자 표현 | Newsboat 기본에서 처음 읽은 뒤 다시 미확인이 된 시점 | 내용 변경 감지를 켠 경우 |
|---|---|---|
| 글 하나에서 가격과 시각만 변경 | 없음 | 첫 할인, 과거 글 복귀, 복구, 종료, 두 번째 할인 |
| 글 하나에서 주소도 변경 | 없음 | 첫 할인, 과거 글 복귀, 복구, 종료, 두 번째 할인 |
| 각 공지에 새 식별자, 같은 주소 | 첫 할인, 종료, 두 번째 할인 | 첫 할인, 종료, 두 번째 할인 |
| 각 공지에 새 식별자와 고유 주소 | 첫 할인, 종료, 두 번째 할인 | 첫 할인, 종료, 두 번째 할인 |

내용 변경 감지를 켜면 같은 글의 가격 수정을 알아챌 수 있다. 다만 과거 본문 복귀와 복구도 각각 변동으로 처리했다. SimplePie의 내용 기반 키만 사용하는 경우 글 주소와 제목, 본문이 첫 행사와 똑같은 두 번째 행사의 시작을 새 키로 구분하지 못했다.

### 늦게 처음 본 할인은 더 위험하다

후속 시험에서는 첫 할인 공지를 놓쳤다가 종료 공지를 먼저 읽고, 뒤늦게 첫 할인 공지를 받았다. 구독 등록 이후에는 읽음 처리를 보류했다. 고유 식별자와 고유 글 주소를 함께 사용했을 때 **Newsboat의 읽지 않은 할인 글**은 다음과 같았다. 아래 수에는 정상가인 종료 글을 포함하지 않았다.

| 조회에 제공한 항목 | 등록 | 종료 | 과거 할인 | 글 누락 | 종료 재전송 | 글 누락 | 새 할인 | 같은 할인 재전송 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 미확인 할인 글 수 | 0 | 0 | 1 | 1 | 1 | 1 | 2 | 2 |

구독기에서 과거 할인 글이 사라지지 않았다. 두 설정과 두 피드 형식 모두 같은 결과였다. 새 글을 발견한 에이전트는 기존 감시 권한, 해당 상품과 버전, 현재 구매 가능 시간, 장바구니 총액을 따로 확인해야 한다. 공지 하나를 재전송할 때마다 새 식별자를 만들면 같은 내용으로도 새 글이 생긴다. 실제로 별개의 시작·종료 공지를 발행할 때만 고유 식별자와 재사용 가능한 고유 공지 주소를 부여하는 방식을 비교할 가치가 있다.

## 범위와 재현

두 형식의 공통 14가지 조건과 RSS 식별자 생략 7가지를 합쳐 35가지 조건을 검사했다. 합성 XML 198개를 SimplePie에서 파싱하고 Newsboat 두 설정으로 총 396번 다시 읽었다. 전용 로컬 파일과 임시 폴더만 사용했다. 대상 글이 빠져도 별개의 고정 대조 글은 남겼으며 표에서 제외했다. 글의 시각은 RSS `pubDate` 또는 Atom 항목 `updated`이고 Atom 피드 자체의 `updated`는 고정했다. HTTP 캐시, 실제 매장, 구매 가능 여부, 기기 표시, 알림 허용 여부는 이 실험에서 측정하지 않았다. 이 숫자들은 서로 독립적인 고객 표본이 아니다.

일반 검증은 아래 명령으로 실행한다. 외부 바이너리나 원본 패키지가 필요하지 않다.

~~~sh
python3 -B -m unittest discover -s tests -p 'test_feed_identity.py'
~~~

전체 실측은 Linux x86-64에서 [WordPress 7.2 원본과 PHP 준비](woo.md#reproduce)를 끝낸 후 실행한다. 이 시험은 데이터베이스 서버와 WooCommerce 설치를 요구하지 않는다. Ubuntu 26.04에서 아래와 같이 [Newsboat](https://archive.ubuntu.com/ubuntu/pool/universe/n/newsboat/)와 [libstfl](https://archive.ubuntu.com/ubuntu/pool/universe/s/stfl/)을 프로젝트 실험 폴더에만 풀었다. 기본 시스템에서 libcurl-gnutls, libxml2, ncurses, SQLite 등 이 버전의 동적 라이브러리를 제공해야 한다.

~~~sh
mkdir -p artifacts/feed-identity
(
  set -e
  cd artifacts/feed-identity
  curl -fsSL https://archive.ubuntu.com/ubuntu/pool/universe/n/newsboat/newsboat_2.38-0.1_amd64.deb -o newsboat.deb
  curl -fsSL https://archive.ubuntu.com/ubuntu/pool/universe/s/stfl/libstfl0_0.22-6_amd64.deb -o libstfl0.deb
  echo "0e79f1ecf0bc55b2ace2db7a0f0533ae3cd396bfde4ebd1b62542795f7f5f7b5  newsboat.deb" | sha256sum -c -
  echo "f80402a496f8da50541532815c6b95daae6f64d82d5d2d3679d5be5117d1e444  libstfl0.deb" | sha256sum -c -
  dpkg-deb -x newsboat.deb newsboat
  dpkg-deb -x libstfl0.deb newsboat
)
python3 -B -m optional.feed_identity
~~~

마지막 명령은 저장된 결과와 새 관측을 바이트 단위로 비교한다. 새 결과로 교체하려면 `--save`를 덧붙인다.
