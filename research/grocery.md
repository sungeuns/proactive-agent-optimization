# Which prices deserve a second look?

**A recent drop adds information to seller history.** With 16,629 checks in an archived online appliance panel, a combined rule picked up **253 of 653** observed price rises of at least 10%. Ranking by seller history alone picked up 192. The combined rule gained 63 rises, lost two and still missed 400. Only 1.52% of its checks found a rise this large.

The evidence supports testing a priority rule for rechecking uncertain quotes. These are historical prices. No dataset here identifies promotion terms, checkout totals, stock, eligible users, notifications or revenue.

## Equal-budget chronological evaluation

The [online panel](https://doi.org/10.17632/wt93jy5f2x.2) has 324 labeled slots. Train seller rates on the first 216 slots, including only consecutive pairs fully inside that period. Freeze the rates. Evaluate from September 16, 2015 01:00 through October 12 13:00, reserving the final 19:00 slot solely for outcomes. This chronological split follows a descriptive analysis of the same archive. Independent prospective validation is still needed.

At each of 107 decisions all positive current product–shop quotes are eligible, including new ones. Spend floor(10% of current quotes) per slot. Count a detection when the selected price rises by at least 10% at the next six-hour label. Among 166,741 candidates, 2,704 lack a next price. Missing outcomes remain unknown and selected ones still consume budget.

| Priority | Checks | Detected | Observed rises missed | Selected unknown | Observed nonrises |
|---|---:|---:|---:|---:|---:|
| Deterministic lottery | 16,629 | 61 | 592 | 284 | 16,284 |
| Prior drop, then lottery | 16,629 | 185 | 468 | 279 | 16,165 |
| Seller history | 16,629 | 192 | 461 | 149 | 16,288 |
| Prior drop, then seller history | 16,629 | 253 | 400 | 151 | 16,225 |

The lottery orders candidates by SHA-256 of a fixed prefix, slot, product index and seller code. It also breaks ties. Seller scores are historical rise rates with 100 observations at the training panel's pooled rate added for smoothing. New sellers take that pooled rate. Prior drops require at least 10% off the preceding slot at that seller. Only 600 candidates qualify and 136 experience a measured rise. Selection uses no later values.

- Uniform selection would detect 65.14 in expectation, summing each slot's observed rises times the sampling fraction. The combined count is 3.88 times that expectation and 1.32 times seller history alone. Conditional recall rises from 29.40% to 38.74%.
- Three consecutive nine-day blocks give 79 vs 58, 102 vs 80 and 72 vs 54 detections against seller history. The combined rule introduces four unknown outcomes and displaces two relative to seller history. Assigning every unshared unknown either binary outcome bounds the net difference at +59 to +65 detections. Against the lottery 140 introduced and 273 displaced unknowns allow a reversal.
- This assumes an independently available fresh catalog at each decision and equal per-quote check cost. It measures offline selection of observed future prices. A system seeing only its own sparse checks would have different inputs. Real collection costs, faster deadlines and benefits of intervening require separate measurement.

## Price drops and reversals

Within each product and seller, take a drop of 10% or more from a positive price at the immediately preceding slot. Each row below compares the index price to a later observation at exactly the stated lag. For example, a drop from 100 to 80 followed by 95 has lost the 10% discount relative to 100 but has yet to regain the old price.

| Panel and endpoint | Drops | Missing endpoint | Observed | No longer 10% below old price | Back to old price or higher |
|---|---:|---:|---:|---:|---:|
| Fresh goods next calendar day | 43,819 | 3,880 | 39,939 | 6,668 (16.70%) | 5,664 (14.18%) |
| Appliances next six-hour slot | 1,553 | 10 | 1,543 | 396 (25.66%) | 271 (17.56%) |
| Same appliance drops after four slots | 1,553 | 92 | 1,461 | 462 (31.62%) | 338 (23.13%) |

Percentages use observed endpoints. Missing rows, zero prices, ambiguous duplicates and panel boundaries never supply a price. A flat endpoint can hide interim changes. We infer no continuous interval. The [full counts](../results/grocery.json) include exact returns and separate 5% and 20% thresholds.

## Is a tenfold difference robust?

For each 10% drop, look for another seller whose price for the same item in the same slot was unchanged from the prior slot. Process drops from cheapest to most expensive, breaking ties by numeric seller code. Greedily match the nearest remaining stable price within 10% of the current dropped price. Reuse no observation within a slot and match before considering future availability. Compare a common outcome for both arms, a **rise of at least 10% from the current quote**. This differs from returning to the old price.

| Panel | Matched | Both outcomes known | Rises after drop | Rises after stable quote | Ratio | Exact-price rematch |
|---|---:|---:|---:|---:|---:|---:|
| Fresh goods next day | 41,950 | 35,713 | 6,381 | 2,660 | 2.40× | 5,541 vs 2,229 of 29,592 |
| Appliances next slot | 1,526 | 1,496 | 316 | 26 | 12.15× | 37 vs 8 of 189 |
| Appliances four slots later | 1,526 | 1,334 | 375 | 47 | 7.98× | 41 vs 12 of 172 |

For appliances at six hours the 30 incomplete pairs contain seven known rises on the drop side and one on the stable side. Eight drop and 24 stable endpoints are missing. Assigning those missing outcomes adversarially gives a ratio from 323/51 to 331/27 (6.33–12.26×). Exact-price rematching reduces the complete-case ratio to 4.63×. Excluding the item with most drops yields 195 vs 11 of 1,091 complete pairs. The magnitude is sensitive to matching and time. Seller differences, regression toward typical prices, clustered observations and repeated series prevent causal interpretation.

## Sources and reproduction

Both sources are [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). We filtered, matched and aggregated them. Original records remain in local ignored storage.

- Malaysia Ministry of Domestic Trade and Department of Statistics Malaysia, [PriceCatcher](https://data.gov.my/data-catalogue/pricecatcher) and [item lookup](https://data.gov.my/data-catalogue/lookup_item). The January 2025 file has 2,662,849 rows. The fresh goods group selects 1,563,948 prices across 160 item codes and 1,599 premises, with January 29–30 absent. Staff collect these prices on the ground. Item codes can represent a variety and unit across premises with different quality. They give weaker identity than a merchant SKU. The lookup can change. The saved report pins a checksum of the selected 164 codes, four absent in the month.
- Nikolay Bazenkov, Marina Sandomirskaia and Maria Kuznetsova (2019), [Household applicances prices from a Russian online marketplace, Mendeley Data V2](https://data.mendeley.com/datasets/wt93jy5f2x/2). All 30 product matrices have identical columns for 258 anonymized shops. The description mentions July 15. Actual rows run from July 24 to October 12, 2015 with four daily labels and no stated offset. Of 2,507,760 cells, 463,502 hold positive prices. An absent price cannot establish a stockout. Checksums cover the ordered uncompressed price tables so ZIP container metadata can vary.

From the project root with Python 3.11+ and curl, download only the public snapshots. The optional runner makes no network requests. Standard unit tests use invented fixtures and saved counts.

```sh
mkdir -p artifacts/prices-grocery
curl -fsSL --max-filesize 85000000 -o artifacts/prices-grocery/pricecatcher_2025-01.csv https://storage.data.gov.my/pricecatcher/pricecatcher_2025-01.csv
curl -fsSL --max-filesize 1200000 -o artifacts/prices-grocery/lookup_item.csv https://storage.data.gov.my/pricecatcher/lookup_item.csv
curl -fsSL --max-filesize 85000000 -o artifacts/prices-grocery/market.zip https://data.mendeley.com/public-api/zip/wt93jy5f2x/download/2
python3 -B -m optional.grocery --check
python3 -B -m unittest discover -s tests -p test_grocery.py
```
