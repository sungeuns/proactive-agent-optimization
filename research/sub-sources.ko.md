# 기업의 공개 소식에서 WebSub 구독 경로를 찾을 수 있을까

2026년 12월 26일 · [선정 계획](sub-sources-plan.ko.md) · [결과](../results/sub-sources.json) · [판독기](../optional/sub_sources.py) · [검사](../tests/test_sub_sources.py)

**확인한 RSS 피드 4개 모두 원본 주소를 표시했지만 중계 주소까지 함께 표시한 것은 WordPress.com 블로그 1개였다.** 그 피드에는 WebSub와 무관한 HTTP Link 헤더도 있었다. 따라서 HTTP 헤더가 있으면 본문 확인을 생략하는 방식에서는 결과가 0개로 바뀌었다.

이 결과는 판매자 연동과 관련 있는 기업 소식 페이지 다섯 곳을 지정해 확인한 소규모 관측이다. 개별 상점, 할인 페이지나 전체 블로그의 보급률로 확대할 수 없다. 원본 주소와 중계 주소를 표시한 문서에서도 실제 구독·갱신·쿠폰 변경 전파는 확인하지 않았다. 공식 공개 문서를 읽었고 중계 서버·콜백·개인 기록에 접근하거나 구독을 신청하지 않았다.

## 페이지에서 피드까지

한국 시각 2026년 12월 26일 14시 24~25분경 각 HTML에서 마지막 응답의 Link 헤더와 head의 link 요소를 확인했다. 피드는 댓글 피드를 빼고 RSS·Atom 형식의 첫 일반 대체 링크를 택했다. HTML 5개 중 3개에서 대체 피드가 나왔다. 사후에 Shopify 본문의 명시적 RSS 링크를 통해 한 건을 추가했다. 대체 피드가 없을 때 주소를 추측하지 않았다.

