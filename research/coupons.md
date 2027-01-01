# Which of many eligible coupons should get one slot?

**Preserve every eligible product for each coupon. Keep purchase history local to the agent.** In six later grocery campaigns, choosing the coupon that covered the most prior household purchase days matched 44 of 182 subsequent redemptions. Keeping only one representative product per coupon matched 39. Replacing each household's purchase history with another participant's matched 24. Only 44 of 1,128 full-map choices matched a subsequent redemption. An operator still needs to decide when a candidate is worth showing.

This is a retrospective ranking exercise with actual campaign and redemption records. There were no notifications, explicit shopping requests, measured incremental purchases or observed alert permissions. A redemption might have happened without any reminder. A coupon without a redemption might still have been helpful.

[Protocol and post hoc amendment](coupons-plan.md) · [Aggregate output](../results/coupons.json) · [Replay code](../optional/coupons.py) · [Tests](../tests/test_coupons.py)

## Scope and chronology

The [completejourney package](https://bradleyboehmke.github.io/completejourney/) identifies 84.51° as the data provider and lists CC0. Its [guide](https://bradleyboehmke.github.io/completejourney/articles/completejourney.html) describes 2,469 frequent shopper households at a grocery retailer. We used the full 1,469,307 transaction lines, 27 campaign windows, 6,589 household assignments, 116,204 coupon-product links and 2,102 recorded uses. The package [rebased the dates to 2017](https://github.com/bradleyboehmke/completejourney/blob/master/data-raw/prep-data.R), constructed seconds, excluded Christmas Day transactions and transformed discount signs. We converted transaction timestamps back to New York days. The published campaign and redemption dates have no time-of-day precision.

Four Type A campaigns specify a pool of possible coupons, but the exact 16 provided to each participating household are unavailable. Eight Type B or C campaigns cross the study boundary. For the remaining B/C campaigns every assigned household received all campaign coupons according to the guide. We count each distinct campaign, household and coupon code once even if many products can qualify. Exclude 1,718 Type A redemption rows and 101 boundary rows. Deduplicate six additional rows by taking the earliest in-window use. Two first uses occurred on launch day and do not count as later outcomes. The other 275 fall strictly after launch and on or before the last date.

| Panel | Launches | Households | Household-campaign pairs | Coupon opportunities | Later codes redeemed |
|---|---:|---:|---:|---:|---:|
| Before July 1 | 9 | 579 | 882 | 10,656 | 93 |
| July 1 onward | 6 | 699 | 1,128 | 18,868 | 182 |

The same household may appear in both panels or in multiple campaigns. Every score uses only positive-quantity transaction rows from earlier calendar days in that packaged year. The history expands at each launch. We fixed the main rules before joining redemption labels and fit no model to either panel. The second panel has more history available and a different mix of campaigns. A slot applies per household and campaign, so overlapping campaigns can still create several choices.

## Coverage at the same budget

| Rule | One slot, earlier | One slot, later | Up to three, earlier | Up to three, later |
|---|---:|---:|---:|---:|
| Uniform expectation | 7.50 | 11.71 | 20.49 | 35.13 |
| Fixed lottery | 4 | 8 | 16 | 29 |
| Audience popularity | 8 | 32 | 29 | 68 |
| Household frequency, one representative item | 13 | 39 | 31 | 71 |
| Household frequency, all items | 24 | 44 | 40 | 91 |
| Household recency, all items | 20 | 42 | 41 | 97 |
| Rotated household, all items | 4 | 24 | 23 | 57 |

Counts are distinct redeemed codes covered. All rules spent 882 and 1,128 slots at the lower budget and 2,516 and 3,384 at the higher one. The uniform expectation sums the probability of inclusion for each later redeemed code given its campaign pool. It avoids exaggerating gains from a particular random seed.

Public popularity counts distinct prior household-days with a qualifying item across the whole panel. The representative is the item with most such household-days in the coupon, breaking ties by product key. Personal frequency counts the household's distinct purchase days of any mapped product, even if several items appear that day. Recency uses the latest such day. A control cycles each household to the next participant's history in sorted key order. Ties in personal scores use audience popularity and then a deterministic lottery. The lottery orders the SHA-256 bytes of a fixed prefix, campaign, household and coupon code. The audience feature assumes the retailer has aggregated historical popularity available.

**95 of 97** campaign codes in the later group covered more than one product. Restoring the full map gained 16 matches and lost 11 relative to the representative shortcut, improving three campaigns, tying two and losing one. Relative to recency it gained 13 and lost 11. Three slots favored recency. The full-map frequency method was 3.76× the expected uniform count and 1.13× the representative rule at one slot. The shortcut tests loss of information. Both HTML and a structured feed could express the complete map.

## How much time was left?

We held the launch selections fixed and asked how many matching uses were still strictly in the future at each hypothetical reminder day. This brackets opportunity by date. Actual issue time, checkout activity within a day and time of notice delivery remain unknown.

| Days after launch | 0 | 1 | 7 | 14 | 30 |
|---|---:|---:|---:|---:|---:|
| All later-panel redemptions ahead | 182 | 179 | 125 | 92 | 26 |
| One frequency slot ahead | 44 | 43 | 28 | 19 | 4 |

Excluding end-day uses reduces the later frequency matches from 44 to 43. Among 182 later uses, 34 had no same-household same-date positive-quantity line for a mapped product, 112 had one and 36 had several. Requiring a positive manufacturer coupon discount yielded 76, 100 and 6 respectively. The redemption table lacks a basket or product key. Even one plausible line cannot establish which coupon produced the discount. No code-level price, out-of-pocket amount or absence of eligibility is inferred. A separate dataframe join reproduced both panels' opportunity counts, number of later redemptions, discount-line multiplicity and one-slot frequency matches.

## When to abstain

After seeing both panels we explored keeping only stronger frequency candidates. This is a post hoc sensitivity analysis with no independent holdout. A past use means any previously recorded coupon use strictly before launch, including other campaign types. Days count prior purchase dates covered by the winning coupon. A historical use does not authorize a new communication.

| Later panel gate | Slots | Matches | Expected with random recipients and same frequency rule | Expected with random recipients and random code |
|---|---:|---:|---:|---:|
| No restriction | 1,128 | 44 | 44 | 11.71 |
| One day | 1,051 | 44 | 41.70 | 11.25 |
| Past use | 339 | 32 | 13.86 | 3.79 |
| Past use and one day | 328 | 32 | 13.38 | 3.68 |
| Past use and five days | 136 | 16 | 5.53 | 1.54 |
| Past use and ten days | 55 | 8 | 2.33 | 0.68 |

Each expected count uses the actual number of retained slots within each campaign. The five-day plus prior-use rule was 10.37× the weaker reference but 2.90× the frequency reference and missed 28 of the original 44 matches. The one-day plus prior-use rule retained 32/44 matches in 328/1,128 slots. It retained just 9/24 in 88/882 slots in the earlier panel. Selection can systematically miss new shoppers. These counts are too small and concentrated to support a broad benefit claim.

## How to test this with a merchant

Ask for a versioned coupon-to-product map, campaign eligibility scope, local deadline and any quantity, seller or account restrictions. Have an opted-in agent intersect the map with its approved watch and choose at most one candidate locally. Keep user history off the merchant export. Recheck eligibility and the delivered total before displaying the choice. The [screen trial](native.md) illustrates the risk of stale candidates. Compare against a reader that already understands all listed variants. Record wrong eligibility, missed opportunities, silence requests and repeat use by the operator. Actual incrementality needs a separate randomized pilot.

## Reproduction

The [package data directory](https://github.com/bradleyboehmke/completejourney/tree/master/data) contains the five files. Save originals only in the ignored local folder. Each is checked against its published report digest before parsing. The optional replay was run with Python 3.12, pandas 2.2.3, pyreadr 0.5.9 and narwhals 2.31.0. Install those in an isolated environment. No network access is needed after fetching the inputs.

```sh
mkdir -p artifacts/coupons
for name in campaign_descriptions.rda campaigns.rda coupons.rda coupon_redemptions.rda transactions.rds
do
  curl -fSs --max-filesize 67000000 -o "artifacts/coupons/$name" "https://raw.githubusercontent.com/bradleyboehmke/completejourney/master/data/$name"
done
python3 -B -m optional.coupons --check
```

Run the fixture and aggregate checks with only standard Python.

```sh
python3 -B -m unittest discover -s tests -p test_coupons.py
```
