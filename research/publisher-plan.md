# Japanese publisher notice audit plan

Recorded before opening the local quote files for these comparisons. This is an exploratory protocol and has no independent registration timestamp.

## Inclusion

Use the Steam sections of two Japanese Capcom releases, [October 2](https://prtimes.com/main/html/rd/p/000006079.000013450.html) and [December 4](https://prtimes.jp/main/html/rd/p/000006201.000013450.html), 2026. Take every listing marked plain game (ゲーム本編) in source order. Exclude bundles, expansions, sets, combination editions and other storefronts. Include an individually sold compilation if the publisher identifies it as a plain game. Match the listed Japanese SKU to the single Steam app page, without using price to choose a match. An app ID may have multiple store packages.

Freeze [app ID, regular yen, discounted yen, published integer percentage] as factual data in `optional/publisher.py` before comparing to the archive. The first release has 13 rows and the later one has nine, with five overlapping app IDs. Compare first on October and repeat unchanged in December. The later campaign tests temporal transfer only. Prices are tax inclusive as stated in the Japanese releases. Storefront JPY fields are expected in hundredths per [Steam currency reporting](https://partner.steamgames.com/doc/store/pricing/currencies?language=english).

## Windows and outcomes

Release timestamps are the first defensible time to use these notices. Do not infer a pre-sale announcement. Respect the last published sale minute in JST, truncating at the following minute. Only use a snapshot when its entire interval from run start through committing the file is inside the relevant window.

* October, published 2026-10-02 14:00 JST through 2026-10-09 01:59 JST. Use 10-02_1239, 10-02_2216 and 10-08_1333 UTC, then 10-08_2322 after the cutoff.
* December, published 2026-12-04 16:03 JST through 2026-12-18 02:59 JST. Use 12-10_2250, 12-11_2335 and 12-17_1310 UTC, then 12-17_2208 after the cutoff. The first December sample is several days after publication. A separate platform sale follows the cutoff.

Require exactly one valid Japanese regional quote with JPY, positive regular and final amounts, expected currency precision, non-free status and final no higher than regular. Treat ambiguous or absent rows as unknown. Compare regular, discounted and percentage fields separately and report exact amount agreement, all-three agreement and unresolved counts at each clock. Measure price persistence across expiry without assuming an expired sale implies a rise. The same app repeated at three clocks remains one app within that release.

Check whether the stated percentages alone reproduce advertised yen when rounded down, nearest with halves up or up. Count unsafe threshold decisions at the advertised yen and one yen less. Use integer arithmetic. A listed price is a reference for this calculation. The storefront archive does not contain checkout confirmations, consent or actual notifications.

## Follow-up after the notice audit

The 22 announced amounts agreed with rounding down. Before inspecting other apps in these files, check whether that rule transfers to the broader Japanese archive. Use the first and second in-window samples above for each event, excluding all 17 notice apps. Select positive, below-list quotes with advertised percentages strictly between zero and 100 at the first sample. Report each of the three rounding policies against the first sample. Separately, at the next sampled time, count the same, higher, lower and unknown price outcomes. A same-snapshot calculation cannot reveal these later changes.
