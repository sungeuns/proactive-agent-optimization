# Which price should an agent use?

**Publish the exact discounted amount and confirm it again before delivery.** Rounding down reproduced the prices on all 22 Japanese promotion listings in this comparison. Applying that shortcut to 30,755 other discounted Japanese quotes yielded 71 wrong amounts, including 53 low enough to trigger an alert one yen below the archived price.

[Selection plan and amendment](publisher-plan.md) · [Replay program and reference values](../optional/publisher.py) · [Results](../results/publisher.json) · [Archive manifest](../results/store-prices-inputs.json)

## Publisher versus public listing

Capcom published tax-inclusive prices on [October 2](https://prtimes.com/main/html/rd/p/000006079.000013450.html) and [December 4](https://prtimes.jp/main/html/rd/p/000006201.000013450.html), 2026. We matched every standalone game in the Steam sections to the single app page by title and edition. The dates below start at publication because the discounts were already underway. The end is exclusive, one minute after the final stated minute in Japan. These releases warn that individual periods can change.

| Notice usable from, JST | Until, JST | Standalone apps | Exact at all 3 in-window captures | Same amount after cutoff | Back at list after cutoff |
|---|---|---:|---:|---:|---:|
| Oct 2 14:00 | Oct 9 02:00 | 13 | 13 | 5 | 8 |
| Dec 4 16:03 | Dec 18 03:00 | 9 | 9 | 9 | 0 |

The [archive](https://github.com/scos-lab/steamcozy-prices) records Steam public prices. An exact match requires list price, sale price and discount percentage to agree. All 66 in-window app observations matched and all 22 post-cutoff comparisons were observed. There are only 17 distinct apps. The two publications share five. The storefront and publisher may use a common pricing source. This comparison checks public consistency. It cannot establish checkout availability, the actual instant of a price change, alert delivery or a pre-announcement effect.

The [collector](https://github.com/scos-lab/steamcozy-prices/blob/110aaa2de166c1a62a1256f44dd756ae51ce1b54/collect.py) timestamps the start of each batch. We bound the capture between the run minute and the archive commit. All eight bounds lie on the required side of the relevant cutoff. The December observations begin six days after the notice. For JPY, [Steam reports sen](https://partner.steamgames.com/doc/store/pricing/currencies?language=english), so 100 units represent one yen. An absent or repeated app, unknown price, unexpected currency, fractional yen or free marker supplies no usable quote.

The December publisher cutoff coincided with the [Steam Winter Sale opening](https://partner.steamgames.com/doc/marketing/upcoming_events/2026_winter_sale). All nine published sale amounts appeared again at the first selected post-cutoff snapshot. In October, five matched again, including app 1364780 at ¥1,996. App 1446780 went from ¥399 to ¥3,990. The snapshots leave any intervening changes and campaign attribution unresolved. Expire the old offer and re-evaluate a fresh quote under valid watch permission. Carrying the old price forward would have overstated the savings for eight apps. Assuming prices always revert would have missed fourteen matching amounts.

## A shortcut that fails on other listings

The percent-only estimate multiplies the list price in whole yen by 100 minus the reported percent, then divides by 100. We tested floor, round-half-up and ceiling with integer arithmetic. Across the October and December notices, half-up missed 5/13 and 4/9 respectively at a limit equal to the actual sale price. For example, 25% off ¥4,990 gives ¥3,742.50 by calculation but the advertised payable amount was ¥3,742.

As a follow-up, take each notice's first selected snapshot. Exclude all 17 notice IDs and retain unique, positive Japanese listings below regular price with a discount strictly between 0% and 100%. Each app contributes once per date. These are archive consistency checks, with no separate publisher verification for those listings. The threshold probes are synthetic and concentrate on the decision boundary.

| Method | Wrong on Oct 2 / 25,021 | Wrong on Dec 10 / 5,734 | Missed at exact limit | Incorrect alert at one yen below |
|---|---:|---:|---:|---:|
| Round up | 5,097 | 1,259 | 6,355 | 1 |
| Nearest, halves up | 3,707 | 949 | 4,635 | 21 |
| Round down | 60 | 11 | 18 | 53 |

Rounding down reduced total wrong amounts by a factor of 65.6 relative to half-up while **increasing** the dangerous underestimates from 21 to 53. In the October file app 25900 showed ¥905, 85% off and a final amount of ¥136. Rounding down predicts ¥135. For app 38700 the same rule gives ¥68 for a quoted ¥67. The percentage may itself be rounded. Exact final-price fields avoid this reconstruction error by design.

Using the published amount still leaves stale data risk. Of the 25,021 October quotes, 22 were higher and one lower in the second sample that day. Of the 5,734 December quotes, 258 were higher in the following day's second sample. App 292030 in December went from ¥2,596 to ¥6,490. All selected apps had follow-up observations. The intervals differ, so these counts cannot rank the events by volatility.

## App mapping for manual verification

App links below follow each release's original order after exclusions. The [reference rows](../optional/publisher.py) store integer prices and discount percentages. Titles localize across regions. Each app-level match assumes the archive reports the advertised base product. There are no package numbers or account-specific entitlements in the archive.

* October — [1446780](https://store.steampowered.com/app/1446780/), [1364780](https://store.steampowered.com/app/1364780/), [2246340](https://store.steampowered.com/app/2246340/), [2852190](https://store.steampowered.com/app/2852190/), [3357650](https://store.steampowered.com/app/3357650/), [3764200](https://store.steampowered.com/app/3764200/), [2050650](https://store.steampowered.com/app/2050650/), [2634890](https://store.steampowered.com/app/2634890/), [586200](https://store.steampowered.com/app/586200/?l=japanese), [1685750](https://store.steampowered.com/app/1685750/), [2400430](https://store.steampowered.com/app/2400430/), [761600](https://store.steampowered.com/app/761600/), [3046600](https://store.steampowered.com/app/3046600/).
* December — [2638890](https://store.steampowered.com/app/2638890/), [3357650](https://store.steampowered.com/app/3357650/), [2852190](https://store.steampowered.com/app/2852190/), [3764200](https://store.steampowered.com/app/3764200/), [2246340](https://store.steampowered.com/app/2246340/), [787480](https://store.steampowered.com/app/787480/), [3500390](https://store.steampowered.com/app/3500390/), [2183650](https://store.steampowered.com/app/2183650/), [1364780](https://store.steampowered.com/app/1364780/).

## Reproduction

The [unit tests](../tests/test_publisher.py) use local fixtures and the committed aggregates. For full replay, place the eight CSV files named in the [plan](publisher-plan.md) under `artifacts/steam/`, keeping the archive filenames including the year. Fetch from the [pinned revision](https://github.com/scos-lab/steamcozy-prices/tree/110aaa2de166c1a62a1256f44dd756ae51ce1b54/data) using the manifest paths. The runner verifies each file's SHA-256 digest before reading. It makes no network requests.

```sh
python3 -B -m unittest discover -s tests -p test_publisher.py
python3 -B -m optional.publisher --check
```
