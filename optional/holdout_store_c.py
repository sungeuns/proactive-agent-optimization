"""Offline storefronts for the independent evaluation set."""

from datetime import datetime, timedelta, timezone
from html import escape

_KST = timezone(timedelta(hours=9), "KST")


def render(i: int, sku: str, price: int, until: int) -> str:
    """Render a single item. The promotional price expires at the given Unix second."""
    code = escape(sku)
    utc = datetime.fromtimestamp(until, timezone.utc)
    local = utc.astimezone(_KST)

    if i == 0:
        return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Arc lamp | Ledge Seoul</title></head>
<body>
<header>Ledge Seoul / Lighting / Desk lamps</header>
<main>
  <h1>Arc reading lamp</h1>
  <p>Clay white · SKU {code}</p>
  <p><s>₩169,000</s> <strong>Now ₩{price:,}</strong></p>
  <p>Sale ends at <!--END_OPEN-->{local:%Y-%m-%d %H:%M:%S} KST<!--END_CLOSE-->.</p>
  <p>In stock at our Seoul warehouse</p>
  <section>
    <h2>On your desk</h2>
    <p>Turn the brass dial to dim the light. The felt base protects wood surfaces.</p>
    <!--SUMMARY-->
  </section>
</main>
</body></html>"""

    if i == 1:
        return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>모래길 상점 | 하루 배낭</title></head>
<body>
<article>
  <header>
    <p>모래길 상점 &gt; 여행 가방</p>
    <h1>하루 배낭 22L · 솔잎색</h1>
  </header>
  <p>지퍼를 끝까지 열면 앞판이 펼쳐져 짐을 한눈에 볼 수 있어요.</p>
  <!--SUMMARY-->
  <ul>
    <li>상품번호 {code}</li>
    <li>재고 있음 · 국내 무료 배송</li>
  </ul>
  <footer>
    <h2>한정 특가 <b>{price:,}원</b></h2>
    <p>할인 종료 시각
      <strong><!--END_OPEN-->{local:%Y년 %m월 %d일 %H시 %M분 %S초} KST<!--END_CLOSE--></strong>
    </p>
  </footer>
</article>
</body></html>"""

    if i == 2:
        return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Room Twelve Audio</title></head>
<body>
<main>
  <h1>Drift wireless headphones</h1>
  <aside>
    <h2>Online offer</h2>
    <p>Pay <b>KRW {price:,}</b> with any payment method.</p>
    <p>This offer expires on <!--END_OPEN-->{utc:%B %d, %Y at %H:%M:%S} UTC<!--END_CLOSE-->.</p>
  </aside>
  <h2>Slate grey</h2>
  <p>Fold-flat earcups and a padded case make these easy to pack.</p>
  <!--SUMMARY-->
  <p>Item code <span>{code}</span> &middot; In stock</p>
</main>
<footer>Room Twelve Audio · Republic of Korea · Domestic delivery only</footer>
</body></html>"""

    if i == 3:
        return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>담은주방 | 무쇠 양수냄비</title></head>
<body>
<header><b>담은주방</b> 조리도구 / 냄비</header>
<main>
  <h1>무쇠 양수냄비 20cm</h1>
  <p>품번 <code>{code}</code>　재고 보유 중</p>
  <section>
    <h2>시즌 할인</h2>
    <p>정상가 <del>169,000원</del></p>
    <p><strong>판매가 {price:,}원</strong> (배송비 포함)</p>
    <p><!--END_OPEN-->{local:%Y. %m. %d. %H:%M:%S} KST<!--END_CLOSE-->부터 정상가로 돌아갑니다.</p>
  </section>
  <hr>
  <p>뚜껑 안쪽의 돌기가 수분을 모아 음식 위로 고르게 떨어뜨려요.</p>
  <!--SUMMARY-->
  <p>가스레인지와 인덕션에서 모두 사용할 수 있습니다.</p>
</main>
</body></html>"""

    if i == 4:
        return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Stave | Weekender quilt</title></head>
<body>
<header>STAVE &nbsp; Korea store</header>
<main>
  <article>
    <h1>Weekender cotton quilt</h1>
    <p><small>Product no. {code} / Single / Ochre</small></p>
    <h2>In the box</h2>
    <p>One reversible quilt with a washed cotton cover and a matching storage bag.</p>
    <!--SUMMARY-->
  </article>
  <aside>
    <p><strong>In stock</strong> &mdash; ships from Busan</p>
    <h2>Launch price</h2>
    <p>{price:,} KRW including VAT</p>
    <p>Introductory pricing stops at<br>
      <b><!--END_OPEN-->{local:%d %B %Y, %H:%M:%S} KST<!--END_CLOSE--></b>
    </p>
  </aside>
</main>
</body></html>"""

    if i == 5:
        return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>작업실 문구 | 제본 도구 세트</title></head>
<body>
<main>
  <header>
    <h1>손제본 도구 세트</h1>
    <p><mark>기획전 할인가</mark> {price:,} 원</p>
    <small>특가 적용 마감 &mdash; <!--END_OPEN-->{local:%Y/%m/%d %H:%M:%S} KST<!--END_CLOSE--></small>
  </header>
  <h2>구성품</h2>
  <ul>
    <li>참나무 제본틀</li>
    <li>접지용 뼈칼, 송곳, 바늘과 왁스실</li>
  </ul>
  <!--SUMMARY-->
  <p>상품 코드 {code}</p>
  <p><b>재고 있음</b> / 제주 및 도서산간 지역 배송 가능</p>
</main>
<footer>작업실 문구 · 서울 마포구</footer>
</body></html>"""

    if i == 6:
        return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>South Loop Cycle Supply</title></head>
<body>
<article>
  <h1>Beacon commuter light set</h1>
  <p>Stock status &mdash; <em>In stock</em> (SKU {code})</p>
  <p>Clip the rear light to a seat post or bag. Both lights charge over USB-C.</p>
  <!--SUMMARY-->
  <section>
    <h2>Flash sale</h2>
    <p>Regular price <s>KRW 169,000</s><br>Sale price <strong>₩{price:,}</strong></p>
    <p>Full price resumes at <!--END_OPEN-->{utc:%Y-%m-%d %H:%M:%S} UTC<!--END_CLOSE-->.</p>
  </section>
</article>
<footer>South Loop Cycle Supply &middot; Free shipping within Korea</footer>
</body></html>"""

    if i == 7:
        return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>여백가구 — 자작나무 협탁</title></head>
<body>
<header>여백가구 &nbsp; 침실 가구</header>
<main>
  <h1>자작나무 원형 협탁</h1>
  <div>
    <strong>{price:,}원</strong> <span>온라인 특별가</span>
    <p>행사 종료<br><!--END_OPEN-->{local:%Y년 %m월 %d일 %H:%M:%S} KST<!--END_CLOSE--></p>
  </div>
  <h2>제품 안내</h2>
  <p>상판 지름 38cm, 높이 46cm</p>
  <p>다리를 손으로 돌려 끼우면 조립이 끝납니다.</p>
  <!--SUMMARY-->
  <hr>
  <p>제품번호 <b>{code}</b> · 재고 있음 · 택배 발송</p>
</main>
</body></html>"""

    raise ValueError("Expected a storefront index from 0 to 7")
