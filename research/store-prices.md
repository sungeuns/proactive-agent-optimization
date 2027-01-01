# Does a public sale calendar identify a useful time to look?

[Design and follow-up](store-prices-plan.md) · [Source manifest](../results/store-prices-inputs.json) · [Primary results](../results/store-prices.json) · [Follow-up](../results/store-followup.json) · [Korean price check](../docs/discount.ko.html)

**A calendar is useful for planning capacity. It does not identify a buyer's actual discount.** Seasonal windows had many more observed price drops than the earlier comparison periods. A different storefront promotion had almost the same number of new drops as its comparison period. We also found many existing discounts that could be mistaken for further savings.

## Three advertised windows and an earlier comparison

Use the public [SteamCozy price archive](https://github.com/scos-lab/steamcozy-prices/tree/110aaa2de166c1a62a1256f44dd756ae51ce1b54/data) and dates in Valve's [Autumn Sale](https://partner.steamgames.com/doc/marketing/upcoming_events/2026_autumn_sale?l=english), [Black Friday promotion](https://partner.steamgames.com/doc/marketing/upcoming_events?l=english) and [Winter Sale](https://partner.steamgames.com/doc/marketing/upcoming_events/2026_winter_sale) documentation. Black Friday was extra promotion of the discounts page. It had no dedicated festival. The announced platform windows supply no per-item guarantee. A [separate review](publisher.md) compares explicit publisher offers with the archive.

Across 27 scans we read 6,300,065 rows, of which 6,268,729 had positive prices in the expected local currency. Each of the eight markets is a different quote. No exchange-rate conversion or combination of amounts across countries is permitted. The [collector](https://github.com/scos-lab/steamcozy-prices/blob/110aaa2de166c1a62a1256f44dd756ae51ce1b54/collect.py) timestamps the beginning of a scan in UTC. Use the file's start minute and the subsequent sampling commit to bound each observation. Scans spanned approximately 38–88 minutes and the full intervals were on the required side of each boundary. A filename cannot identify the precise minute a particular price changed.

For each window compare the last fully pre-opening scan to the first wholly later scan. Repeat a similar interval about one week earlier. Match the same app and market across both *baseline* scans to control for watchlist growth. Count a drop if the new price is at most 80% of its own period's baseline. New, missing and free-labelled observations cannot establish a discount on an earlier paid item.

| Window | Matched app–market pairs | Earlier drops | Event drops | Event / earlier | Unknown outcomes, earlier / event |
|---|---:|---:|---:|---:|---:|
| Autumn | 115,282 | 2,042 | 86,442 | 42.33× | 0 / 0 |
| Black Friday | 246,259 | 4,270 | 4,283 | 1.003× | 0 / 0 |
| Winter | 248,870 | 782 | 181,775 | 232.45× | 0 / 6 |

The Winter earlier interval lasted about 25 hours between scan starts and the event interval about nine. The Autumn intervals were about ten and nine hours. Black Friday used approximately 24 hours for both. A sale calendar, intentional sequencing of discounts, prior sales, title mix and unequal gaps all matter. The Winter comparison starts from an unusually small earlier count. These ratios describe opportunity concentration in a chosen historical panel. They cannot estimate what would have happened without publishing dates, nor the effect of markup, personal agents, notification delivery or purchases. Dates, countries and repeated apps are dependent. Winter ends in January and was still in progress at the study cutoff.

## Which figure should an agent compare?

For this question include all supported event baselines, even if absent the previous week. A hypothetical request asks for at least 20% *further* savings from the enrolled final quote in that market. All comparisons use integer units. Of 738,726 supported starting quotes, 14 later rows were flagged free with zero amount and were left unresolved. The collector can encode an empty response that way. The other 738,712 comparisons represent 249,972 distinct app–market pairs and 32,192 distinct apps across the events. There were 360,754 qualifying drops. The [archived tests](../tests/test_store_prices.py) retain the separate outcomes for 10%, 20% and 50% thresholds.

| Candidate rule | Candidates at 20% | Failed requested drop | Missed qualifying drops |
|---|---:|---:|---:|
| Current discount field at least 20 | 443,106 | 82,358 | 6 |
| Same and any decline since enrollment | 362,669 | 1,921 | 6 |
| Field crossed from below 20 to at least 20 | 359,419 | 107 | 1,442 |
| Enrolled quote × 80%, rounded down | 360,754 | 0 | 0 |

Of 82,358 false candidates, 79,824 prices were unchanged, 613 rose and 1,921 fell by too little. Requiring any decline removed 97.67% of those false candidates with no extra misses against the badge rule. The six misses had a zero discount field after a change in list price. The last row is the definition of eligibility applied to the same observed prices. Its zero count is an arithmetic check. None of these rows measures what a deployed agent actually did.

The next observed amount changed for 25 of the 360,754 qualifying cases, concentrated in four apps. Twenty-four prices were lower and one higher. All still qualified. A stale price can therefore be wrong even when an alert is still warranted. In Autumn, 11,897 of the 174,685 initial drops remained at the same amount in the first post-end scan. In the Black Friday window, 3,061 of 4,283 did. Never extend a grant based on that observation. An independent pandas join of the nine baseline, first and second files reproduced the threshold counts.

The [implementation](../pao/savings.py) fixes the agent's private limit at enrollment. The [SQLite exercise](../optional/store_agent.py) checked all 738,712 numeric comparisons and selected up to 32 app–market cases per event and failure category, including subsequent changes. A reopened agent recorded 127 initial and eight later receipts among 391 synthetic watches. Repeated versions produced no extra receipts. Consent, time, fee scope and availability were simulated. [Aggregate checks](../results/store-agent.json) · [Try with a catalog and checkout ledger](drop.ko.md).

## Should one region trigger lookups in others?

Select products with positive initial quotes in all eight regions. The primary comparison buys one US observation per product and allows an additional 10% of the seven other market pairs to be queried at the second scan. A US drop can move a different region higher in the queue. The local amount must qualify and exactly match the third scan to count as stable. The third observation grades the decision. Real confirmation calls would be an additional cost. A deterministic lottery breaks ties. Local history uses the lowest earlier price from comparison weeks and past event panels relative to the present baseline. It uses no future local price.

| Event | Products | Total reads | Lottery after US scan | History after US scan | US flag + history | Spend all reads on local history |
|---|---:|---:|---:|---:|---:|---:|
| Autumn | 26,127 | 44,415 | 13,841 | 15,299 | 18,286 | 34,734 |
| Black Friday | 27,146 | 46,148 | 406 | 904 | 3,371 | 2,005 |
| Winter | 27,465 | 46,690 | 14,346 | 18,516 | 19,225 | 44,928 |

The last column reallocates the US query cost to more local reads. Ignoring it would make the shared flag look attractive everywhere. On Black Friday the US signal alone under the cap found 3,391, slightly better than the combined policy. On Winter, using the US flag as a hard filter with no cap would miss 743 stable local deals. The flags are useful for priority only. Choose local checks directly when an extra market observation would consume most of the budget.

### Use a requested market as the first read

After observing the cost problem, we tried a different sequence. Give each product seven hypothetical non-US watches. Select one of the seven deterministically by a hash independent of price. A price observed there can itself qualify, then change sibling priority. The first scan is graded at the second, later checks at the third. Count all lookup costs. This deliberately high overlap may be uncommon in production. The other regional prices still have to be checked separately.

| Same total budget as above | Same timing with no signal | Shared priority | Local history at first scan | Local history at second scan |
|---|---:|---:|---:|---:|
| Autumn | 34,650 | 37,882 | 34,565 | 34,734 |
| Black Friday | 1,395 | 3,384 | 1,660 | 2,005 |
| Winter | 39,051 | 39,781 | 44,772 | 44,928 |

Sharing improved the same-clock comparison but still lost to the strongest historical clock in Winter. With two enrolled markets, the Black Friday result fell to 983 versus 1,037 for local history at the second scan. With one enrolled market, sharing changes no decisions. The [follow-up results](../results/store-followup.json) give 1, 2, 4 and 7 enrolled markets, alternate caps, qualifying prices, disagreements and missingness. The original and exploratory studies share inputs. This follow-up is hypothesis generation.

## Reproduction

Use standard Python 3.10 or newer in the repository root. The first command explicitly downloads only the pinned public CSVs (186,160,438 bytes) into the ignored folder. Omit `--fetch` to perform a local integrity check. The other commands are offline. All file names, time intervals, digests and source revisions are in the [manifest](../results/store-prices-inputs.json). Prices and customer records are excluded from the distribution except for the listed publisher references.

```sh
python3 -B -m optional.store_inputs --fetch
python3 -B -m optional.store_prices artifacts/steam --check
python3 -B -m optional.store_followup artifacts/steam --check
python3 -B -m optional.store_agent artifacts/steam --check
python3 -B -m optional.publisher --check
```

The strongest deployment test is a participating seller's independent checkout ledger with an approved local recipient and a fresh confirmation at display. The [paired field plan](../pilot/plan.md) describes the next evidence required.
