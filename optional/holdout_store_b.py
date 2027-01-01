"""Eight English-language product pages for shoppers in South Korea."""

from datetime import datetime, timedelta, timezone
from html import escape

_SEOUL = timezone(timedelta(hours=9))


def _page(title: str, css: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
* {{ box-sizing: border-box }}
body {{ margin: auto; max-width: 74rem; padding: 3vw; font: 16px/1.5 system-ui, sans-serif; color: #242423 }}
h1,h2 {{ line-height: 1.1 }}
button {{ padding: .9em 2em; border: 0; color: white; background: #232323; font: inherit }}
{css}
</style>
</head>
<body>
{body}
</body>
</html>"""


def render(i: int, sku: str, price: int, until: int) -> str:
    """Render a single item with an exclusive sale cutoff in Unix seconds."""
    code = escape(sku)
    won = f"{price:,}"
    utc = datetime.fromtimestamp(until, timezone.utc)
    local = utc.astimezone(_SEOUL)
    if not 0 <= i < 8:
        raise ValueError("Store index must be between 0 and 7")
    deadline = (
        local.strftime("%Y-%m-%d %H:%M:%S KST"),
        utc.strftime("%d %B %Y, %H:%M:%S UTC"),
        local.strftime("%B %d, %Y at %I:%M:%S %p KST"),
        local.strftime("%a, %d %b %Y %H:%M:%S KST"),
        utc.strftime("%Y-%m-%d %H:%M:%S UTC"),
        local.strftime("%Y/%m/%d %H:%M:%S KST"),
        utc.strftime("%b %d, %Y, %I:%M:%S %p UTC"),
        local.strftime("%A, %B %d, %Y at %H:%M:%S KST"),
    )[i]
    end = f"<!--END_OPEN-->{deadline}<!--END_CLOSE-->"

    # Small shops
    if i == 0:
        return _page(
            "Tide bowl | Haneul Clay",
            """
            body { max-width: 38rem; font-family: Georgia, serif; background: #f9f5ec }
            header { text-align: center; border-bottom: 1px solid; padding: 1em; letter-spacing: .3em }
            h1 { font-weight: normal; font-size: 3rem }
            button { background: #76442d }
            """,
            f"""
            <header>HANEUL CLAY</header>
            <main>
              <h1>Tide bowl</h1>
              <p>A wide stoneware serving bowl in speckled oat glaze. Thrown by hand in Icheon.</p>
              <p>SKU: {code}</p>
              <h2>KRW {won}</h2>
              <p>Sale price valid for orders placed before {end}.</p>
              <!--SUMMARY-->
              <p>In stock</p>
              <button type="button">Add to basket</button>
            </main>""",
        )
    if i == 1:
        return _page(
            "Five Boroughs print — Ink Stand",
            """
            body { background: #f7f7f7; font-family: monospace }
            header { font-size: 1.8rem; border-bottom: 4px solid }
            main { max-width: 42rem; margin: 4em auto; padding: 2em; background: white }
            h2 { color: #2049c4 }
            """,
            f"""
            <header>INK STAND / Print shop</header>
            <main>
              <small>Art prints / City series</small>
              <h1>Five Boroughs</h1>
              <p>Unframed silkscreen on ivory paper, A2</p>
              <div>Item code (SKU) <b>{code}</b></div>
              <div>Availability: In stock</div>
              <h2>Sale · {won} KRW</h2>
              <div>Order before <strong>{end}</strong> for this price.</div>
              <!--SUMMARY-->
              <hr>
              <button type="button">Buy print</button>
            </main>""",
        )
    if i == 2:
        return _page(
            "Plain Weave — Mist scarf",
            """
            body { text-align: center; color: #2a433d }
            header { padding: 1.2em; background: #e2ece8 }
            article { margin: 3rem auto; max-width: 34rem }
            h1 { font: 42px Georgia, serif }
            button { border-radius: 2em; background: #2a433d }
            """,
            f"""
            <header>PLAIN WEAVE &nbsp; · &nbsp; South Korea / KRW</header>
            <main><article>
              <h1>Mist scarf</h1>
              Cloud grey &nbsp; / &nbsp; Pure wool
              <p><small>SKU {code}</small></p>
              <p><strong>₩{won}</strong> including tax</p>
              <p>Our seasonal price applies only before<br>{end}</p>
              <!--SUMMARY-->
              <p>In stock and ready to ship</p>
              <button type="button">Add to bag</button>
            </article></main>""",
        )

    # Department and specialty stores
    if i == 3:
        return _page(
            "Loop 16L daypack | Footpath",
            """
            header,footer { padding: 1em; background: #172e23; color: white }
            main { display: flex; flex-wrap: wrap; gap: 6%; padding: 2rem 0 }
            figure,section { flex: 1 1 22rem; margin: 0 }
            figure { background: #e2e2d9; display: grid; place-items: center; min-height: 22rem }
            figure div { background: #405343; border: 5px solid #283e34; border-radius: 42% 42% 15% 15%;
                         width: 11rem; height: 15rem; padding: 4rem 1rem 0; text-align: center; color: white }
            figure div:after { content: ""; display: block; height: 6rem; border: 2px solid #293a2a; margin-top: 1rem; border-radius: 1rem }
            aside { padding: .8em; background: #fcf0de }
            button { width: 100%; background: #24513a }
            """,
            f"""
            <header><b>FOOTPATH</b> &nbsp; Hiking &nbsp; Travel &nbsp; Accessories</header>
            <p>Home / Packs / Daypacks</p>
            <main>
              <figure aria-label="Forest green pack with a front pocket"><div>FOOTPATH</div></figure>
              <section>
                <h1>Loop 16L daypack</h1>
                <p>Forest green · SKU: {code}</p>
                <p>Regular price <del>KRW 169,000</del></p>
                <h2>Sale price <span>KRW {won}</span></h2>
                <aside>Complete checkout before <b>{end}</b> to get the sale price.</aside>
                <!--SUMMARY-->
                <p>In stock · Free delivery in South Korea</p>
                <button type="button">Add to cart</button>
                <p>Fits a 13-inch laptop. Water-resistant fabric and a removable chest strap.</p>
              </section>
            </main>
            <footer>Shipping &amp; returns &nbsp; | &nbsp; Pack care</footer>""",
        )
    if i == 4:
        return _page(
            "Pocket DAC | Signal Parts",
            """
            body { max-width: 55rem }
            header { font-size: 2em; color: #253762 }
            nav { padding: .7em; background: #253762; color: white }
            table { border-collapse: collapse; width: 100%; margin: 2em 0 }
            td, th { padding: .7em; border-bottom: 1px solid #ccd0d4; text-align: left }
            th { background: #eef1f8; width: 30% }
            button { background: #214480 }
            """,
            f"""
            <header>Signal Parts</header>
            <nav>Catalog &nbsp; / &nbsp; Audio &nbsp; / &nbsp; USB converters</nav>
            <main>
              <h1>Pocket DAC</h1>
              <p>Portable digital audio converter with USB-C input and 3.5 mm headphone output.</p>
              <table>
                <tr><th>SKU</th><td>{code}</td></tr>
                <tr><th>Stock status</th><td>In stock</td></tr>
                <tr><th>Sale price</th><td><strong>{won} KRW</strong> including VAT</td></tr>
                <tr><th>Offer valid before</th><td>{end}</td></tr>
                <tr><th>Delivery</th><td>2–3 business days</td></tr>
              </table>
              <!--SUMMARY-->
              <button type="button">Add to basket</button>
              <h2>In the box</h2>
              <ul><li>Pocket DAC</li><li>Short USB-C cable</li><li>Travel pouch</li></ul>
            </main>""",
        )
    if i == 5:
        return _page(
            "Bedding / Soft stripe throw — Sleepwell",
            """
            body { background: #fcf9f7 }
            header { text-align: center; padding: 1em; color: #794452; font: 2rem Georgia, serif }
            nav { text-align: center; border-block: 1px solid #ccbaba; padding: .6em }
            main { display: grid; grid-template-columns: repeat(auto-fit,minmax(min(100%,21rem),1fr)); gap: 3em; padding-block: 2em }
            figure { margin: 0; min-height: 16rem; background: repeating-linear-gradient(115deg,#eadbc5 0 35px,#9c5761 35px 43px,#f6ecd9 43px 52px) }
            button { background: #753d46 }
            strong { color: #7a3232; font-size: 1.6rem }
            """,
            f"""
            <header>Sleepwell</header>
            <nav>Bed linen &nbsp; / &nbsp; Throws &nbsp; / &nbsp; Bath &nbsp; / &nbsp; Gifts</nav>
            <main>
              <figure aria-label="Rose and cream stripe pattern"></figure>
              <article>
                <small>THE COTTON COLLECTION</small>
                <h1>Soft stripe throw</h1>
                <p>Rose &amp; cream · 130 × 180 cm</p>
                <p>SKU <span>{code}</span> &nbsp; | &nbsp; In stock</p>
                <p><strong>KRW {won}</strong> &nbsp; Was <s>KRW 169,000</s></p>
                <p>Sale orders must be received before <em>{end}</em>.</p>
                <!--SUMMARY-->
                <button type="button">Add to bag</button>
                <h2>Material &amp; care</h2>
                <p>100% cotton. Wash cold with similar colours and dry flat.</p>
              </article>
            </main>""",
        )

    # Larger catalogs
    if i == 6:
        return _page(
            "Arc 65 wireless keyboard — Type Desk Korea",
            """
            header { background: #181f34; color: white; padding: 1rem }
            nav { padding: .5rem; background: #eef1f3 }
            main { display: flex; flex-wrap: wrap; align-items: flex-start; gap: 2rem }
            article { flex: 2 1 23rem }
            aside { flex: 1 1 16rem; border: 1px solid #9aa6ba; padding: 1.4rem; border-radius: .6rem }
            aside h2 { color: #ae3123 }
            button { background: #2350ac; width: 100% }
            dt { font-weight: bold }
            dd { margin: 0 0 .8em }
            footer { border-top: 2px solid #181f34; margin-top: 2rem; padding: 1rem }
            """,
            f"""
            <header><b>TYPE DESK</b> &nbsp; Deliver to South Korea &nbsp; | &nbsp; English &nbsp; | &nbsp; Cart (0)</header>
            <nav>New arrivals &nbsp; Keyboards &nbsp; Switches &nbsp; Keycaps &nbsp; Desk mats &nbsp; Support</nav>
            <p>Shop / Wireless keyboards / Compact</p>
            <main>
              <article>
                <h1>Arc 65 wireless keyboard</h1>
                <p>4.7 out of 5 &nbsp; · &nbsp; 128 reviews &nbsp; · &nbsp; 24 questions</p>
                <p>SKU: <b>{code}</b></p>
                <h2>Specifications</h2>
                <dl>
                  <dt>Layout</dt><dd>US English, 68 keys</dd>
                  <dt>Case and switches</dt><dd>Graphite · Silent linear</dd>
                  <dt>Connectivity</dt><dd>Bluetooth 5.1, USB-C, 2.4 GHz receiver</dd>
                  <dt>Dimensions</dt><dd>315 × 110 × 32 mm</dd>
                </dl>
                <h2>Customer questions</h2>
                <p><b>Does it work over a cable?</b><br>Yes, use the included USB-C cable to type while charging.</p>
              </article>
              <aside>
                <b>Limited offer</b>
                <p>List price <del>169,000 KRW</del></p>
                <h2>Now {won} KRW</h2>
                <p>To qualify, place your order before <strong>{end}</strong>.</p>
                <!--SUMMARY-->
                <hr>
                <p><b>In stock</b> · Ships from Seoul</p>
                <p>Free standard delivery in 1–3 business days</p>
                <button type="button">Add to cart</button>
                <p>Sold by Type Desk Korea</p>
                <small>30-day returns · 12-month manufacturer warranty</small>
              </aside>
            </main>
            <footer>Order tracking &nbsp; Warranty claims &nbsp; Customer service</footer>""",
        )
    return _page(
        "Slow Bar | Ridge hand grinder | Brewing equipment",
        """
        body { background: #fffcf5; color: #342921 }
        header { text-align: center; font: 2.3rem Georgia, serif; margin: 1rem }
        nav,footer { padding: 1em; color: white; background: #463328 }
        section { padding: 1em; background: #f4ebdb; margin-block: 1em }
        .offer { display: flex; flex-wrap: wrap; gap: 1rem; align-items: center; justify-content: space-between }
        .amount { font-size: 1.6rem; color: #7e3116 }
        button { background: #6b3921 }
        .details { display: grid; grid-template-columns: repeat(auto-fit,minmax(min(100%,17rem),1fr)); gap: 1.5rem }
        """,
        f"""
        <header>SLOW BAR</header>
        <nav>Beans &nbsp; / &nbsp; Brewers &nbsp; / &nbsp; Grinders &nbsp; / &nbsp; Workshops &nbsp; / &nbsp; My orders</nav>
        <main>
          <p><small>Home &gt; Brewing equipment &gt; Manual grinders</small></p>
          <h1>Ridge hand grinder</h1>
          <p>★★★★★ &nbsp; 63 verified reviews &nbsp; · &nbsp; SKU <span>{code}</span></p>
          <p>Brushed steel with a walnut handle. A travel grinder for pour-over and immersion brewing.</p>
          <section>
            <div class="offer">
              <div>Seasonal sale<br><b class="amount">KRW {won}</b> incl. VAT</div>
              <div>In stock<br>Quantity: 1</div>
              <button type="button">Add grinder to cart</button>
            </div>
            <p>Sale price applies to purchases completed strictly before <b>{end}</b>.</p>
            <!--SUMMARY-->
          </section>
          <div class="details">
            <article>
              <h2>Technical details</h2>
              <ul><li>38 mm steel burrs</li><li>25 g capacity</li><li>36 settings per turn</li><li>Weight: 480 g</li></ul>
            </article>
            <article>
              <h2>Shipping &amp; returns</h2>
              <p>Free mainland delivery. Island delivery costs an additional KRW 3,000.</p>
              <p>Return unused items within 14 days of delivery.</p>
            </article>
            <article>
              <h2>From our customers</h2>
              <blockquote>“The handle comes off easily, and everything fits inside my travel kit.”</blockquote>
              <p>Min · Verified purchase</p>
            </article>
          </div>
        </main>
        <footer>Slow Bar Seoul &nbsp; | &nbsp; Service hours Mon–Fri 10 am to 5 pm KST</footer>""",
    )
