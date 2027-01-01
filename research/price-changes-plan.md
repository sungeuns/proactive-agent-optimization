# Price refresh experiment

This is a local research prototype. It reads verified public snapshots in one trusted store and market. It does not change the WordPress installer, publish a route, add a subscription or send a message.

## Questions and scope

Can a seller cut the cost of repeated full-cohort observation when many agents use the same list? Does a smaller price update also work when the effective price changes only at checkout? Separate output capacity, request count, transferred bytes, public rows the seller must read and authorized cart confirmations. No projected conversion, per-agent network identity or actual shopper outcomes.

## Comparison rules

* Compare against full compact gzip with a content validator, independently revalidated segments and a single directory of segment revisions with reusable chunks. Allow a plain unchanged reply without a body on the conditional paths. Keep membership fixed for change messages. A change of product identity, missing baseline or an unprofitable update calls for a whole fresh listing. A manual base mismatch must fail before returning any updated price. An identical price observation can justify another cart check.
* Measure the whole modeled HTTP/1.1 exchange in both directions, including headers, plus body figures separately. Use the same gzip level, time limits and product observations. Include a cold start and a missed refresh. Only attribute savings to the stage actually measured. Compare native WooCommerce pages with the same 100 items and reader limits separately using real WooCommerce dispatch, including every page.
* Test synthetic lists with 100, 1,000 and 10,000 items, no changes, isolated, clustered, scattered and dense changes. Include counterexamples with membership changes and missed updates. Compare the set of candidate IDs with a fresh full snapshot and check that all public rows are exactly equal. Do not send a partial positive result on corrupt data.
* Transfer the pattern of changes observed in archived SteamCozy US snapshots. Use all eight consecutive transitions in each of the three existing nine-scan blocks. For each pair choose up to 10,000 baseline-positive US IDs using a deterministic ordering independent of the later observation. Record missing outcomes separately. Ignore arrivals outside the selected cohort. Map movement only to synthetic positive KRW amounts without interpreting US values as KRW. This is exploratory after earlier analyses of the same archive. Scan gaps vary. No claim about real WooCommerce change rates, delivery, inventory or promotion duration.
* Run a separate guest checkout control using an isolated local WooCommerce store, a fixed threshold and a discount plus changing shipping. Compare rechecking selected carts on every observation with checking only on a public item change. The ground truth comes from guest carts. Score persisted decisions separately from user-visible alerts.

## Transfer boundary

Only existing public synthetic data or aggregate counts may go into the preview. Keep private watches, delivery markets with different eligibility and credentials separate. The new local codec is an experiment with a pinned base and fresh whole-list observations. A fingerprint detects accidental reuse and incomplete updates. It cannot grant trust, authorize a watch, fix an old upstream observation, or prove that the price did not change between two reads.

## Follow-up after inspecting the first results

Six historical transitions with missing rows led us to add indexed withdrawals and retain the original full reset as a control. This is a comparison on the same archive used to develop the change. We added a raw Zstandard dictionary control and separate cold-start totals. A missed shipping-only opportunity also led to a second checkout experiment that reads the store's saved settings and tests signal loss with periodic cart checks. These [exploratory results](price-refresh.ko.md) need independent replication.

### Testing recovery after a missed update

A one-time change flag failed when the first message was lost. Test a repeated public settings revision against the same lost flag in a new disposable store. Separately replay the saved guest totals as an offline sensitivity grid. Model a price drop on observation 1 and 25 further opportunities at 2 through 26. Place a single shipping offer lasting 1, 2, 3, 4, 5 or 10 observations at every possible start. Compare a single flag, repeated revision, current public rule state, a second cart at every fixed phase, checking every fourth observation with every offset, and confirming every time. Delay the useful information for 0, 1, 2 or 5 observations from onset. Test an unrelated shipping change first, as well as the clean case. Cap the first four strategies at two carts after enrollment including the price drop. Keep the other controls uncapped. Count opportunities observed through current carts and separate the below-threshold negative control. This model assumes public polling continues and only the shipping update is disrupted. It cannot measure load at the store, device timing or real traffic distributions.
