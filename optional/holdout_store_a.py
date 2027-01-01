"""Eight synthetic Korean single-product pages, from spare to information-dense."""

from datetime import datetime, timedelta, timezone
from html import escape

_KST = timezone(timedelta(hours=9))


def render(i: int, sku: str, price: int, until: int) -> str:
    """Return a standalone shop page. The sale excludes its end instant."""
    if i not in range(8):
        raise ValueError("expected storefront index 0 through 7")

    code = escape(sku)
    local = datetime.fromtimestamp(until, _KST)
    utc = local.astimezone(timezone.utc)
    stamp = (
        local.strftime("%Y.%m.%d %H:%M:%S KST"),
        local.strftime("%Y년 %m월 %d일 %H:%M:%S (한국 표준시)"),
        utc.strftime("%Y-%m-%d %H:%M:%S UTC"),
        local.strftime("%Y/%m/%d %H:%M:%S KST"),
        local.strftime("%Y-%m-%d %H:%M:%S (KST)"),
        local.strftime("%Y년 %m월 %d일 %H시 %M분 %S초 KST"),
        local.strftime("%Y. %m. %d. %H:%M:%S (KST)"),
        utc.strftime("%Y-%m-%d %H:%M:%S UTC"),
    )[i]
    end = f"<!--END_OPEN-->{stamp}<!--END_CLOSE-->"

    if i == 0:
        title = "결을담다 | 참나무 트레이"
        style = """
        main {max-width:32rem; margin:8vh auto; color:#493820}
        header {letter-spacing:.3em} h1 {font-family:serif}
        hr {border:0; border-top:1px solid #cabbab}
        """
        page = f"""
        <main>
          <header>결을담다</header>
          <h1>참나무 트레이 · 큰 사이즈</h1>
          <p>상품번호 {code} · 재고 있음</p>
          <hr>
          <p>이번 주 판매가 <strong>{price:,}원</strong></p>
          <p>행사 종료 {end}<br>종료 시각 전까지 결제해 주세요.</p>
          <hr>
          <p>한 장의 참나무를 깎고 식물성 오일로 마감했습니다.</p>
          <!--SUMMARY-->
        </main>"""
    elif i == 1:
        title = "소담침구 — 바람 차렵이불"
        style = """
        body {text-align:center; background:#f5f7f9}
        article {max-width:35em; margin:auto; padding:2em; background:white}
        strong {color:#344b69; font-size:1.4em}
        """
        page = f"""
        <header><h2>소담침구</h2></header>
        <article>
          <h1>바람 차렵이불</h1>
          <div>싱글 / 옅은 회색 / 주문 가능</div>
          <small>품번 {code}</small>
          <p>가벼운 순면 이불 한 채입니다. 베개 커버는 구성에 포함되지 않아요.</p>
          <!--SUMMARY-->
          <strong>특별가 {price:,} 원</strong>
          <p>아래 시각 이전에 결제하시면 특별가가 적용됩니다.</p>
          <div>할인 종료 일시 <b>{end}</b></div>
        </article>"""
    elif i == 2:
        title = "다이얼워크 | 조립 키트"
        style = """
        body {background:#172426; color:#e4efea}
        main {max-width:41rem; margin:3rem auto}
        b {font-family:monospace; color:#7be9c6}
        """
        page = f"""
        <main>
          <p>DIALWORK &nbsp; / &nbsp; 키보드 공방</p>
          <h1>미니 숫자패드 조립 키트</h1>
          <b>SKU {code}</b>
          <p>스위치와 키캡이 들어 있는 유선 키트입니다.</p>
          <!--SUMMARY-->
          <p>재고 보유 중</p>
          <h2>출시 기념가 KRW {price}</h2>
          <div>이벤트 종료 <span>{end}</span> (이 시각부터 정상가 적용)</div>
        </main>"""
    elif i == 3:
        title = "주방살림 장터 | 무쇠 전골냄비"
        style = """
        main {max-width:48rem; margin:auto}
        header {background:#812719; color:white; padding:1em}
        table {width:100%; text-align:left; border-collapse:collapse}
        th, td {border-bottom:1px solid #ded9d8; padding:.6em}
        th {background:#fbf6ef} strong {color:#ad3321}
        """
        page = f"""
        <header>주방살림 장터 &gt; 냄비·팬 &gt; 무쇠냄비</header>
        <main>
          <h1>법랑 무쇠 전골냄비 24cm</h1>
          <table>
            <tbody>
              <tr><th>상품 코드</th><td>{code}</td></tr>
              <tr><th>색상</th><td>감청색</td></tr>
              <tr><th>정상가</th><td><del>169,000원</del></td></tr>
              <tr><th>행사 판매가</th><td><strong>{price:,}원</strong></td></tr>
              <tr><th>행사 종료</th><td>{end}</td></tr>
              <tr><th>판매 상태</th><td>재고 있음 · 바로 배송</td></tr>
              <tr><th>배송비</th><td>무료</td></tr>
            </tbody>
          </table>
          <small>행사 종료 시각 이전 결제분에 한해 할인됩니다.</small>
          <section>
            <h2>상품 설명</h2>
            <p>낮고 넓은 몸체에 뚜껑을 더한 전골냄비입니다.</p>
            <!--SUMMARY-->
            <p>가스레인지와 인덕션에서 모두 사용하실 수 있습니다.</p>
          </section>
        </main>"""
    elif i == 4:
        title = "갈피 가죽공방 • 접이식 숄더백"
        style = """
        body {background:#fcfaf2; color:#382e22}
        header, main {max-width:54rem; margin:auto}
        main {display:flex; flex-wrap:wrap; gap:2em}
        article, aside {flex:1 1 20rem}
        aside {padding:1em; background:#f1ebdb}
        dt {font-weight:bold} dd {margin:0 0 1em}
        """
        page = f"""
        <header><p>갈피 가죽공방 &nbsp; / &nbsp; 가방</p></header>
        <main>
          <article>
            <h1>접이식 숄더백</h1>
            <p>밤색 소가죽과 무광 황동 장식을 조합했습니다.</p>
            <!--SUMMARY-->
            <h3>크기와 소재</h3>
            <p>가로 28cm, 세로 22cm. 안감은 면입니다.</p>
            <p>천연 소재의 특성상 표면의 주름과 색이 조금씩 다릅니다.</p>
          </article>
          <aside>
            <dl>
              <dt>제품번호</dt><dd>{code}</dd>
              <dt>재고</dt><dd>구매 가능 (완제품)</dd>
              <dt>시즌 할인가</dt><dd><b>₩{price:,}</b></dd>
            </dl>
            <p>시즌 할인 마감일시<br><em>{end}</em></p>
            <small>표시된 시각부터 할인이 끝납니다.</small>
            <p>결제 후 영업일 기준 이틀 내에 발송합니다.</p>
          </aside>
        </main>"""
    elif i == 5:
        title = "산책상점 | 하이킹 스틱 한 쌍"
        style = """
        main {max-width:45rem; margin:auto}
        header {color:#305647; border-bottom:3px solid}
        .event {padding:.8rem; background:#eaf4ed}
        h2 {font-size:1.2rem} ins {font-weight:bold; text-decoration:none}
        """
        page = f"""
        <main>
          <header><h2>산책상점</h2>등산용품 / 스틱</header>
          <h1>사계절 접이식 하이킹 스틱 한 쌍</h1>
          <div>모델명 {code} &nbsp; | &nbsp; 재고 있음</div>
          <section class="event">
            <h2>주말 산행 기획전</h2>
            <p>소비자가 <s>169,000원</s> &nbsp; 지금 구매가 <ins>{price:,}원</ins></p>
            <p>기획전 종료일시 <strong>{end}</strong></p>
            <small>종료 시각은 할인 기간에 포함되지 않습니다.</small>
          </section>
          <h2>구성품</h2>
          <ul><li>스틱 2개</li><li>고무 보호캡 2개</li><li>보관 주머니</li></ul>
          <h2>상세 소개</h2>
          <p>가방 옆 주머니에 넣기 좋게 세 단으로 접힙니다.</p>
          <!--SUMMARY-->
          <footer>배송비 무료 · 제주 및 도서 지역은 추가 운임 3,000원</footer>
        </main>"""
    elif i == 6:
        title = "다정리빙몰 | 스테인리스 가습기"
        style = """
        body {color:#22324c}
        main, footer {max-width:60rem; margin:auto}
        header {background:#234080; color:white; padding:1rem}
        section {border-top:1px solid #c3cfde; margin-top:1em}
        .offer {background:#edf5ff; padding:1rem}
        .offer strong {font-size:1.4rem; color:#bd321e}
        dt {font-weight:bold} dd {margin-bottom:.6em}
        """
        page = f"""
        <header><b>다정리빙몰</b> &nbsp; 오늘의 특가 &nbsp; 베스트 &nbsp; 신상품 &nbsp; 고객센터</header>
        <main>
          <p>홈 &gt; 생활가전 &gt; 계절가전 &gt; 가습기</p>
          <h1>통세척 스테인리스 가습기 4L</h1>
          <div>상품번호 <b>{code}</b> | 별점 4.8 / 5 | 구매평 132건</div>
          <section class="offer">
            <h2>겨울맞이 단독 특가</h2>
            <div>기존 판매가 <del>169,000원</del></div>
            <div>현재 판매가 <strong>{price:,}원</strong> (부가세 포함)</div>
            <div>특가 종료 일시 <b>{end}</b></div>
            <small>위 시각에 정상 판매가로 변경됩니다. 별도 쿠폰 없이 적용됩니다.</small>
          </section>
          <dl>
            <dt>옵션</dt><dd>화이트 / 기본형 / 재고 있음</dd>
            <dt>판매자</dt><dd>다정리빙 직영</dd>
            <dt>회원 혜택</dt><dd>구매 확정 시 1,000점 적립</dd>
            <dt>배송</dt><dd>전국 무료배송 · 평일 오후 2시 이전 주문 당일 출고</dd>
          </dl>
          <section>
            <h2>상품 상세 정보</h2>
            <p>손이 바닥까지 닿는 넓은 수조에 물을 바로 부어 쓰세요.</p>
            <!--SUMMARY-->
            <ul>
              <li>분리형 물통과 뚜껑</li><li>분무량 세 단계 조절</li>
              <li>본체, 전원 어댑터, 사용 설명서 포함</li>
            </ul>
          </section>
          <section>
            <h2>구매 전 자주 묻는 질문</h2>
            <p>선물 포장이 가능한가요?</p>
            <p>기본 상자에 배송용 외부 상자를 한 겹 더해 발송합니다.</p>
          </section>
          <section><h2>교환 및 반품</h2>
            <p>단순 변심 반품은 왕복 택배비 6,000원이 부과됩니다.</p>
          </section>
        </main>
        <footer>다정리빙몰 상담 시간 평일 09:00~17:00</footer>"""
    else:
        title = "로스터의 선반 | 수동 커피 그라인더"
        style = """
        body {max-width:62rem; margin:auto; color:#3b322e}
        header {border-bottom:2px solid #785233}
        .catalog {display:grid; grid-template-columns:repeat(auto-fit,minmax(18em,1fr)); gap:2em}
        aside {background:#f8f2eb; padding:1em}
        h2 {font-size:1.25rem} th {text-align:left; padding-right:1em}
        footer {border-top:1px solid #b6a69a; padding:1rem}
        """
        page = f"""
        <header><h2>로스터의 선반 · ROASTER'S SHELF</h2>
          <p>원두 &nbsp; 핸드드립 &nbsp; 그라인더 &nbsp; 추출 가이드 &nbsp; 매장 소개</p>
        </header>
        <main>
          <p>도구 / 분쇄기 / 수동</p>
          <h1>여행용 커피 그라인더 — 흑연색</h1>
          <div class="catalog">
            <article>
              <h2>바리스타의 추천</h2>
              <p>하루 한두 잔을 내리는 분을 위한 휴대용 그라인더입니다.</p>
              <!--SUMMARY-->
              <p>다이얼을 돌려 분쇄 입자를 조절할 수 있습니다. 손잡이를 빼면 보관이 간편합니다.</p>
              <h2>제품 사양</h2>
              <table>
                <tr><th>품목 코드</th><td>{code}</td></tr>
                <tr><th>분쇄날</th><td>스테인리스 코니컬 버</td></tr>
                <tr><th>원두 용량</th><td>25g</td></tr>
                <tr><th>무게</th><td>480g</td></tr>
              </table>
            </article>
            <aside>
              <h2>해외 직구 · 원화 결제</h2>
              <p>재고 있음 · 1개 단위 주문</p>
              <p>정상 가격 <s>KRW 169,000</s></p>
              <h3>공동구매 특가 KRW {price:,}</h3>
              <p>공동구매 마감 <br>{end}</p>
              <small>마감 시각 이전에 결제를 마친 주문에만 특가가 적용됩니다.</small>
              <p>관부가세 포함 · 국제 배송비 무료</p>
              <p>발송 후 통상 영업일 기준 5~8일 소요</p>
            </aside>
          </div>
          <section><h2>관리 방법</h2>
            <p>동봉된 청소솔로 커피 가루를 털어 주세요. 물세척은 피해주세요.</p>
            <h2>구매 후기 27건 · 평균 4.7점</h2>
            <blockquote>여행 가방에 넣기 편하고 손에 잘 잡혀요.</blockquote>
            <h2>배송 안내</h2>
            <p>통관을 위해 주문자와 수령인의 이름을 동일하게 입력해주세요.</p>
          </section>
        </main>
        <footer>로스터의 선반 | 이용 안내 | 주문 문의 | 배송 조회</footer>"""

    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
body {{font:16px/1.65 sans-serif; padding:1rem; overflow-wrap:anywhere}}
{style}
</style>
</head>
<body>{page}
</body>
</html>
"""