|읽은 HTML|head의 일반 RSS·Atom 대체 링크 수|선택한 공개 피드|피드 HTTP Link 헤더|피드의 Atom self / hub 수|
|---|---:|---|---|---:|
|[WooCommerce 개발자 소식](https://developer.woocommerce.com/)|1|[개발자 RSS](https://developer.woocommerce.com/feed/)|있음, 두 관계 없음|1 / 0|
|[Shopify 개발자 변경 기록](https://shopify.dev/changelog)|0|[본문이 연결한 RSS](https://shopify.dev/changelog/feed.xml)|없음|1 / 0|
|[WordPress.com 블로그](https://wordpress.com/blog/)|1|[블로그 RSS](https://wordpress.com/blog/feed/)|있음, 두 관계 없음|1 / 1|
|[GitHub 변경 기록](https://github.blog/changelog/)|2|[전체 블로그 RSS](https://blog.github.com/feed/)|없음|1 / 0|
|[Google 검색 개발자 블로그](https://developers.google.com/search/blog)|0|선정 안 됨|관측 안 함|관측 안 함|

- GitHub의 첫 피드는 전체 블로그이고 두 번째가 변경 기록 전용이었다. 한 발행처에서 여러 피드를 읽지 않기 위해 계획대로 첫 번째만 확인했다. 어떤 피드를 발견했는지와 그 피드의 내용이 구매자의 관심 대상인지도 따로 판단해야 한다.
- Shopify의 XML 응답 형식은 `application/xml`이고 루트는 RSS였다. RSS 전용 MIME 형식만 허용하면 이 문서를 제외하게 된다. Google 행에서 확인한 것은 정해진 HTML 경로에 대체 피드가 표시되지 않았다는 사실까지다.
- 네 RSS 모두 채널 바로 아래 Atom 네임스페이스의 self가 한 개씩 있었으며 마지막 응답 주소와 같았다. WordPress.com 피드의 hub도 HTTPS였다. 중계 주소에 쿼리가 있어 주소 자체는 기록하지 않았다. 쿼리가 있는 주소를 일괄 제외하면 이 한 건도 남지 않는다.

## 헤더 우선 판독에서 결과가 달라진 이유

[W3C WebSub 4절](https://www.w3.org/TR/websub/#discovery)은 구독할 원본 주소(self)와 발행자가 지정한 중계 주소(hub)를 확인할 때 HTTP Link 헤더를 먼저 확인하도록 정한다. 헤더가 없는 경우 XML 피드나 HTML의 내장 링크를 확인한다. [W3C의 본문 범위 주의사항](https://www.w3.org/TR/websub/#security-considerations)도 고려해 HTML은 head만, XML은 채널 또는 피드의 바로 아래 Atom 링크만 검사했다. 게시글 안의 링크와 RSS의 일반 페이지 링크는 세지 않았다.

|관측 단위|분모|HTTP에 두 관계 모두|본문에 두 관계 모두|Link 헤더가 있으면 본문 생략|WebSub 관계가 없으면 본문도 확인|
|---|---:|---:|---:|---:|---:|
|처음 고른 HTML|5|0|0|0|0|
|head에서 선택한 각 발행처의 첫 피드|3|0|1|0|1|
|Shopify 일반 링크까지 포함한 피드|4|0|1|0|1|

마지막 두 피드 표본은 세 건이 겹친다. 합산하지 않는다. 세 경로 중 어느 경우든 한 곳에 self가 정확히 하나, hub가 하나 이상 있어야 쌍으로 셌다. WebSub와 관계없는 Link 헤더만 있다면 본문을 확인하는 방식은 호환성을 알아보기 위한 추가 비교다. 헤더에 self만 있고 본문에 hub만 있는 식의 혼합은 허용하지 않았다. 두 판독 방식의 차이는 구독 성공률이 아니다.

## 판매자와 에이전트의 다음 확인 항목

판매자는 실제 가격·배송·판 번호가 바뀔 때 갱신되는 전용 문서를 지정하고, HTTP와 본문에 같은 주소 쌍을 표시하면 두 해석의 차이를 줄일 수 있다. 블로그를 운영하는 판매자도 게시물만 발행되는 경로와 실제 상품 변경이 공지되는 경로를 구분해야 한다. 에이전트는 사용자가 승인한 주제와 발행처인지 먼저 판단한다. 관련 관계가 없는 경우에는 예정된 재확인을 유지한다. 경로를 발견했을 때도 확인 요청이 검증되고 첫 동기화가 끝날 때까지 기존 경로를 중지하지 않는 편이 적절하다.

## 재현과 한계

판독기는 네트워크를 사용하지 않는다. 관측에 쓴 각 문서의 파일명은 `woo`, `shopify`, `wordpress`, `github`, `search`이고 피드 4개는 각 이름 뒤에 `-feed`를 붙인다. 본문은 `.body`, 응답 상태·Content-Type·Link 행과 마지막 URL 한 줄은 `.meta`로 분리한다. 최종 응답이 200이고 관측 주소와 일치해야 한다. 아래는 한 문서의 수집 형식이다. 자동 구독과 목록 순회는 포함하지 않는다.

```sh
curl -sSL --max-time 14 --max-filesize 3500000 --proto '=https' --proto-redir '=https' --max-redirs 2 --compressed -D - -w 'Final: %{url_effective}\n' -o /tmp/wordpress.body 'https://wordpress.com/blog/' | grep -Ei '^(HTTP/|link:|content-type:|Final:)' > /tmp/wordpress.meta
python3 -B -m optional.sub_sources /tmp
python3 -B -m unittest discover -s tests -p 'test_sub_sources.py'
```

관측 당시 원문은 저장소에 넣지 않았으므로 공개 사이트가 바뀌면 같은 결과를 보장할 수 없다. 같은 주소·문서 형식에서 새 관계 개수를 확인할 때는 `--observe`를 붙인다. 원본 헤더와 HTML은 별도 문자열 검사로, 피드는 별도 DOM 판독으로 다시 확인했다. 저장 결과에는 표본 이름과 관계 개수, 일치 여부만 남겼다. 다양한 서비스의 모든 Link 문법과 HTML 구조에 대응하는 범용 구독기는 아니다.
