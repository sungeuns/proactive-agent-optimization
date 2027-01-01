# Proactive Agent Optimization

## Start with a measured alert

- [When one inbox stalls, what happens to the other 23?](research/markup-receipt.ko.md) · [Inspect sends and displays by position](docs/markup-flight.ko.html?lang=en#queue-receipt) · [When to start the next four carts](research/markup-queue.ko.md) · [Compare timings](docs/markup-flight.ko.html?lang=en#flight-queue)

- [Can a late arrival reuse a price already in flight?](research/markup-flight.ko.md) · [Replay 24 watches](docs/markup-flight.ko.html?lang=en) · [Estimate reads from your own arrivals](docs/markup-flight.ko.html?lang=en#flight-arrivals) · [Display timing when everyone qualifies](docs/markup-flight.ko.html?lang=en#flight-rush)

- [Which missed discounts can a fresh store read recover?](research/markup-origin.ko.md) · [Replay stale copies and intermediaries](docs/markup-origin.ko.html?lang=en) · [Compare HTTP/1.1 and HTTP/2 request costs](docs/markup-origin.ko.html?lang=en#origin-budget) · [Paired results](results/markup-origin.json)

- [Discover a notice and measure 25 HTTP responses](research/markup-wire.ko.md) · [Replay response sizes and missed alerts](docs/markup-shape.ko.html?lang=en#wire) · [Estimate your store's traffic](docs/markup-shape.ko.html?lang=en#wire-model) · [Cumulative totals](results/markup-wire.json)

- [Price and shipping cuts across four WooCommerce themes](research/markup-theme.ko.md) · [Compare OpenClaw and Hermes step by step](docs/markup-shape.ko.html?lang=en#themes) · [Matched results](results/markup-theme.json)

- [Change the description boundary while preserving the visible price](research/markup-shape.ko.md) · [Six layouts and their failure cases](docs/markup-shape.ko.html?lang=en) · [Check your agent output and cart](docs/markup-channel.ko.html?lang=en#check)

- [Same visible price, four ways to read it](research/markup-channel.ko.md) · [OpenClaw and HTML replay](docs/markup-channel.ko.html?lang=en) · [Compare ten description lengths](docs/markup-channel.ko.html?lang=en#depth) · [Generate matching shipping examples](docs/markup-channel.ko.html?lang=en#seller)

- [Fresh WooCommerce carts and browser restarts](research/markup-live.ko.md) · [Try the packing fee disclosure](docs/markup.ko.html?lang=en#liveLab) · [Equal cart budgets](results/markup-live-budget.json) · [Experiment design](docs/designs/markup-live.md)

- [Can a store just flag a shipping change?](research/markup-versions.ko.md) · [Check the cost of enrollment](docs/markup.ko.html?lang=en#revisionStudy) · [Compare 14 policies locally](docs/markup.ko.html?lang=en#rateLab) · [Historical Amazon offers](research/markup-market.ko.md) · [Olist payment records](research/markup-paid.ko.md)

- [When the product price stays the same but shipping changes](research/markup-shipping.ko.md) · [WooCommerce playback](docs/markup.ko.html?lang=en#shipping) · [Offline checker](docs/downloads/offerwatch_rate.py?raw=1)

- [What changes when the only addition is JSON-LD?](research/markup-trial.ko.md) · [Try a simulated inbox](docs/markup.ko.html?lang=en) · [Vary delay and clock error](research/markup-delivery.ko.md) · [Grade your own trials](pilot/markup.ko.md)

- [What if the relay repeats stale prices?](research/catch-renew-proof.ko.md) · [Replay six screens](docs/renew-fold.ko.html?lang=en#proof) · [Model extra checks](research/catch-renew-proof-fallback.ko.md) · [Actual WooCommerce rechecks](research/catch-renew-proof-probe.ko.md) · [Run the checker](pilot/renew-proof.ko.md)
- [Collection times across 206 Steam batches](research/catch-renew-proof-delay.ko.md) · [Inventory and timing at Dublin bike stations](research/catch-renew-proof-data.ko.md)

- [Which alerts should survive a disconnect?](research/catch-renew-fold.ko.md) · [Reconnect lab](docs/renew-fold.ko.html?lang=en) · [Hidden revisions across 102 retail issues](research/catch-renew-fold-data.ko.md) · [Compressed sizes](research/catch-renew-fold-scale.ko.md) · [Seller and agent ZIP](pilot/renew-fold.ko.md)

- [Corrections after display](research/catch-renew-correct.ko.md) · [Compare six screens](docs/renew-correct.ko.html?lang=en) · [Earlier expiry at the same price](research/catch-renew-correct-data.ko.md) · [Check an active alert against a later bulletin](pilot/renew-clear.ko.md)

- [Delayed hints and corrections](research/catch-renew-margin.ko.md) · [Replay of 102 retail promotion issues](research/catch-renew-margin-data.ko.md) · [Change the delay](docs/renew-margin.ko.html?lang=en) · [Check a WooCommerce product page](pilot/renew-margin.ko.md)

- [Expiry after restart](research/catch-renew-rejoin.ko.md) · [1,920 return time scenarios](research/catch-renew-rejoin-timing.ko.md) · [Offline OpenClaw skill](pilot/renew-sift-skill.ko.md)

- [Overlapping sales model](docs/renew-sift.ko.html?lang=en) · [Two products and 100 local watches](research/catch-renew-sift.ko.md) · [88 price snapshots](research/catch-renew-sift-data.ko.md) · [Replay code](pilot/renew-sift.ko.md)

- [Replay the experiment](docs/index.html#demo) · [All demos](docs/lab.html) · [Connect one product](pilot/renew-launch.ko.md)
- [Sudden sales](research/catch-renew-flash.ko.md) · [Screen counts](results/catch-renew-flash.json) · [Launchpad and scheduled checks](research/catch-renew-launch.ko.md) · [Timing traces](results/catch-renew-launch.json)
- [Store permissions](research/catch-renew-launch-setup.ko.md) · [OpenClaw](research/catch-renew-launch-host.ko.md) · [Which products to start with](research/catch-renew-launch-history.ko.md) · [How much notice to give](research/catch-renew-launch-timing.ko.md)
- [Publishing checks](pilot/publish-pages.ko.md) · [Archiving local data](pilot/local-archive.ko.md)

## Store files and agent integrations

<details><summary>Sellers · Try other product files</summary>

| What you have | Where to start (한국어) |
| --- | --- |
| Multiple watches on one device | [When to check a second discount](docs/renew-bank.ko.html) · [Persistent local adapter](pilot/renew-bank.ko.md)<br>[Does a closed-tab alert appear in time?](docs/renew-doorbell.ko.html) · [Offline extension](pilot/renew-doorbell.ko.md)<br>[Which discounts deserve another check?](docs/renew-encore.ko.html) · [Reuse store and agent records](pilot/renew-encore.ko.md)<br>[From an alert to the cart](docs/renew-honour.ko.html) · [Check existing coupons](pilot/renew-honour.ko.md)<br>[Explore delivery and store workload](docs/renew-crossing.ko.html) · [Try two CSV files](pilot/renew-crossing.ko.md)<br>[Race a real cart check against expiry](docs/renew-finishline.ko.html) · [Pilot](pilot/renew-finishline.ko.md)<br>[When to wake the agent](docs/renew-roster.ko.html) · [Local MCP kit](pilot/renew-roster.ko.md) · [OpenClaw measurements](research/catch-renew-roster-wake.ko.md) · [Six-store lab study](research/catch-renew-reopen-retry.ko.md) |
| Price, quantity and cart history | [Flash sales and a counterexample](research/catch-renew-flash.ko.md) · [Connect one product](pilot/renew-launch.ko.md)<br>[Catch sudden sales and restocks](docs/renew-switchboard.ko.html) · [Connect WooCommerce and an agent](pilot/renew-switchboard.ko.md) · [Recover missed changes](research/catch-renew-switchboard.ko.md)<br>[Publish just the next sale time](docs/renew-bulletin.ko.html) · [Connect a private agent and MCP](pilot/renew-bulletin.ko.md) · [HTML and sale lists](research/catch-renew-bulletin.ko.md)<br>[Watch a sale without a cart](docs/renew-watchlist.ko.html) · [Set up the agent and store](pilot/renew-watchlist.ko.md) · [Timing and delivery](research/catch-renew-watchlist.ko.md)<br>[Inspect a cart alert](docs/renew-cartlink.ko.html) · [Test the extension and WooCommerce](pilot/renew-cartlink.ko.md) · [Rescheduled sales and screen timing](research/catch-renew-cartlink.ko.md)<br>[Replay corrected alerts](docs/renew-firstrecall.ko.html) · [Follow private updates](pilot/renew-firstrecall.ko.md) · [Retractions and interrupted updates](research/catch-renew-firstrecall.ko.md)<br>[Compare simultaneous requests](docs/renew-firstgrant.ko.html) · [Test a campaign](pilot/renew-firstgrant.ko.md) · [Limited stock and support](research/catch-renew-firstgrant.ko.md)<br>[Estimate shipping support](docs/renew-firstcover.ko.html) · [Connect a shipping offer](pilot/renew-firstcover.ko.md) · [Check the cart after an alert](research/catch-renew-firstcover.ko.md)<br>[Watch a whole basket](docs/renew-firstbasket.ko.html) · [Connect a basket](pilot/renew-firstbasket.ko.md) · [Shipping and final checks](research/catch-renew-firstbasket.ko.md)<br>[Find missed offers](docs/renew-firstrelay.ko.html) · [Connect a change feed](pilot/renew-firstrelay.ko.md) · [New products and timely displays](research/catch-renew-firstrelay.ko.md)<br>[Check WooCommerce alerts](docs/renew-firstdesk.ko.html) · [Start without a plugin](pilot/renew-firstdesk.ko.md) · [Test native stores and restarts](research/catch-renew-firstdesk.ko.md)<br>[Restock or new discount?](docs/renew-firststock.ko.html) · [Connect a stock feed via MCP](pilot/renew-firststock.ko.md) · [Check why an alert fired](research/catch-renew-firststock.ko.md)<br>[Watch multiple products](docs/renew-firstfleet.ko.html) · [Try your catalog](pilot/renew-firstfleet.ko.md) · [145 days of changes and cart trials](research/catch-renew-firstfleet.ko.md)<br>[Recover a lost price alert](docs/renew-firstecho.ko.html) · [Connect a seller and a watch](pilot/renew-firstecho.ko.md) · [Catch the first sale before it ends](research/catch-renew-firstecho.ko.md)<br>[Recover a missed discount](docs/renew-firstwindow.ko.html) · [Test a CSV and connect via MCP](pilot/renew-firstwindow.ko.md) · [When to wake a shopping agent](research/catch-renew-firstwindow.ko.md)<br>[Publish shipping and coupon dates](docs/renew-firstplan.ko.html) · [Agent setup](pilot/renew-firstplan.ko.md) · [Test announcements against real deadlines](research/catch-renew-firstplan.ko.md)<br>[Estimate reach from a CSV](docs/renew-firstlook.ko.html) · [Compare workloads and schedule rechecks](pilot/renew-firstlook.ko.md)<br>[All price and cart exercises](#price-history-and-cart-exercises) |
| Paired notification CSV | [Review 24 lab pairs](docs/renew-audit.ko.html) · [Import your observations](pilot/renew-audit.ko.md)<br>[After the tab closes](docs/renew-notice.ko.html) · [Timing and price history](docs/renew-factor.ko.html) |
| Timestamped price changes | Try the [delay comparison](docs/renew-prompt.ko.html) and [transfer calculator](docs/renew-cost.ko.html) with 4 and 16 watches. [Inspect an alert after a restart](docs/renew-alarm.ko.html) or [plan a trial](pilot/renew-alarm.ko.md). These demos are in Korean.<br>[Restore a missing price](docs/renew-repair.ko.html) to see how the agent recovers a discount. [Offline kit](pilot/renew-repair.ko.md)<br>[Try a rolling three-hour high with your own CSV](docs/catch-cross.ko.html) · [Example](pilot/catch-cross.ko.md)<br>[When should the agent check again?](docs/renew-calendar.ko.html) Compare two checks with a complete price history. Export current offers with the last observed regular price, then [read the list locally](pilot/renew-calendar.ko.md) using a private registration time. [Two holdouts](research/catch-renew-calendar.ko.md) · [Retail replay](research/catch-renew-serbia-packet.ko.md)<br>[Compare isolated displays](docs/renew-display.ko.html) · [Restart an offline agent](pilot/renew-delivery.ko.md)<br>[Compare six ways to pick four products](docs/renew-lookup.ko.html) · [Local MCP guide](pilot/renew-lookup.ko.md)<br>[Detect revised prices after a restart](docs/renew-reconnect.ko.html) · [Run the local MCP demo](pilot/renew-reconnect.ko.md) · [Publish one update at a time](research/catch-renew-step.ko.md)<br>[Sample store page](examples/renew-relay/shop.ko.html) · [Build your own page](pilot/renew-page.ko.md) |
| WooCommerce product CSV or saved page | [Compare deadlines and get the ZIP](docs/renew-clock.ko.html) · [Batch-check local pages](pilot/renew-clock.ko.md)<br>[Choose an alert rule and get the ZIP](docs/renew-choice.ko.html) · [Seller converter](pilot/renew-choice-woo.ko.md) · [Local watches and carts](pilot/renew-choice.ko.md)<br>[Make an approved list from one export or compare three](docs/renew-shelfstart.ko.html) · [Pilot](pilot/renew-shelfstart.ko.md)<br>[Build a price list using your shipping terms](docs/lead.ko.html#source)<br>[What changed after the basket check?](docs/catch-window.ko.html#closing) Compare a price update with one that includes the precise expiry. Download CheckEnd to inspect a saved WooCommerce product page offline. [Host and merchant guide](pilot/catch-batch.ko.md) · [Results and limits](research/catch-batch.ko.md)<br>[Compare 1–100 products per list](docs/catch-window.ko.html#notice) · [Merchant setup](pilot/catch-notice.ko.md)<br>[Check a shipping threshold change](docs/catch-window.ko.html#fare) · [Guest quote guide](pilot/catch-fare.ko.md)<br>[Find sales that started after a cache fill](docs/catch-window.ko.html#echo) · [Origin check guide](pilot/catch-echo.ko.md)<br>[Recover missed alerts in ten checks](docs/catch-window.ko.html#seen) · [Device history and registration dates](pilot/catch-seen.ko.md)<br>[Check a price history for returning discounts](docs/catch-window.ko.html#renew) · [Public observations](pilot/catch-renew.ko.md) |
| A price list that may lag behind checkout | [Test a revision check](docs/catch-beacon.ko.html) · [Local setup](pilot/catch-beacon.ko.md) |

[Compare 2–32 saved product files (한국어)](docs/catch-proof.ko.html) to see which limits hide a repeat discount without collecting shopper budgets. [Try 16 matched historical comparisons](docs/catch-proof.ko.html#history). The replay sends no messages and places no orders.

</details>

<details><summary>Agent developers · Integrations and offline examples</summary>

- [Keep the next price check](docs/renew-fallback.ko.html) · [Compare shared price checks](docs/renew-cohort.ko.html) · [Seller and agent demo](pilot/renew-relay.ko.md) · [Overdue jobs](research/catch-renew-overdue.ko.md) · [Durable seller updates](pilot/renew-atomic.ko.md) · [OpenClaw trial](research/catch-renew-openclaw.ko.md) · [Shared checks for 1–100 agents](docs/catch-window.ko.html#pool) · [Host guide](pilot/catch-pool.ko.md) · [Recover missed changes](docs/catch-delta.ko.html) · [Run a persistent watch](pilot/catch-delta.ko.md) · [Check a campaign calendar](docs/catch-origin.ko.html) · [Connect a local MCP client](pilot/catch-origin.ko.md) · [Test campaign IDs](docs/catch-field.ko.html)
- [Test a repeated discount on the same product](docs/catch-bridge.ko.html) using a [portable Python example](pilot/catch-bridge.ko.md). [Cafe24 response converter](pilot/catch-bridge-cafe.ko.md) · [WooCommerce measurements](research/catch-bridge-woo.ko.md) · [What reached the screen](research/catch-bridge.ko.md)
- [Which offer deserves today's check?](docs/catch-clock.ko.html) Try a store CSV and choose whether a new sale at the previous price counts. [Local integration](pilot/catch-clock.ko.md) · [102 retail lists](research/catch-clock.ko.md) · [Display-time checks](research/catch-clock-screen.ko.md)
- [Try two identical prices an hour apart](docs/catch-share.ko.html) and see when a second alert is justified. The [offline kit](pilot/catch-share.ko.md) keeps limits and review history on the device. [Repeated checks](research/catch-share-repeat.ko.md) · [HTTPS traffic and CPU](research/catch-share.ko.md)
- [Download a paired HTML and JSON example and its JavaScript reader](docs/catch-cross.ko.html#packet). The merchant publishes the current total and the highest total over the last three hours. The agent checks its own limit. [Queensland replay](research/catch-cross.ko.md) · [Polling costs](research/catch-cross-poll.ko.md) · [Known future prices](research/catch-cross-tariff.ko.md)
- [Compare two agents’ displays (한국어)](docs/catch-span.ko.html). Switch between the two limits, then download the device reader and a matched input. [Python walkthrough](pilot/catch-span.ko.md) · [Matched HTML and JSON results](research/catch-span.ko.md)
- [Replay three price histories at identical request times](docs/catch-proof.ko.html#clock). Even the previous price can leave an old deal looking new. [Node.js example with a device-local limit](research/catch-proof.ko.md) · [Connect a store and an agent](pilot/catch-signal-start.ko.md)

</details>
<details><summary>What the experiments changed</summary>

**What if the agent reads an offer with only 350 ms left?** In 12 queued trials, including 10 deliberate repeat sales, an HTML table and JSON both produced 2 timely alerts on price alone and 12 with a 550 ms expiry check. In a [replay of 102 retail issues](research/catch-renew-margin-data.ko.md) with a one-issue delay, expiry information saved 734 checks with no additional matches. [Change the delay](docs/renew-margin.ko.html?lang=en) · [Check a saved product page](pilot/renew-margin.ko.md) · [Evidence and limits](research/catch-renew-margin.ko.md)

**When should the agent check the store again?** Rechecking when store confirmations got old preserved all 8 unchanged alerts, as periodic checks did. Extra GETs fell from 198 to 37. The slowest withdrawal after a price increase took 249 ms, up from 173 ms. [Replay the screens and compare requests](docs/renew-fold.ko.html?lang=en#proof) · [Offline checker](docs/downloads/offerwatch_proof.py) · [WooCommerce study](research/catch-renew-proof-probe.ko.md)

**What if a sale disappears and returns while the agent is offline?** In 12 lab scenarios the latest bulletin met the current-terms rule 12 times. When the original alert had to stay valid throughout, it passed 4 times. Replaying every revision and merging seller corrections each passed all 12. [Try 49 combinations](docs/renew-fold.ko.html?lang=en) · [Offline ZIP](docs/downloads/OfferWatch-Fold.zip?raw=1) · [Two stores and limitations](research/catch-renew-fold.ko.md)

**What if the price changes after delivery?** Across six lab price increases, cancellations and stockouts, a correction list cut median time to a blank screen from 2,161.5 to 16.5 ms after publication. Counting from the start of the store command, it fell from 2,786 to 638 ms. [Replay six screens](docs/renew-correct.ko.html?lang=en) · [Seller and agent example](pilot/renew-clear.ko.md) · [Evidence and lost messages](research/catch-renew-correct.ko.md)

- Before [scheduling several products together](research/catch-window.ko.md), check what the store announces in advance. The [October 4 bulletin](research/catch-window-history.ko.md) listed matching start dates and unit prices for 114 of 531 new offer combinations observed in the following week. In [52 visits per strategy](research/catch-gap.ko.md), limiting gaps to two days raised first-observation hits from 161 to 339 while total discoveries fell from 524 to 503. [Setup guide](pilot/catch-gap.ko.md)<br>In a [replay of 30 WooCommerce cart revisions](research/catch-beacon.ko.md), an agent using a price list one revision behind caught 8 of 68 new sales and 8 of 74 further reductions on time. Checking the latest revision before filtering caught all 68 sales and 74 reductions, matching direct reads. When the revision number also lagged, each count stayed at 8. Customer benefits and a 10× improvement remain unverified.
- [Matched reads of the same historical prices](research/catch-proof-clock.ko.md) dated price crossings more accurately when each price included its effective time. An unseen increase could still hide a repeat discount. [Three-hour review decisions](research/catch-proof-age.ko.md) · [Limits of saved exports](research/catch-proof-retail.ko.md)
- [Regular-price evidence](research/catch-renew-relay.ko.md) raised confirmed displays from 6 to 11 of 12 eligible lab cases. [Two Australian retailers](research/catch-renew-external.ko.md) show how a delayed signal can lose to periodic checks.<br>During a feed outage in [isolated WooCommerce tests](research/catch-detour.ko.md), 14 of 28 eligible alerts appeared on time with a fallback current price. This rose to 24 with the previous price included. Human adoption remains untested.
- [When three offers competed for one display](docs/renew-dispatch.ko.html), sharing deadlines before selection raised timely displays from 12/18 to 18/18. [Check a product feed](docs/renew-dispatch.ko.html#shop) or [run the local kit](pilot/renew-dispatch.ko.md). [Compare first check times](docs/renew-phase.ko.html). [Explore demand from 2,000 local watchers](docs/renew-floor.ko.html). · [Compare two stores and alert once](docs/renew-rival.ko.html) · [Check one cart and compare shipping](docs/renew-outbid.ko.html) · [When discounts cancel free shipping](docs/renew-twins.ko.html) · [Shared guest estimates](docs/renew-relaycart.ko.html)
</details>

<a id="cart-exercises"></a>
## Price history and cart exercises

- [Compare sale updates](docs/renew-compact.ko.html) · [Connect an agent and measure local data](pilot/renew-compact.ko.md) · [Stream recovery and compression](research/catch-renew-compact.ko.md)
- [Catch sudden sales and restocks](docs/renew-switchboard.ko.html) · [Connect WooCommerce and an agent](pilot/renew-switchboard.ko.md) · [Recover missed changes](research/catch-renew-switchboard.ko.md)
- [Publish just the next sale time](docs/renew-bulletin.ko.html) · [Connect a private agent and MCP](pilot/renew-bulletin.ko.md) · [HTML and sale lists](research/catch-renew-bulletin.ko.md)
- [Watch a sale without a cart](docs/renew-watchlist.ko.html) · [Set up the agent and store](pilot/renew-watchlist.ko.md) · [Timing and delivery](research/catch-renew-watchlist.ko.md)
- [Inspect a cart alert](docs/renew-cartlink.ko.html) · [Test the extension and WooCommerce](pilot/renew-cartlink.ko.md) · [Rescheduled sales and screen timing](research/catch-renew-cartlink.ko.md)
- [Connect a store feed](docs/renew-connect.ko.html) · [Run local MCP](pilot/renew-connect.ko.md) · [Sale periods and timely alerts](research/catch-renew-connect.ko.md)
- [Replay corrected alerts](docs/renew-firstrecall.ko.html) · [Follow private updates](pilot/renew-firstrecall.ko.md) · [Retractions and interrupted updates](research/catch-renew-firstrecall.ko.md)
- [Compare simultaneous requests](docs/renew-firstgrant.ko.html) · [Test a campaign](pilot/renew-firstgrant.ko.md) · [Limited stock and support](research/catch-renew-firstgrant.ko.md)
- [Estimate shipping support](docs/renew-firstcover.ko.html) · [Connect a shipping offer](pilot/renew-firstcover.ko.md) · [Check the cart after an alert](research/catch-renew-firstcover.ko.md)
- [Watch a whole basket](docs/renew-firstbasket.ko.html) · [Connect a basket](pilot/renew-firstbasket.ko.md) · [Shipping and final checks](research/catch-renew-firstbasket.ko.md)
- [Find missed offers](docs/renew-firstrelay.ko.html) · [Connect a change feed](pilot/renew-firstrelay.ko.md) · [New products and timely displays](research/catch-renew-firstrelay.ko.md)
- [Check WooCommerce alerts](docs/renew-firstdesk.ko.html) · [Start without a plugin](pilot/renew-firstdesk.ko.md) · [Test native stores and restarts](research/catch-renew-firstdesk.ko.md)
- [Restock or new discount?](docs/renew-firststock.ko.html) · [Connect a stock feed via MCP](pilot/renew-firststock.ko.md) · [Check why an alert fired](research/catch-renew-firststock.ko.md)
- [Watch multiple products](docs/renew-firstfleet.ko.html) · [Try your catalog](pilot/renew-firstfleet.ko.md) · [145 days of changes and cart trials](research/catch-renew-firstfleet.ko.md)
- [Recover a lost price alert](docs/renew-firstecho.ko.html) · [Connect a seller and a watch](pilot/renew-firstecho.ko.md) · [Catch the first sale before it ends](research/catch-renew-firstecho.ko.md)
- [Recover a missed discount](docs/renew-firstwindow.ko.html) · [Test a CSV and connect via MCP](pilot/renew-firstwindow.ko.md) · [When to wake a shopping agent](research/catch-renew-firstwindow.ko.md)
- [Is this a new discount?](docs/renew-firstagain.ko.html) · [Agent and WooCommerce setup](pilot/renew-firstagain.ko.md) · [One cart read after reconnecting](research/catch-renew-firstagain.ko.md)
- [Schedule a cart check in 8 seconds](docs/renew-firstwake.ko.html) · [Agent setup](pilot/renew-firstwake.ko.md) · [Measure on-time displays](research/catch-renew-firstwake.ko.md)
- [Publish shipping and coupon dates](docs/renew-firstplan.ko.html) · [Agent setup](pilot/renew-firstplan.ko.md) · [Test announcements against real deadlines](research/catch-renew-firstplan.ko.md)
- [Try the saved offer inbox](docs/renew-firstinbox.ko.html) · [Seller and agent guide](pilot/renew-firstinbox.ko.md) · [Recovery after interruptions](research/catch-renew-firstinbox.ko.md)
- [Find discounts on a request budget](docs/renew-firstgrid.ko.html) · [Make an offer list](docs/renew-firstgrid-publish.ko.html) · [Connect an agent](pilot/renew-firstgrid.ko.md)
- [Recover missed changes](docs/renew-firstlist.ko.html) · [Run a local watchlist](pilot/renew-firstlist.ko.md)
- [Catch short sales](docs/renew-firstknock.ko.html) · [Connect a local change marker](pilot/renew-firstknock.ko.md)
- [Make a price history](docs/renew-firstbadge.ko.html) · [Try it with WooCommerce and a local watch](pilot/renew-firstbadge.ko.md)
- [Recover after a restart](docs/renew-firstreturn.ko.html) · [Connect one product](pilot/renew-firstreturn.ko.md)
- [Test the 101st price drop](docs/renew-firstpage.ko.html) · [Check your store’s backlog](pilot/renew-firstpage.ko.md)
- [Compare traffic and CPU](docs/renew-firstwire.ko.html) · [Resume a watch from a public change log](pilot/renew-firstwire.ko.md)
- [Estimate reach from a CSV](docs/renew-firstlook.ko.html) · [Compare workloads and schedule rechecks](pilot/renew-firstlook.ko.md)
- [Sale previews and first alerts](docs/renew-dropstart.ko.html) · [Run a watch and compare error costs](pilot/renew-dropstart.ko.md)
- [Offline prices](docs/renew-droplease.ko.html) · [Try a reader and seller timer](pilot/renew-droplease.ko.md)
- [Price changes on screen](docs/renew-dropgate.ko.html) · [Try the reader](pilot/renew-dropgate.ko.md)
- [100 concurrent agents](docs/renew-dropwave.ko.html) · [Estimate cart costs](pilot/renew-dropwave-cost.ko.md) · [Run the reader](pilot/renew-dropwave.ko.md)

## Experiment reports

[Python and Node.js readers](research/catch-renew-compact-node.ko.md) · [Compression measurements](research/catch-renew-compact-scale.ko.md) · [Historical replay](research/catch-renew-compact-history.ko.md)

[Seller changes](research/catch-renew-switchboard-seller.ko.md) · [128 listeners](research/catch-renew-switchboard-scale.ko.md) · [Adoption costs](research/catch-renew-switchboard-history.ko.md)

[Future sale disclosure](research/catch-renew-bulletin-seller.ko.md) · [Filtered store requests](research/catch-renew-bulletin-native.ko.md) · [Clock lead time](research/catch-renew-bulletin-history.ko.md)

[Merchant configuration](research/catch-renew-watchlist-seller.ko.md) · [HTTP costs and session preservation](research/catch-renew-watchlist-native.ko.md) · [Catalog coverage](research/catch-renew-watchlist-history.ko.md)

[Publishing schedules](research/catch-renew-cartlink-seller.ko.md) · [Cart read side effects](research/catch-renew-cartlink-native.ko.md) · [Cart coverage](research/catch-renew-cartlink-history.ko.md)

[WooCommerce exports](research/catch-renew-connect-native.ko.md) · [Polling archived releases](research/catch-renew-connect-history.ko.md) · [OpenClaw restarts](research/catch-renew-connect-field.ko.md)

[Checkout holds](research/catch-renew-firstrecall-native.ko.md) · [Recovery on historical prices](research/catch-renew-firstrecall-history.ko.md) · [Service worker restarts](research/catch-renew-firstrecall-notify.ko.md)

[Shared inventory](research/catch-renew-firstgrant-native.ko.md) · [Budget and timing](research/catch-renew-firstgrant-history.ko.md) · [Allocation exercise](research/catch-renew-firstgrant-ux.ko.md)

[Cart expiry](research/catch-renew-firstcover-native.ko.md) · [Shipping exposure](research/catch-renew-firstcover-history.ko.md) · [Seller support exercise](research/catch-renew-firstcover-ux.ko.md)

[Native basket totals](research/catch-renew-firstbasket-native.ko.md) · [Joint budgets](research/catch-renew-firstbasket-history.ko.md) · [Basket exercise](research/catch-renew-firstbasket-ux.ko.md)

[Merchant events](research/catch-renew-firstrelay-native.ko.md) · [Shared change costs](research/catch-renew-firstrelay-history.ko.md) · [Discovery exercise](research/catch-renew-firstrelay-ux.ko.md)

[Native product pages](research/catch-renew-firstdesk-seller.ko.md) · [Missing editions and read costs](research/catch-renew-firstdesk-history.ko.md) · [Import exercise](research/catch-renew-firstdesk-ux.ko.md)

[Partial availability](research/catch-renew-firststock-seller.ko.md) · [Historical availability replay](research/catch-renew-firststock-history.ko.md) · [Restock exercise](research/catch-renew-firststock-ux.ko.md)

[Seller history](research/catch-renew-firstfleet-seller.ko.md) · [Historical replay and delivery costs](research/catch-renew-firstfleet-history.ko.md) · [Batch size exercise](research/catch-renew-firstfleet-ux.ko.md)

[Missed signals](research/catch-renew-firstecho.ko.md) · [MCP host](research/catch-renew-firstecho-host.ko.md) · [Historical recovery](research/catch-renew-firstecho-history.ko.md) · [Public checks and retries](research/catch-renew-firstecho-history-http.ko.md)

[Extended disconnects](research/catch-renew-firstwindow.ko.md) · [MCP subscriptions](research/catch-renew-firstwindow-mcp.ko.md) · [WooCommerce trial](research/catch-renew-firstwindow-seller.ko.md) · [Historical prices](research/catch-renew-firstwindow-history.ko.md) · [First return and query counts](research/catch-renew-firstwindow-history-wake.ko.md)

[Reconnect a watch](docs/renew-firstagain.ko.html) · [Paired prices and fees](research/catch-renew-firstagain.ko.md) · [Eight records](research/catch-renew-firstagain-peaks.ko.md) · [Cart extension](research/catch-renew-firstagain-seller.ko.md) · [Marketplace replay](research/catch-renew-firstagain-history.ko.md)

[Try a timer](docs/renew-firstwake.ko.html) · [Blind agents](research/catch-renew-firstwake.ko.md) · [HTML and JSON-LD for the same SKU](research/catch-renew-firstwake-price.ko.md) · [OpenClaw callbacks](research/catch-renew-firstwake-field.ko.md) · [Archived price changes](research/catch-renew-firstwake-history.ko.md)

[Seller calendar](docs/renew-firstplan.ko.html) · [Timed displays](research/catch-renew-firstplan.ko.md) · [Long-lived carts](research/catch-renew-firstplan-store.ko.md) · [OpenClaw cache](research/catch-renew-firstplan-field.ko.md) · [Historical shipping costs](research/catch-renew-firstplan-history.ko.md)

[Offer inbox](docs/renew-firstinbox.ko.html) · [Recovery before and after display](research/catch-renew-firstinbox.ko.md) · [Coupons and free shipping](research/catch-renew-firstinbox-store.ko.md) · [Hermes](research/catch-renew-firstinbox-field.ko.md) · [Browser checks](research/catch-renew-firstinbox-ux.ko.md)

[Request budget](docs/renew-firstgrid.ko.html) · [Plain HTML and JSON-LD](research/catch-renew-firstgrid.ko.md) · [OpenClaw and Hermes](research/catch-renew-firstgrid-extract.ko.md) · [145-day replay](research/catch-renew-firstgrid-budget.ko.md) · [Merchant and agent guide](pilot/renew-firstgrid.ko.md)

[Watchlist lab](docs/renew-firstlist.ko.html) · [Timed trials](research/catch-renew-firstlist.ko.md) · [Native API](research/catch-renew-firstlist-native.ko.md) · [145-day replay](research/catch-renew-firstlist-cost.ko.md) · [Missed changes](research/catch-renew-firstlist-audit.ko.md) · [Local trial](pilot/renew-firstlist.ko.md)

[Try short sales](docs/renew-firstknock.ko.html) · [Wall-clock observations](research/catch-renew-firstknock.ko.md) · [Cache misses](research/catch-renew-firstknock-cache.ko.md) · [145-day replay](research/catch-renew-firstknock-scale.ko.md) · [Merging signals](research/catch-renew-firstknock-merge.ko.md) · [Local store trial](pilot/renew-firstknock.ko.md)

[Local trial](pilot/renew-firstbadge.ko.md) · [Price history](docs/renew-firstbadge.ko.html) · [Timely displays](research/catch-renew-firstbadge.ko.md) · [Reader extraction](research/catch-renew-firstbadge-extract.ko.md) · [One catalog request](research/catch-renew-firstbadge-batch.ko.md) · [Retention](research/catch-renew-firstbadge-keep.ko.md)

[Re-entry](docs/renew-firstreturn.ko.html) · [Restart and recovery](research/catch-renew-firstreturn.ko.md) · [Per-item costs](research/catch-renew-firstreturn-size.ko.md) · [NGINX transfer](research/catch-renew-firstreturn-proxy.ko.md) · [145-day replay](research/catch-renew-firstreturn-tail.ko.md) · [OpenClaw trial](pilot/renew-firstreturn.ko.md)

[The 101st price drop](docs/renew-firstpage.ko.html) · [From save to screen](research/catch-renew-firstpage.ko.md) · [WooCommerce baseline](research/catch-renew-firstpage-native.ko.md) · [145-day backlog replay](research/catch-renew-firstpage-burst.ko.md) · [Local store trial](pilot/renew-firstpage.ko.md)

[Cost calculator](docs/renew-firstwire.ko.html) · [Six local TCP replays](research/catch-renew-firstwire.ko.md) · [Input verification](research/catch-renew-firstwire-trace.ko.md) · [Loss and recovery](research/catch-renew-firstwire-loss.ko.md) · [Unwatched drops](research/catch-renew-firstwire-extra.ko.md) · [Local checkpoints](pilot/renew-firstwire.ko.md)

[Merchant signal calculator](docs/renew-firstlook.ko.html) · [Where to pilot](research/catch-renew-firstlook.ko.md) · [After a cart addition](research/catch-renew-firstlook-demand.ko.md) · [Shared checks](research/catch-renew-firstlook-cache.ko.md) · [Giveaway schedules](research/catch-renew-firstlook-supply.ko.md) · [Recovery](research/catch-renew-firstlook-chain.ko.md) · [Menu planning](research/catch-renew-firstlook-grocery.ko.md)

[Replay first alerts](docs/renew-dropstart.ko.html) · [60 sale previews](research/catch-renew-dropstart.ko.md) · [Public promotion history](research/catch-renew-dropstart-prior.ko.md) · [Cart timing](research/catch-renew-dropstart-woo.ko.md) · [Clocks and restarts](research/catch-renew-dropstart-screen.ko.md) · [The cost of mislabeling](research/catch-renew-dropstart-risk.ko.md)

[Offline prices](docs/renew-droplease.ko.html) · [A total valid through disconnection](research/catch-renew-droplease.ko.md) · [Clock and restart](research/catch-renew-droplease-screen.ko.md) · [Price persistence](research/catch-renew-droplease-prior.ko.md) · [Alternate writers](research/catch-renew-droplease-woo.ko.md) · [Write timing](research/catch-renew-droplease-fence.ko.md)

[Replay price changes](docs/renew-dropgate.ko.html) · [Time at the correct total](research/catch-renew-dropgate.ko.md) · [Recovering lost updates](research/catch-renew-dropgate-rescue.ko.md) · [Repeated notices](research/catch-renew-dropgate-repeat.ko.md) · [Cart fees](research/catch-renew-dropgate-woo.ko.md) · [Display lag](research/catch-renew-dropgate-margin.ko.md) · [Two-item availability](research/catch-renew-dropgate-prior.ko.md)

[100 agents](docs/renew-dropwave.ko.html) · [Guest quotes and timely receipts](research/catch-renew-dropwave.ko.md) · [52 reconnect trials](research/catch-renew-dropwave-reconnect.ko.md) · [Four wire formats](research/catch-renew-dropwave-wire.ko.md) · [Demand replay](research/catch-renew-dropwave-demand.ko.md) · [When to broadcast](research/catch-renew-dropwave-reach.ko.md)

<details>
<summary>Price history and cart exercises</summary>

- [Compare on-time alerts](docs/renew-dropline.ko.html) · [Connect a local shop and agent](pilot/renew-dropline.ko.md)
- [Export price drops from a CSV](docs/renew-dropboard.ko.html) · [Replay missed offers](pilot/renew-dropboard.ko.md)
- [Explore 30 inbox restarts](docs/renew-watchtray-results.ko.html) · [Try a discount card](docs/renew-watchtray.ko.html) · [Run the local inbox](pilot/renew-watchtray.ko.md)
- [Trace missed alerts after restarts](docs/renew-feedresume.ko.html) · [Try the persistent agent](pilot/renew-feedresume.ko.md)
- [Trace 21 unannounced offers](docs/renew-nowfeed.ko.html) · [Create notices from price history](pilot/renew-nowfeed.ko.md)
- [When should an agent retry?](docs/renew-rulerelay.ko.html) · [Replay a disrupted subscription](pilot/renew-rulerelay.ko.md)
- [Create a schedule from a Flycart CSV](docs/renew-rulefeed.ko.html) · [Merchant and agent walkthrough](pilot/renew-rulefeed.ko.md)
- [Explore 13 discount windows](docs/renew-feedbridge.ko.html) · [Replay merchant revisions](pilot/renew-feedbridge.ko.md)
- [How often do baskets repeat?](docs/renew-warmquote.ko.html) · [Replay scheduled offers](pilot/renew-warmquote.ko.md)
- [Compare quantity alerts](docs/renew-quotepulse.ko.html) · [Run a private budget check](pilot/renew-quotepulse.ko.md)
- [Check a promotion](docs/renew-offercheck.ko.html) · [Share confirmed amounts](pilot/renew-offercheck.ko.md)
- [Compare unit and bundle prices](docs/renew-dailywatch.ko.html) · [Replay real prices](pilot/renew-dailywatch.ko.md)
- [Test timing and history](docs/renew-lotwake.ko.html) · [Compare local records](pilot/renew-lotwake.ko.md)
- [Restart a watch](docs/renew-lotkeep.ko.html) · [Run a persistent inbox](pilot/renew-lotkeep.ko.md)

</details>

[Timely displays](docs/renew-dropline.ko.html) · [Six delivery strategies](research/catch-renew-dropline.ko.md) · [Worker reuse](research/catch-renew-dropline-reuse.ko.md) · [Polling offsets](research/catch-renew-dropline-phase.ko.md) · [140 days of posted prices](research/catch-renew-dropline-prior.ko.md)

[Export price drops](docs/renew-dropboard.ko.html) · [HTML and JSON comparisons](research/catch-renew-dropboard.ko.md) · [240 cart checks](research/catch-renew-dropboard-woo.ko.md) · [Sharing checks across 100 agents](research/catch-renew-dropboard-share.ko.md) · [Matched traffic budgets](research/catch-renew-dropboard-budget.ko.md)

[Inspect 30 joint restarts](docs/renew-watchtray-results.ko.html) · [When a banner can disappear](research/catch-renew-watchtray.ko.md) · [Testing the 10× claim over 84 days](research/catch-renew-watchtray-long.ko.md) · [Response sizes](research/catch-renew-watchtray-cost.ko.md) · [Public drop notices](research/catch-renew-watchtray-wake.ko.md)

[Try a restart](docs/renew-feedresume.ko.html) · [30 buyer interruptions and a browser replay](research/catch-renew-feedresume.ko.md) · [Reader recovery](research/catch-renew-feedresume-host.ko.md) · [Australian retail and fuel](research/catch-renew-feedresume-prior.ko.md) · [History size](research/catch-renew-feedresume-compact.ko.md)

[Trace unannounced discounts](docs/renew-nowfeed.ko.html) · [Two shop trials and a reconnection test](research/catch-renew-nowfeed.ko.md) · [Missing signals](research/catch-renew-nowfeed-loss.ko.md) · [Feed readers](research/catch-renew-nowfeed-adoption.ko.md) · [69 retailer snapshots](research/catch-renew-nowfeed-prior.ko.md)

[Explore check budgets](docs/renew-rulerelay.ko.html) · [Recover missing schedules](research/catch-renew-rulerelay.ko.md) · [Missed writes](research/catch-renew-rulerelay-hooks.ko.md) · [Subscriptions and withdrawals](research/catch-renew-rulerelay-adoption.ko.md) · [Four retailers](research/catch-renew-rulerelay-prior.ko.md)

[Try a merchant CSV](docs/renew-rulefeed.ko.html) · [Timely displays and recheck costs](research/catch-renew-rulefeed.ko.md) · [Native exports](research/catch-renew-rulefeed-exports.ko.md) · [Local time boundaries](research/catch-renew-rulefeed-clock.ko.md)

[Replay 13 offers](docs/renew-feedbridge.ko.html) · [Timing and merchant signals](research/catch-renew-feedbridge.ko.md) · [What the feed omitted](research/catch-renew-feedbridge-mapping.ko.md) · [Policy limits](research/catch-renew-feedbridge-limits.ko.md)

[Repeat basket costs](docs/renew-warmquote.ko.html) · [Ten scheduled offers on a running server](research/catch-renew-warmquote.ko.md) · [8,250 UK orders](research/catch-renew-warmquote-demand.ko.md) · [What happens at expiry](research/catch-renew-warmquote-schedule.ko.md)

[Quantity discounts](docs/renew-quotepulse.ko.html) · [From a rule save to the screen](research/catch-renew-quotepulse.ko.md) · [When the public table suffices](research/catch-renew-quotepulse-table.ko.md) · [The cost of a shared quote](research/catch-renew-quotepulse-load.ko.md)

[Check promotions](docs/renew-offercheck.ko.html) · [Three languages and six on-screen comparisons](research/catch-renew-offercheck.ko.md) · [Wording changes](research/catch-renew-offercheck-queue.ko.md) · [Rounding in a live cart](research/catch-renew-offercheck-woo.ko.md)

**Quantity rules and agent examples**

- [Recover missed changes](docs/renew-lotsync.ko.html) · [Follow a quantity menu over MCP](pilot/renew-lotsync.ko.md)
- [Try pack rules](docs/renew-lotbell.ko.html) · [Read WooCommerce quantity rules](pilot/renew-lotbell.ko.md)
- [Test order limits](docs/renew-rulebell.ko.html) · [Audit a merchant menu](pilot/renew-rulebell.ko.md)
- [Combine two options](docs/renew-twinbell.ko.html) · [Share valid combinations](pilot/renew-twinbell.ko.md)
- [Check WooCommerce holds](docs/renew-shelfbell.ko.html) · [Replay a seller signal](pilot/renew-shelfbell.ko.md)
- [Check quantity alerts](docs/renew-unitbell.ko.html) · [Use a store inventory log](pilot/renew-unitbell.ko.md)
- [Compare restock alerts](docs/renew-stockbell.ko.html) · [Check two inventory feeds](pilot/renew-stockbell.ko.md)
- [Check stale alerts](docs/renew-cartbell.ko.html) · [Run a paired trial](pilot/renew-cartbell.ko.md)
- [When should the agent wake?](docs/renew-quietbell.ko.html) · [Connect a local receiver](pilot/renew-quietbell.ko.md)
- [Recover discounts after a pause](docs/renew-livecross.ko.html) · [Replay verified carts](pilot/renew-livecross.ko.md)

[Replay daily prices](docs/renew-dailywatch.ko.html) · [Hong Kong quantity discounts and agent costs](research/catch-renew-dailywatch.ko.md) · [Malaysian stores](research/catch-renew-dailywatch-malaysia.ko.md) · [Six Serbian chains](research/catch-renew-dailywatch-serbia.ko.md)

[Test timing and history](docs/renew-lotwake.ko.html) · [Four simultaneous displays](research/catch-renew-lotwake.ko.md) · [Check both add orders](research/catch-renew-lotwake-woo.ko.md) · [Wake budgets](research/catch-renew-lotwake-timing.ko.md) · [Adoption criteria](research/catch-renew-lotwake-adoption.ko.md)

[Restart a watch](docs/renew-lotkeep.ko.html) · [Recover a returning order](research/catch-renew-lotkeep.ko.md) · [Merchant adoption](research/catch-renew-lotkeep-adoption.ko.md) · [Crash and concurrency trials](research/catch-renew-lotkeep-crash.ko.md)

[Recover missed changes](docs/renew-lotsync.ko.html) · [When does recovery still help?](research/catch-renew-lotsync.ko.md) · [Test merchant update hooks](research/catch-renew-lotsync-hook.ko.md) · [Share a public MCP resource](pilot/renew-lotsync.ko.md)

[Try minimums and pack sizes](docs/renew-lotbell.ko.html) · [Two successful adds and a rejected order](research/catch-renew-lotbell.ko.md) · [Import product fields](research/catch-renew-lotbell-import.ko.md) · [Check a local sample](pilot/renew-lotbell.ko.md)

[Test a changing order limit](docs/renew-rulebell.ko.html) · [When to notify after a limit changes](research/catch-renew-rulebell.ko.md) · [Connect the same cart rule](research/catch-renew-rulebell-woo.ko.md) · [Audit a local sample](pilot/renew-rulebell.ko.md)

[Try two options together](docs/renew-twinbell.ko.html) · [When separate cart checks fail](research/catch-renew-twinbell.ko.md) · [Read shared inventory](research/catch-renew-twinbell-woo.ko.md) · [Send valid combinations](pilot/renew-twinbell.ko.md)

[Compare availability hints](docs/renew-shelfbell.ko.html) · [Identical responses, different cart results](research/catch-renew-shelfbell.ko.md) · [Inspect a WooCommerce item](research/catch-renew-shelfbell-woo.ko.md) · [Try the local follower](pilot/renew-shelfbell.ko.md)

[Model order quantities](docs/renew-unitbell.ko.html) · [Test partial holds and missed signals](research/catch-renew-unitbell.ko.md) · [Bike availability and retail limits](research/catch-renew-unitbell-data.ko.md) · [Use a local inventory file](pilot/renew-unitbell.ko.md)

[Model restock alerts](docs/renew-stockbell.ko.html) · [Verify reservation releases on screen](research/catch-renew-stockbell.ko.md) · [When prices miss a return](research/catch-renew-stockbell-data.ko.md) · [Try two store snapshots](pilot/renew-stockbell.ko.md)

[Measure stale alerts](docs/renew-cartbell.ko.html) · [From WooCommerce to OpenClaw displays](research/catch-renew-cartbell.ko.md) · [When advance notice helps](research/catch-renew-cartbell-data.ko.md) · [Reproduce the comparison](pilot/renew-cartbell.ko.md)

[Recheck WooCommerce](pilot/renew-rechecktime-woo.ko.md) · [Multi-device price reader](pilot/renew-freshgroup-agent.ko.md) · [Receive or poll for price changes](pilot/renew-pricecast-agent.ko.md)

[When should the agent wake?](docs/renew-quietbell.ko.html) · [OpenClaw to the desktop](research/catch-renew-quietbell.ko.md) · [WooCommerce publication efficiency](research/catch-renew-quietbell-store.ko.md) · [Wake costs in public price traces](research/catch-renew-quietbell-data.ko.md) · [Try the kit](pilot/renew-quietbell.ko.md)

[Recover discounts after a pause](docs/renew-livecross.ko.html) · [OpenClaw to the desktop](research/catch-renew-livecross.ko.md) · [WooCommerce cart checks](research/catch-renew-livecross-store.ko.md) · [Retail and infrastructure traces](research/catch-renew-livecross-data.ko.md) · [Try the kit](pilot/renew-livecross.ko.md)

[Time to a visible alert](docs/renew-readycast.ko.html) · [OpenClaw to the desktop](research/catch-renew-readycast.ko.md) · [Occupied notification slots](research/catch-renew-readycast-screen.ko.md) · [Observed price durations and network delay](research/catch-renew-readycast-data.ko.md) · [Try the kit](pilot/renew-readycast.ko.md)

[Stream or poll for price drops?](docs/renew-pricecast.ko.html) · [Shop concurrency and reconnects](research/catch-renew-pricecast.ko.md) · [Price data from 100 files](research/catch-renew-pricecast-data.ko.md) · [OpenClaw](research/catch-renew-pricecast-host.ko.md) · [Store CSV comparison](pilot/renew-pricecast.ko.md)

[Share a fresh price check](docs/renew-freshgroup.ko.html) · [Deadlines after concurrent wake-ups](research/catch-renew-freshgroup.ko.md) · [Markets and wake times](research/catch-renew-freshgroup-data.ko.md) · [OpenClaw](research/catch-renew-freshgroup-host.ko.md) · [Run the kit](pilot/renew-freshgroup.ko.md)

[Recheck changed offers](docs/renew-changepass.ko.html) · [Cart checks and actual displays](research/catch-renew-changepass.ko.md) · [Replay 88 public price editions](research/catch-renew-changepass-data.ko.md) · [OpenClaw](research/catch-renew-changepass-host.ko.md) · [Run the kit](pilot/renew-changepass.ko.md)

[Recover an interrupted alert](docs/renew-queueonce.ko.html) · [Approval and actual displays](research/catch-renew-queueonce.ko.md) · [How soon do approvals go stale?](research/catch-renew-queueonce-data.ko.md) · [OpenClaw](research/catch-renew-queueonce-host.ko.md) · [Run the kit](pilot/renew-queueonce.ko.md)

[Share checks across agents](docs/renew-onecheck.ko.html) · [12 workers on two stores](research/catch-renew-onecheck.ko.md) · [Reused identifiers and further price drops](research/catch-renew-onecheck-data.ko.md) · [OpenClaw](research/catch-renew-onecheck-host.ko.md) · [Recovery](research/catch-renew-onecheck-resume.ko.md) · [Local calculator](pilot/renew-onecheck.ko.md)

[Schedule an agent check](docs/renew-duewatch.ko.html) · [Independent agents and carts](research/catch-renew-duewatch.ko.md) · [Clearing stale displays](research/catch-renew-duewatch.ko.md#표시-중에-선점이-바뀌면) · [Batching limits](research/catch-renew-duewatch-data.ko.md) · [OpenClaw](research/catch-renew-duewatch-host.ko.md) · [Walkthrough](pilot/renew-duewatch.ko.md)

[Schedule a recheck](docs/renew-rechecktime.ko.html) · [Seven timing strategies](research/catch-renew-rechecktime.ko.md) · [Quantity and carts](research/catch-renew-rechecktime-woo.ko.md) · [Order and cart simulations](research/catch-renew-rechecktime-data.ko.md) · [OpenClaw](research/catch-renew-rechecktime-host.ko.md) · [Walkthrough](pilot/renew-rechecktime.ko.md)

[Back up price history](docs/renew-keepsake.ko.html) · [Restored alerts](research/catch-renew-keepsake.ko.md) · [Process crashes](research/catch-renew-keepsake-crash.ko.md) · [Storage and watch preferences](research/catch-renew-keepsake-data.ko.md) · [OpenClaw](research/catch-renew-keepsake-host.ko.md) · [Walkthrough](pilot/renew-keepsake.ko.md)

[Repair price and stock history](docs/renew-tracegap.ko.html) · [Timely display](research/catch-renew-tracegap.ko.md) · [Historical prices](research/catch-renew-tracegap-data.ko.md) · [Stock events and expiry](research/catch-renew-tracegap-woo.ko.md) · [OpenClaw](research/catch-renew-tracegap-host.ko.md) · [Walkthrough](pilot/renew-tracegap.ko.md) · [Store setup](pilot/renew-tracegap-woo.ko.md) · [Backup study](research/catch-renew-tracegap-backup.ko.md) · [Query order](research/catch-renew-tracegap-order.ko.md) · [14-day field plan](pilot/renew-tracegap-adoption.ko.md)

[Restock or price drop?](docs/renew-resume.ko.html) · [Wake after missing updates](research/catch-renew-resume.ko.md) · [Grocery and diesel data](research/catch-renew-resume-data.ko.md) · [Seller tests](research/catch-renew-resume-woo.ko.md) · [Walkthrough](pilot/renew-resume.ko.md) · [Store export](pilot/renew-resume-woo.ko.md) · [MCP](pilot/renew-resume-mcp.ko.md)

[When to batch](docs/renew-gather.ko.html) · [Staggered checks](research/catch-renew-gather.ko.md) · [Late updates](research/catch-renew-gather-delay.ko.md) · [Cart arrivals](research/catch-renew-gather-data.ko.md) · [Concurrent writes](research/catch-renew-gather-race.ko.md) · [Apply updates](pilot/renew-gather.ko.md) · [14-day field plan](pilot/renew-gather-adoption.ko.md)

[Reconcile public and cart totals](docs/renew-wave.ko.html) · [64 distinct items](research/catch-renew-wave.ko.md) · [Buyer overlap](research/catch-renew-wave-data.ko.md) · [Separate sessions](research/catch-renew-wave-fork.ko.md) · [Usage](pilot/renew-wave.ko.md) · [WooCommerce](pilot/renew-wave-woo.ko.md)

[Compare fees and get the kit](docs/renew-charge.ko.html) · [Ten-way desktop study](research/catch-renew-charge.ko.md) · [Historical freight](research/catch-renew-charge-data.ko.md) · [Private watches](pilot/renew-charge.ko.md) · [Seller CSV](pilot/renew-charge-tool.ko.md)

[Compare deadlines and get the kit](docs/renew-clock.ko.html) · [Eight-way desktop study](research/catch-renew-clock.ko.md) · [Retail promotion records](research/catch-renew-clock-data.ko.md) · [Batch audit](pilot/renew-clock.ko.md) · [Single page](pilot/renew-clock-page.ko.md)

[Try two price rules and download the kit](docs/renew-choice.ko.html) · [WooCommerce and OpenClaw](research/catch-renew-choice.ko.md) · [Eight years of price records](research/catch-renew-choice-data.ko.md) · [Agent guide](pilot/renew-choice.ko.md) · [Seller guide](pilot/renew-choice-woo.ko.md)

[Ordered changes and virtual displays](docs/renew-mirror.ko.html) · [Paired study](research/catch-renew-mirror.ko.md) · [Eight years of public prices](research/catch-renew-mirror-data.ko.md) · [Offline trial](pilot/renew-mirror.ko.md) · [Merchant example](pilot/renew-mirror-publisher.ko.md) · [Day-seven reuse](pilot/renew-revisit.ko.md)

[Private watches and merchant traffic](docs/renew-pool.ko.html) · [Offline replay](pilot/renew-pool.ko.md) · [Shared price feeds and short sales](research/catch-renew-pool.ko.md) · [Eight years by postal area](research/catch-renew-pool-data.ko.md)

[Public prices during a webhook outage](docs/renew-bridge.ko.html) · [Offline demo](pilot/renew-bridge.ko.md) · [Paired displays](research/catch-renew-bridge.ko.md) · [Publish one revision](research/catch-renew-bridge-origin.ko.md) · [Merchant trial](research/catch-renew-bridge-adoption.ko.md) · [Eight annual archives](research/catch-renew-bridge-data.ko.md)

[Budget for each recovered alert](docs/renew-handoff.ko.html) · [Local recovery demo](pilot/renew-handoff.ko.md) · [From storage to display](research/catch-renew-handoff.ko.md) · [Run a matched trial](research/catch-renew-handoff-adoption.ko.md) · [SQLite relay](research/catch-renew-handoff-relay.ko.md) · [Eight-year polling comparison](research/catch-renew-handoff-data.ko.md)

[Measure a second delivery route](docs/renew-backstop.ko.html) · [Offline pilot](pilot/renew-backstop.ko.md) · [Actual sale deadlines and storage receipts](research/catch-renew-backstop.ko.md) · [Matched shop comparisons](research/catch-renew-backstop-adoption.ko.md) · [Outages and delivery budgets](research/catch-renew-backstop-data.ko.md)

[Trace a late discount alert](docs/renew-postmark.ko.html) · [Offline pilot](pilot/renew-postmark.ko.md) · [WooCommerce delivery and virtual displays](research/catch-renew-postmark.ko.md) · [Merchant measurement guide](research/catch-renew-postmark-adoption.ko.md) · [Four years of French fuel reports](research/catch-renew-postmark-data.ko.md)

[New discounts after signup](docs/renew-intraday.ko.html) · [Offline guide](pilot/renew-intraday.ko.md) · [From a saved product to a timed display](research/catch-renew-intraday.ko.md) · [Hourly marketplace prices](research/catch-renew-intraday-market.ko.md) · [Queensland replay](research/catch-renew-intraday-retail.ko.md) · [Price signals](research/catch-renew-intraday-signal.ko.md) · [Message limits](research/catch-renew-intraday-capacity.ko.md)

[Daily price check](docs/renew-daybook.ko.html) · [Offline walkthrough](pilot/renew-daybook.ko.md) · [Regional shipping and timed alerts](research/catch-renew-daybook.ko.md) · [Marketplace replay](research/catch-renew-daybook-market.ko.md) · [Retail replay](research/catch-renew-daybook-retail.ko.md) · [WooCommerce CSV](research/catch-renew-daybook-woo.ko.md) · [Surcharges](research/catch-renew-daybook-adjust.ko.md)

[Compare three price sources](docs/renew-stitch.ko.html) · [Offline kit](pilot/renew-stitch.ko.md) · [First-day recovery and shared errors](research/catch-renew-stitch.ko.md) · [Merchant calendar audit](research/catch-renew-stitch-calendar.ko.md) · [Missing hours](research/catch-renew-stitch-timing.ko.md) · [Cost of independent checks](research/catch-renew-stitch-cost.ko.md)

[First day on a new device](docs/renew-arrival.ko.html) · [Local MCP exercise](pilot/renew-arrival.ko.md) · [Screens before expiry](research/catch-renew-arrival.ko.md) · [Seller versus market](research/catch-renew-arrival-scope.ko.md) · [Collecting independent prices](research/catch-renew-arrival-history.ko.md) · [Missing advance notices](research/catch-renew-arrival-notice.ko.md) · [Choosing an exercise](research/catch-renew-arrival-entry.ko.md)

[Seven-day price comparison](docs/renew-usual.ko.html) · [Offline pilot](pilot/renew-usual.ko.md) · [Screens and errors](research/catch-renew-usual.ko.md) · [Daily prices](research/catch-renew-usual-history.ko.md) · [Time of day](research/catch-renew-usual-timing.ko.md) · [Checking independent receipts](research/catch-renew-usual-proof.ko.md)

[Missed shipping price drops](docs/renew-reprice.ko.html) · [Offline exercise](pilot/renew-reprice.ko.md) · [Two observations and delivery before expiry](research/catch-renew-reprice.ko.md) · [Fee signals](research/catch-renew-reprice-events.ko.md) · [Order history replay](research/catch-renew-reprice-history.ko.md)

[Free shipping thresholds](docs/renew-rateshift.ko.html) · [Price band and local CSV](pilot/renew-rateshift.ko.md) · [240 distinct items](research/catch-renew-rateshift.ko.md) · [Shopping histories](research/catch-renew-rateshift-history.ko.md) · [WooCommerce signals](research/catch-renew-rateshift-hooks.ko.md) · [Subscriber costs](research/catch-renew-rateshift-bytes.ko.md)

[Shared guest estimates](docs/renew-relaycart.ko.html) · [Offline guide](pilot/renew-relaycart.ko.md) · [Demand CSV](pilot/renew-relaycart-demand.ko.md) · [Live price changes](research/catch-renew-relaycart.ko.md) · [Historical demand](research/catch-renew-relaycart-history.ko.md) · [Shipping exceptions](research/catch-renew-relaycart-zone.ko.md)

[Free shipping calculator](docs/renew-twins.ko.html) · [Merchant guide](pilot/renew-twins.ko.md) · [When a second cart helps](pilot/renew-twins-retry.ko.md) · [On-screen results](research/catch-renew-twins.ko.md) · [Shipping settings](research/catch-renew-twins-export.ko.md) · [Longer histories](research/catch-renew-twins-history.ko.md) · [Merchant coverage](research/catch-renew-twins-coverage.ko.md)

[One cart across stores](docs/renew-outbid.ko.html) · [Merchant kit](pilot/renew-outbid.ko.md) · [Local MCP](pilot/renew-outbid-mcp.ko.md) · [Display measurements](research/catch-renew-outbid.ko.md) · [KRW shipping projection](research/catch-renew-outbid-adoption.ko.md) · [Seller incentives](research/catch-renew-outbid-asin.ko.md) · [Public fee revisions](research/catch-renew-outbid-stamp.ko.md)

[One alert across stores](docs/renew-rival.ko.html) · [Offline pilot](pilot/renew-rival.ko.md) · [Paired display trials](research/catch-renew-rival.ko.md) · [Clock offsets](research/catch-renew-rival-clock.ko.md) · [Merchant incentives](research/catch-renew-rival-gain.ko.md) · [Shared price history](research/catch-renew-rival-windows.ko.md)

[Queue traffic from 2,000 local watchers](docs/renew-floor.ko.html) · [Shadow CSV pilot](pilot/renew-floor.ko.md) · [Four local stores](research/catch-renew-floor.ko.md) · [Historical orders](research/catch-renew-floor-history.ko.md) · [Shipping guarantees](research/catch-renew-floor-adoption.ko.md)

[First check timing](docs/renew-phase.ko.html) · [Offline CSV pilot](pilot/renew-phase.ko.md) · [Five store runs](research/catch-renew-phase.ko.md) · [Capacity model](research/catch-renew-phase-frontier.ko.md) · [Store rollout](research/catch-renew-phase-adoption.ko.md)

[Local screen check](docs/renew-evidence.ko.html) · [Two-file pilot](pilot/renew-evidence.ko.md) · [Offline FCM adapter](pilot/renew-evidence-join.ko.md) · [Clock and delay experiment](research/catch-renew-evidence.ko.md) · [Observation gaps](research/catch-renew-evidence-sampling.ko.md)

[Deadline replay and feed check](docs/renew-dispatch.ko.html) · [Offline guide](pilot/renew-dispatch.ko.md) · [Three shops and four virtual screens per run](research/catch-renew-dispatch.ko.md) · [One worker serving 728 carts](research/catch-renew-burst.ko.md) · [Staggered arrivals](research/catch-renew-stream.ko.md) · [Field pilot](research/catch-renew-dispatch-adoption.ko.md)

[Second discount timing](docs/renew-roundtrip.ko.html) · [CSV and agent kit](pilot/renew-roundtrip.ko.md) · [From a price change to the screen](research/catch-renew-roundtrip.ko.md) · [Prior prices and stock](research/catch-renew-chain-woo.ko.md) · [Five quarters of delayed signals](research/catch-renew-chain-delay.ko.md) · [Getting started](research/catch-renew-chain-adoption.ko.md) · [Nine-quarter price replay and store budgets](research/catch-renew-roundtrip-prices.ko.md)

[Weekly cart budget](docs/renew-bank.ko.html) · [Local adapter](pilot/renew-bank.ko.md) · [Nine-quarter replay](research/catch-renew-bank.ko.md) · [Strict cap](research/catch-renew-bank-limit.ko.md) · [Shop trials](research/catch-renew-bank-shop.ko.md) · [Signal recovery](research/catch-renew-bank-sync.ko.md) · [OpenClaw displays](research/catch-renew-bank-host.ko.md)

[Closed-tab delivery](docs/renew-doorbell.ko.html) · [Offline extension](pilot/renew-doorbell.ko.md) · [Pixel timing](research/catch-renew-doorbell.ko.md) · [Signal loss](research/catch-renew-doorbell-price.ko.md) · [Store updates](research/catch-renew-doorbell-source.ko.md) · [OpenClaw wake](research/catch-renew-doorbell-host.ko.md)

[Repeat discounts](docs/renew-encore.ko.html) · [Seller and assistant kit](pilot/renew-encore.ko.md) · [Measured comparison](research/catch-renew-encore.ko.md) · [14 million price rows](research/catch-renew-encore-data.ko.md) · [Weekly timing](research/catch-renew-encore-wake.ko.md) · [Changing a product](research/catch-renew-encore-woo.ko.md) · [Missing records](research/catch-renew-encore-gap.ko.md)

[From an alert to the cart](docs/renew-honour.ko.html) · [Pilot](pilot/renew-honour.ko.md) · [Real cart outcomes](research/catch-renew-honour.ko.md) · [Adoption options](research/catch-renew-honour-adoption.ko.md)

[Native coupons and price caps](research/catch-renew-honour-woo.ko.md) · [Pixels during a stall](research/catch-renew-honour-stall.ko.md) · [Seller support costs](research/catch-renew-honour-cost.ko.md)

[Alert timing and seller cost lab](docs/renew-crossing.ko.html) · [Two CSV files](pilot/renew-crossing.ko.md) · [Delivery and price changes](research/catch-renew-crossing.ko.md)

[Coalescing requests](research/catch-renew-crossing-merge.ko.md) · [14.98 million observed prices](research/catch-renew-crossing-cost.ko.md) · [Preparing carts](research/catch-renew-crossing-woo.ko.md) · [Restoring missed history](research/catch-renew-crossing-host.ko.md)

[Try a timed cart check (한국어)](docs/renew-finishline.ko.html) · [Pilot](pilot/renew-finishline.ko.md) · [Live cart to screen](research/catch-renew-finishline.ko.md)

[Adoption paths](research/catch-renew-finishline-adoption.ko.md) · [Stable rows and visible pixels](research/catch-renew-finishline-device.ko.md) · [Batch comparison](research/catch-renew-finishline-native.ko.md) · [Session fees](research/catch-renew-finishline-native-state.ko.md)

[Try a WooCommerce export (한국어)](docs/renew-shelfstart.ko.html) · [Pilot](pilot/renew-shelfstart.ko.md) · [Collect observations](pilot/renew-shelfstart-batch.ko.md) · [Compare a Klaviyo report](pilot/renew-shelfstart-overlap.ko.md)

[Adoption research](research/catch-renew-shelfstart-adoption.ko.md) · [Hidden stock and retries](research/catch-renew-shelfstart-woo.ko.md) · [HTML and JSON with equal evidence](research/catch-renew-shelfstart-paired.ko.md) · [128-item comparison](research/catch-renew-shelfstart-batch.ko.md) · [7.4M quotes and verification costs](research/catch-renew-shelfstart-peaks.ko.md)

[When to wake the agent](docs/renew-roster.ko.html) · [Device kit and MCP](pilot/renew-roster.ko.md) · [250 scheduled and subscribed screens](research/catch-renew-reopen-retry.ko.md)

[OpenClaw and multi-item costs](research/catch-renew-roster.ko.md) · [Timers and lost wake signals](research/catch-renew-roster-wake.ko.md) · [Python SDK compatibility](research/catch-renew-roster-python.ko.md) · [Brief fee increases](research/catch-renew-roster-python-pulse.ko.md) · [Overlap across 128 devices](research/catch-renew-roster-history.ko.md) · [A bit of evidence on reconnect](research/catch-renew-roster-history-rejoin.ko.md)

[Check again after expiry](docs/renew-reopen.ko.html) · [Try the agent and seller](pilot/renew-reopen.ko.md) · [Live store trials](research/catch-renew-reopen.ko.md)

[Subscriptions and timers](research/catch-renew-reopen-watch.ko.md) · [Local database costs](research/catch-renew-reopen-idle.ko.md) · [Scheduled WooCommerce sales](research/catch-renew-cron.ko.md) · [Measured HTTP costs](research/catch-renew-wire.ko.md) · [55 promotion snapshots · noncommercial research](research/catch-renew-overtime.ko.md)

[Withdraw a stale alert](docs/renew-sentry.ko.html) · [Try the agent](pilot/renew-sentry.ko.md) · [Seller MCP setup](pilot/renew-sentry-mcp.ko.md)

[144 store and display trials](research/catch-renew-sentry.ko.md) · [Announced expiry and display time](research/catch-renew-cutoff.ko.md) · [Restart after cancellation](research/catch-renew-retract.ko.md) · [Cost of shared price updates](research/catch-renew-attrition.ko.md)

[A one-won difference](docs/renew-runner.ko.html) · [Try the agent](pilot/renew-runner.ko.md) · [Record a store change](pilot/renew-capture.ko.md)

[Store to screen](research/catch-renew-runner.ko.md) · [Store capture](research/catch-renew-capture.ko.md) · [New public prices](research/catch-renew-unseen.ko.md) · [Stock holds and gaps](research/catch-renew-coverage.ko.md) · [Time after checkout checks](research/catch-renew-age.ko.md) · [Shared anonymous checks](research/catch-renew-fanout.ko.md) · [When to verify the price](research/catch-renew-promise.ko.md)

[Was the alert visible?](docs/renew-show.ko.html) · [Check a price sheet](docs/renew-show.ko.html#shop) · [WooCommerce collector](pilot/renew-clerk.ko.md) · [Connect an agent](pilot/renew-show.ko.md)

[Seller evidence and adoption](research/catch-renew-paired.ko.md) · [Cart comparisons](research/catch-renew-clerk.ko.md) · [Gaps in capture](research/catch-renew-sampling.ko.md) · [Observed prices](research/catch-renew-natural.ko.md) · [Missed screens](research/catch-renew-show.ko.md) · [Competing receivers](research/catch-renew-show-races.ko.md) · [Display readiness](research/catch-renew-gate.ko.md) · [Waiting and deadlines](research/catch-renew-grace.ko.md)

[A persistent local inbox](docs/renew-pocket.ko.html) · [Connect store data](pilot/renew-pocket.ko.md) · [Compare 40 documents](docs/renew-show.ko.html#compare) · [MCP setup](pilot/renew-pocket-mcp.ko.md)

[Recovering a local inbox](research/catch-renew-pocket.ko.md) · [Mid-edit prices](research/catch-renew-interleave.ko.md) · [Out-of-sample price histories](research/catch-renew-gaps.ko.md)

[Delivery and discounts](docs/renew-landed.ko.html) · [Check a price sheet](pilot/renew-landed.ko.md) · [Shifting gaps in stock alerts](docs/renew-blindspot.ko.html) · [A stopped assistant](docs/renew-lease.ko.html) · [Private coupons and shipping](docs/renew-frontier.ko.html)

[Delivered cost and re-entry](research/catch-renew-landed.ko.md) · [Long histories](research/catch-renew-span.ko.md) · [Changing event gaps](research/catch-renew-blindspot.ko.md) · [Stale desktop alerts](research/catch-renew-lease.ko.md) · [Private coupons](research/catch-renew-frontier.ko.md)

[Stock on screen](docs/renew-rebound.ko.html) · [Grade a timeline](pilot/renew-rebound.ko.md) · [Missing stock events](docs/renew-vacancy.ko.html) · [A missing receipt](docs/renew-acknowledge.ko.html) · [Smaller transfers on both sides](docs/renew-partition.ko.html)

[Availability on screen](research/catch-renew-rebound.ko.md) · [Withdrawing a stale alert](research/catch-renew-veto.ko.md) · [Missing release signals](research/catch-renew-vacancy.ko.md) · [Notification receipts](research/catch-renew-acknowledge.ko.md) · [Origin and device transfers](research/catch-renew-partition.ko.md)

[Shared stock checks](docs/renew-circulate.ko.html) · [Use shop totals](pilot/renew-circulate.ko.md) · [When a hold expires](docs/renew-unhold.ko.html) · [Combining store prices](docs/renew-locality.ko.html) · [Recovering interrupted alerts](docs/renew-takeover.ko.html)

[Shared stock and personal quotes](research/catch-renew-circulate.ko.md) · [Compact delegation](research/catch-renew-maskquote.ko.md) · [Release and recapture](research/catch-renew-unhold.ko.md) · [Store scope](research/catch-renew-locality.ko.md) · [Sender recovery](research/catch-renew-takeover.ko.md)

[Compare last-minute choices](docs/renew-shortlist.ko.html) · [Replay locally](pilot/renew-shortlist.ko.md) · [Concurrent stock holds](docs/renew-contend.ko.html) · [Competing for one item](docs/renew-pressure.ko.html) · [Overlapping alerts](docs/renew-overlap.ko.html)

[Choosing between sale items](research/catch-renew-shortlist.ko.md) · [Cost of one final check](research/catch-renew-lastcall.ko.md) · [Concurrent holds](research/catch-renew-contend.ko.md) · [Exposure in transaction replays](research/catch-renew-pressure.ko.md) · [Duplicate alerts and queues](research/catch-renew-overlap.ko.md)

[Check held stock](docs/renew-headroom.ko.html) · [Try a local CSV](pilot/renew-headroom.ko.md) · [Checking cart quantities](docs/renew-quantities.ko.html) · [Conflicting stock signals](docs/renew-stockflags.ko.html) · [Correcting the displayed price](docs/renew-revise.ko.html)

[Temporary holds and timely notifications](research/catch-renew-headroom.ko.md) · [Watch lists and costs](research/catch-renew-headroom-cost.ko.md) · [Measured Store API extension](research/catch-renew-extend.ko.md) · [Quantities and backorders](research/catch-renew-quantities.ko.md) · [Two availability fields](research/catch-renew-stockflags.ko.md) · [Price corrections](research/catch-renew-revise.ko.md)

[Compare store prices](docs/renew-broadcast.ko.html) · [Try your CSV](pilot/renew-broadcast.ko.md) · [Learning the sale calendar](docs/renew-week.ko.html) · [Scheduled offers before launch](docs/renew-planned.ko.html) · [After the agent stops](docs/renew-guard-live.ko.html)

[Resuming a public stream](research/catch-renew-broadcast.ko.md) · [Learning the weekly schedule](research/catch-renew-week.ko.md) · [4.89 million more archive rows](research/catch-renew-deeper.ko.md) · [Cross-store errors](research/catch-renew-branch.ko.md) · [Compressed replies](research/catch-renew-wirecost.ko.md) · [Closing a stopped agent’s alerts](research/catch-renew-guard-live.ko.md) · [Scheduled sale visibility](research/catch-renew-planned.ko.md)

**Price history, cart and notification exercises**
[One alert for sixteen products](docs/renew-bell.ko.html) · [Try the seller HTML](pilot/renew-bell.ko.md) · [WooCommerce deadlines](docs/renew-markup.ko.html) · [How much history?](docs/renew-minimum.ko.html) · [Check expired alerts](docs/renew-clear.ko.html) · [Check your webhook](docs/renew-hook.ko.html) · [Restart the agent](docs/renew-command.ko.html) · [Recover a receipt](docs/renew-cursor.ko.html)

[One alert before a real sale ends](research/catch-renew-bell.ko.md) · [Historical lists with missing prices](research/catch-renew-baskets.ko.md) · [WooCommerce in three time zones](research/catch-renew-markup.ko.md) · [Compact observation records](research/catch-renew-minimum.ko.md) · [Prices that reappear after expiry](research/catch-renew-clear.ko.md)

[Ten-minute pilot](pilot/renew-command.ko.md) · [504 webhook posts](research/catch-renew-hook.ko.md) · [4.6 seconds after restarting OpenClaw](research/catch-renew-command.ko.md) · [40 process interruptions](research/catch-renew-cursor.ko.md) · [Learn from paid checks](research/catch-renew-adapt.ko.md) · [Keep the learned order](research/catch-renew-adapt-priority.ko.md) · [Mistakes and real changes](research/catch-renew-adapt-stop.ko.md)

[Try your own price and alert history](docs/renew-inbox.ko.html) · [Kit instructions](pilot/renew-inbox.ko.md) · [Compare delayed updates](docs/renew-saves.ko.html) · [Product saves to desktop](research/catch-renew-saves.ko.md) · [HTML and JSON-LD conflicts](research/catch-renew-reader.ko.md) · [Restoring history after missed editions](research/catch-renew-jump.ko.md) · [Uneven coverage](research/catch-renew-patchy.ko.md) · [Returning agents with memory](research/catch-renew-patchy-memory.ko.md)

[Five-minute introduction](pilot/renew-onboarding.ko.md) · [Four merchant pages with one reader](research/catch-renew-card.ko.md) · [When the regular price returns](research/catch-renew-rollover.ko.md) · [Compare real notification crops](docs/renew-shelf.ko.html) · [Browser alarms and screen evidence](research/catch-renew-shelf.ko.md) · [40-second offline extension exercise](pilot/renew-shelf.ko.md) · [Explore store costs](docs/renew-native.ko.html) · [168 quotes per arm](research/catch-renew-native.ko.md) · [Scheduling from historical prices](research/catch-renew-clockfit.ko.md)

[80 browser records after a wake event](docs/renew-wake.ko.html) · [Rewritten start dates](research/catch-renew-wake.ko.md) · [Items per alert](research/catch-renew-digest.ko.md) · [Cart transfer calculator](docs/renew-quote.ko.html) · [Short quotes](research/catch-renew-quote.ko.md) · [Optimized native WooCommerce calls](research/catch-renew-fields.ko.md) · [Agent exercise](pilot/renew-wake.ko.md)

[After the tab closes](docs/renew-notice.ko.html) · [Coles and service-worker measurements](research/catch-renew-notice.ko.md) · [Separate seller evidence from timing](docs/renew-factor.ko.html) · [Matched policy replay](research/catch-renew-factor.ko.md) · [Private cart measurements](research/catch-renew-cart.ko.md) · [Create a seller page](pilot/renew-page.ko.md)

[24 lab pairs and CSV audit](docs/renew-audit.ko.html) · [Paired observations](pilot/renew-audit.ko.md) · [Live displays and transfer measurements](research/catch-renew-relay.ko.md) · [Seller and assistant demo](pilot/renew-relay.ko.md)

[Scheduled checks and missing signals](docs/renew-fallback.ko.html) · [86 observations](research/catch-renew-fallback.ko.md) · [How early to check](research/catch-renew-lead.ko.md) · [Pilot with a store](research/catch-renew-fallback-adoption.ko.md)

[Shared checks](docs/renew-cohort.ko.html) · [Batching by observation time](research/catch-renew-cohort.ko.md) · [Compact public signals](research/catch-renew-ids.ko.md) · [Woolworths and Coles replay](research/catch-renew-external.ko.md)

[Signal timing](docs/renew-prompt.ko.html) · [Polling frequency](research/catch-renew-cadence.ko.md) · [Late signals](research/catch-renew-prompt.ko.md) · [Transfer calculator](docs/renew-cost.ko.html) · [Public feed sizes](research/catch-renew-signal-cost.ko.md) · [Seller storage](research/catch-renew-atomic.ko.md)

[Timer and display](docs/renew-alarm.ko.html) · [Restored jobs](research/catch-renew-alarm.ko.md) · [Overdue jobs](research/catch-renew-overdue.ko.md) · [Adoption worksheet](pilot/renew-alarm.ko.md)

[Repair missing prices](docs/renew-repair.ko.html) · [Six methods across 144 screens](research/catch-renew-repair.ko.md) · [Tracing 24 ambiguous cases](research/catch-renew-ambiguity.ko.md) · [OpenClaw runtime](research/catch-renew-openclaw.ko.md) · [Durable publishing cost](research/catch-renew-journal.ko.md)

[Reconnecting agents](docs/renew-reconnect.ko.html) · [Timed display trial](research/catch-renew-reconnect.ko.md) · [Local MCP demo](pilot/renew-reconnect.ko.md) · [Subscription gaps](research/catch-renew-reconnect-sdk.ko.md) · [Host support](research/catch-renew-reconnect-adoption.ko.md) · [Recover interrupted work](research/catch-renew-recover.ko.md) · [Retention in 84,000 windows](research/catch-renew-retention.ko.md) · [Incremental publishing](research/catch-renew-step.ko.md)

[Lookback comparison](docs/renew-lookup.ko.html) · [Local MCP](pilot/renew-lookup.ko.md) · [Selections in eight markets](research/catch-renew-lookup.ko.md) · [Sparse history](research/catch-renew-holdout.ko.md) · [Two new retail chains](research/catch-renew-chain.ko.md) · [Cost across watch lists](research/catch-renew-cost.ko.md)

[Observed displays](docs/renew-display.ko.html) · [Methods and replication](research/catch-renew-delivery.ko.md) · [Budgeted selection on 7,500 retail histories](research/catch-renew-budget.ko.md) · [Offline agent](pilot/renew-delivery.ko.md) · [Host integration](pilot/renew-delivery-host.ko.md)

[Two sparse checks](docs/renew-calendar.ko.html) · [Offline kit](pilot/renew-calendar.ko.md) · [Thirty time windows](research/catch-renew-calendar.ko.md) · [Four retail archives](research/catch-renew-serbia.ko.md) · [Cutoff replay](research/catch-renew-serbia-packet.ko.md) · [Gzipped prices](research/catch-renew-bytes.ko.md)

[Price history and returning discounts](docs/catch-window.ko.html#renew) · [Host and store guide](pilot/catch-renew.ko.md) · [64 isolated screens](research/catch-renew.ko.md) · [Eight markets](research/catch-renew-prices.ko.md) · [Promotion IDs in 59 editions](research/catch-renew-history.ko.md) · [55 additional editions](research/catch-renew-panel.ko.md) · [Adoption](research/catch-renew-adoption.ko.md)

[Display history](docs/catch-window.ko.html#seen) · [Local setup](pilot/catch-seen.ko.md) · [Equal checkout budgets](research/catch-seen.ko.md) · [755 post-registration conditions](research/catch-seen-start.ko.md) · [59 retail editions](research/catch-seen-history.ko.md) · [Bounds and duplicates](research/catch-seen-bounds.ko.md) · [Display evidence](research/catch-seen-adoption.ko.md)

[New offers after a cache fill](docs/catch-window.ko.html#echo) · [Host setup](pilot/catch-echo.ko.md) · [88 screens and 800 independent carts](research/catch-echo.ko.md) · [55 daily retail announcements](research/catch-echo-history.ko.md) · [Rebuild on refresh](research/catch-echo-replay.ko.md)

[Changing shipping thresholds](docs/catch-window.ko.html#fare) · [Merchant and agent kit](pilot/catch-fare.ko.md) · [Quote lifetime and 48 isolated screens](research/catch-fare.ko.md) · [2,801 historical baskets](research/catch-fare-history.ko.md) · [Two checks without a known threshold](research/catch-fare-counter.ko.md)

[Shared reads for 100 agents](docs/catch-window.ko.html#pool) · [Agent setup](pilot/catch-pool.ko.md) · [Isolated screens and 3,184 basket checks](research/catch-pool.ko.md) · [Order histories](research/catch-pool-history.ko.md) · [Layout](research/catch-pool-layout.ko.md) · [Timing](research/catch-pool-timing.ko.md) · [Adoption](research/catch-pool-adoption.ko.md)

[Compare expiry lookups for 1–100 products](docs/catch-window.ko.html#notice) · [Merchant and agent guide](pilot/catch-notice.ko.md) · [Isolated screens and missed updates](research/catch-notice.ko.md) · [WooCommerce timings](research/catch-notice-shop.ko.md) · [14 retail editions](research/catch-notice-history.ko.md) · [Existing alternatives](research/catch-notice-adoption.ko.md)

[Changes after checkout verification](research/catch-batch.ko.md) · [Existing WooCommerce fields](research/catch-batch-adoption.ko.md) · [61 retail snapshots](research/catch-batch-history.ko.md) · [100 live products](research/catch-batch-shop.ko.md) · [Split approved visits](research/catch-batch-split.ko.md) · [Rotate candidates](research/catch-batch-order.ko.md)

[Include unannounced sales](docs/catch-window.ko.html#partial) · [Agent setup](pilot/catch-gap.ko.md) · [Visit spacing](research/catch-gap.ko.md) · [First observation and later discovery](research/catch-gap-history.ko.md) · [Mexican price histories](research/catch-gap-trace.ko.md) · [WooCommerce sale checks](research/catch-gap-shop.ko.md) · [Local checks in a single process](research/catch-gap-session.ko.md)

[Check several products in two visits](docs/catch-window.ko.html) · [Local scheduling kit](pilot/catch-window.ko.md) · [Schedule comparisons](research/catch-window.ko.md) · [WooCommerce export](pilot/catch-window-woo.ko.md) · [Retail notices](research/catch-window-history.ko.md) · [Time zones in Chromium](research/catch-window-adoption.ko.md)

[Test a stale price list](docs/catch-beacon.ko.html) · [Store and agent setup](pilot/catch-beacon.ko.md) · [Revision checks](research/catch-beacon.ko.md) · [WooCommerce publishing](research/catch-beacon-woo.ko.md) · [Replay of retail prices](research/catch-beacon-trace.ko.md) · [Chromium service worker experiment and adoption test](research/catch-beacon-adoption.ko.md)

[Audit a merchant CSV](docs/catch-ledger.ko.html) · [Receipt-aware watch](pilot/catch-ledger-watch.ko.md) · [Evidence and lift limits](research/catch-ledger.ko.md) · [Retail circulars](research/catch-ledger-panel.ko.md) · [Prices and coupons](research/catch-ledger-sources.ko.md) · [Measured carts](research/catch-ledger-woo.ko.md)

[Repeat sales at the same price](docs/catch-field.ko.html) · [Merchant and watcher kit](pilot/catch-field.ko.md) · [Timely alerts and checkout budgets](research/catch-field.ko.md) · [WooCommerce](research/catch-field-woo.ko.md) · [OpenClaw](research/catch-field-host.ko.md) · [Public data and adoption](research/catch-field-adoption.ko.md)

[Recover missed offers](docs/catch-delta.ko.html) · [Run locally](pilot/catch-delta.ko.md) · [Measured transfers](research/catch-delta.ko.md) · [Device display](research/catch-delta-screen.ko.md) · [Retail revisions](research/catch-delta-panel.ko.md) · [MCP SDK](research/catch-delta-mcp.ko.md) · [Adoption study](research/catch-delta-adoption.ko.md)

[Inspect a campaign calendar](docs/catch-origin.ko.html) · [Seller and agent kit](pilot/catch-origin.ko.md) · [Campaign identity](research/catch-origin.ko.md) · [Local MCP](research/catch-origin-mcp.ko.md) · [1,400 carts](research/catch-origin-woo.ko.md) · [Retail workload](research/catch-origin-panel.ko.md) · [Integration study](research/catch-origin-adoption.ko.md)

[Explore a repeat sale](docs/catch-bridge.ko.html) · [Run the merchant and agent example](pilot/catch-bridge.ko.md) · [Cafe24 inputs](pilot/catch-bridge-cafe.ko.md) · [Native display comparison](research/catch-bridge.ko.md) · [WooCommerce trials](research/catch-bridge-woo.ko.md) · [Campaign lookup costs](research/catch-bridge-cost.ko.md)

[Choose today's review](docs/catch-clock.ko.html) · [Store CSV exercise](pilot/catch-clock.ko.md) · [Retail dates across two periods](research/catch-clock.ko.md) · [Browser display](research/catch-clock-screen.ko.md) · [Cafe24 adoption](research/catch-clock-adoption.ko.md) · [Timed summaries over HTTPS](research/catch-clock-wire.ko.md) · [Selective early review](research/catch-clock-wire-delay.ko.md)

[Check a repeat discount](docs/catch-share.ko.html) · [Offline integration](pilot/catch-share.ko.md) · [HTTPS and CPU](research/catch-share.ko.md) · [Repeat decisions](research/catch-share-repeat.ko.md) · [Merchant adoption](research/catch-share-adoption.ko.md) · [Shared requests](research/catch-share-grid.ko.md) · [Uneven intervals](research/catch-share-interval.ko.md) · [Seller updates](research/catch-share-index.ko.md)

[Try the HTML and JSON exercise](docs/catch-cross.ko.html) · [Queensland recovery decisions](research/catch-cross.ko.md) · [Polling intervals](research/catch-cross-poll.ko.md) · [After a price drop in France](research/catch-cross-fuel.ko.md) · [UK half-hourly tariffs](research/catch-cross-tariff.ko.md) · [Integration example](pilot/catch-cross.ko.md)

[Which agent should get an alert?](docs/catch-span.ko.html) · [Matched WooCommerce displays](research/catch-span.ko.md) · [Two reads across private price limits](research/catch-span-history.ko.md) · [Display time after a delayed cart response](research/catch-span-dwell.ko.md) · [Local Python example](pilot/catch-span.ko.md)

[Compare saved merchant exports](docs/catch-proof.ko.html) · [Price clocks](docs/catch-proof.ko.html#clock) · [Quickstart and code](research/catch-proof.ko.md) · [Naver fields](research/catch-proof-naver.ko.md) · [Observation cadence](research/catch-proof-history.ko.md) · [Grocery replay](research/catch-proof-retail.ko.md) · [Effective times](research/catch-proof-clock.ko.md) · [Freshness errors](research/catch-proof-age.ko.md)

<details>
<summary>Earlier merchant and agent exercises</summary>

[Same price, new deal? (한국어)](docs/lantern-latch-pulse-gap.ko.html). The replay sends no notifications and places no orders.

#### Test your store
- **Saved price lists** · [Compare Google product feed snapshots in KRW](docs/lantern-latch-feed.ko.html) locally. A price drop can flag a possible deal. Changes between snapshots may go unseen. [Method and limits](research/lantern-latch-feed.ko.md) · [Create a public file and test a returning assistant](docs/catch-follow.ko.html)
- **Scheduled sales** · [Check the dates in one feed](docs/launch.ko.html) or compare them with saved WooCommerce data. [Merchant guide](pilot/launch.ko.md) · [Log changed products](docs/lantern-latch-pulse-gap.ko.html#journal) · [Compare early checks](docs/lantern-latch-pulse-gap.ko.html#early) · [Store tests and five years of price data](research/lantern-latch-pulse-gap-events.ko.md)
- **Did the price change again?** [Test restarts and plan store rechecks](docs/catch-carry.ko.html) · [Four months of publication costs and display trials](research/catch-carry.ko.md) · [Compare duplicate displays](docs/catch-inbox.ko.html#cards) · [Try different histories on a store CSV](docs/catch-store.ko.html#factor) · [Run the local pilot](pilot/catch.ko.md) (한국어).
- **When the price feed goes offline**, [compare a current price with two observations on the same product (한국어)](docs/catch-detour.ko.html) · [WooCommerce display results and limits](research/catch-detour.ko.md).
- **Connect a store and an agent.** [Watch the five seconds after a missed signal (한국어)](docs/catch-signal.ko.html) · [Merchant and agent quickstart](pilot/catch-signal-start.ko.md) · [Compare four approaches on your own price files](docs/catch-scout.ko.html#source) · [Connect a dated export](pilot/catch-source.ko.md) · [Verify a cart](pilot/catch-source-cart.ko.md) · [Reconnect OpenClaw](pilot/catch-scout-host.ko.md) · [Try HTTPS sync on two devices](docs/catch-scout.ko.html#sync)
- **Check for stale prices.** [Compare display length and merchant timing](docs/lantern-latch-pulse-gap-window.ko.html) · [Try your own price records](pilot/lantern-latch-pulse-gap-window.ko.md) · [Results when cancellation fails](research/lantern-latch-pulse-gap-window.ko.md) (한국어).
- **Plan deliveries to many devices.** [Size groups with local price records](docs/lantern-latch-pulse-gap-window-topics.ko.html) · [Separate publisher, relay and device](pilot/lantern-latch-pulse-gap-window-topics.ko.md) · [Test the 100× claim](research/lantern-latch-pulse-gap-window-topics.ko.md) (한국어). · [Resume a local watch after a restart](docs/lantern-latch-pulse-gap-window-topics.ko.html#resume) · [Python setup](pilot/lantern-latch-pulse-gap-window-resume.ko.md) · [Screen and outage evidence](research/lantern-latch-pulse-gap-window-resume.ko.md) · [Compare two screens and seller timing](docs/lantern-latch-pulse-gap-window-pair.ko.html) · [Why a backup can still miss a sale](research/lantern-latch-pulse-gap-window-pair.ko.md)
- [Compare price history across HTML and JSON](docs/lantern-latch-pulse-gap-window-recheck.ko.html) · [Store, retail and recovery evidence](research/lantern-latch-pulse-gap-window-recheck.ko.md) · [Size your store’s price history from local files (한국어)](docs/lantern-latch-pulse-pool.ko.html). [Publish one history for different private budgets](pilot/lantern-latch-pulse-pool.ko.md) and [inspect timely displays and failure cases](research/lantern-latch-pulse-pool.ko.md). [Compare per-item histories](docs/lantern-latch-pulse.ko.html#local) · [WooCommerce lab](pilot/lantern-latch-pulse.ko.md) · [40 reads and two historical panels](research/lantern-latch-pulse-woo.ko.md) [Recover a private watch](pilot/lantern-latch-pulse-gap.ko.md) · [Evidence and costs](research/lantern-latch-pulse-gap.ko.md) · [Check a weekly journal or two saved quotes (한국어)](docs/lantern-latch-pulse-gap-window-priority.ko.html)

#### Agent developers
- [Test price histories and delayed enrollment with your own CSV (한국어)](docs/lantern-latch-pulse-gap-window-overlap-run.ko.html)
- **Try the Go seller and Node.js agent.** [Download the exercise](docs/lantern-latch-pulse-gap-window-recheck.ko.html#exchange) · [Snapshot contract](examples/resume/CONTRACT.md) · [Transfer costs and counterexamples](research/lantern-latch-pulse-gap-window-exchange.ko.md)
- **Check once-only displays.** [Compare screen records](docs/lantern-latch-pulse-gap-display.ko.html) · [Use three local CSV files](pilot/lantern-latch-pulse-gap-display.ko.md) · [Four controlled WooCommerce comparisons](research/lantern-latch-pulse-gap-display.ko.md) (한국어).
- **Subscribe to a public discount range.** [Try different private budgets](docs/lantern-latch-pulse-gap-band.ko.html) · [Publish and replay a week](pilot/lantern-latch-pulse-gap-band.ko.md) · [Evidence and limits at 500 items](research/lantern-latch-pulse-gap-band.ko.md). Run `python3 -I -B -S OfferWatch-Band.pyz demo`.
- **Before subscribing**, [open a sample 35-day report](docs/lantern-latch-pulse-gap-fit.ko.html) · [Compare retail outcomes, catalog size and HTTP bytes](docs/lantern-latch-pulse-gap.ko.html#scope) · [Replay your journal](pilot/lantern-latch-pulse-gap.ko.md) · [Evidence and counterexamples](research/lantern-latch-pulse-gap-fit.ko.md). On Linux with Python 3.11 or later, run `python3 -I -B OfferWatch-Gap.pyz fit-demo --brief`. [Get the kit](docs/lantern-latch-pulse-gap.ko.html#kit) · [Polling schedules](docs/lantern-latch-pulse-gap.ko.html#rhythm) · [Compare signals](research/lantern-latch-pulse-gap-rhythm.ko.md) · [Resume a shared file](research/lantern-latch-pulse-gap-board.ko.md).
- [Try a manual check](docs/lantern-latch-pulse-assistant.ko.html#review) with `python3 -I -B OfferWatch-Review.pyz` or [connect a personal assistant](pilot/lantern-latch-pulse-assistant.ko.md) and run `python3 -I -B OfferWatch-Assistant.zip demo`. [Compare unwanted prompts](docs/lantern-latch-pulse-assistant.ko.html#intent) · [Estimate adoption targets](docs/lantern-latch-pulse-assistant.ko.html#field) · [Evidence](research/lantern-latch-pulse-intent.ko.md)
- [Try private retries after a missed wake-up (한국어)](docs/lantern-latch-pulse-wake.ko.html#relay). Download the ZIP and run `python3 -I -B OfferWatch-Changes.zip relay demo` to simulate three watches. [Check the cost, delivery evidence and OpenClaw limits](research/lantern-latch-pulse-relay.ko.md)
[Compare four ways to wake an agent (한국어)](docs/lantern-latch-pulse-wake.ko.html). Download the ZIP on that page and try `python3 -I -B OfferWatch-Changes.zip watch demo` to replay a long absence. [Timing evidence and adoption criteria](research/lantern-latch-pulse-wake.ko.md)

**When sales end at different times**, [compare 18 cart and screen trials (한국어)](docs/lantern-latch-pulse.ko.html#timing). Checking each published deadline before opening a cart cut calls from 26 to 17 while preserving all 14 timely item displays. [Study and limitations](research/lantern-latch-pulse-time.ko.md) · [Seller and agent setup](pilot/lantern-latch-pulse.ko.md)

**Follow several products across restarts.** [Try the offline example and download OfferWatch-Changes.zip](docs/lantern-latch-pulse.ko.html). The seller processes one dated export at a time. The device can catch up on missed revisions. [Setup (한국어)](pilot/lantern-latch-pulse.ko.md) · [Measured tradeoffs (한국어)](research/lantern-latch-pulse.ko.md)

[Compare 17 scenarios on four virtual displays (한국어)](docs/lantern-latch-pulse.ko.html#screen). Of 13 eligible item opportunities, current HTML and current JSON each showed 8 on time. HTML with change history and JSON with history on missed revisions each showed 13. [Store experiment, cart checks and overflow (한국어)](research/lantern-latch-pulse-screen.ko.md)

[Compare missed and duplicate alerts using your own prices (한국어)](docs/lantern-latch-receipt.ko.html). Enter a daily delivered total for one product and try a week of missing signals. [Desktop interruptions and seller signals (한국어)](research/lantern-latch-receipt.ko.md)

In [one controlled WooCommerce trial](research/lantern-latch-recovery.ko.md), agents displayed 2 of 6 eligible alerts on time using prices before and after disconnection. The last two distinct prices raised this to 4 of 6. A history retaining earlier price peaks reached 6 of 6 in both HTML and JSON. All four controls that required silence stayed silent. These were designed scenarios with virtual desktops. Customer receipt, repeat use and sales impact remain unverified. [Pilot plan](pilot/plan.md) · [Roadmap](ROADMAP.md)

</details>

[Recover during a feed outage](docs/catch-detour.ko.html) · [Try the merchant and agent files](pilot/catch-detour.ko.md) · [Matched HTML and Store API trials](research/catch-detour.ko.md) · [Real price histories and simulated outages](research/catch-detour-history.ko.md) · [Exact re-entry times for private budgets](research/catch-detour-steps.ko.md)

[Missed price signals, display deadlines and TLS costs](research/catch-signal.ko.md) · [Offline display explorer and trial ZIP](docs/catch-signal.ko.html) · [Subscription size and peak demand](research/catch-signal-history.ko.md) · [Burst load](research/catch-signal-load.ko.md) · [Older devices](research/catch-signal-return.ko.md) · [Batch exports](research/catch-signal-batch.ko.md) · [Onboarding](research/catch-signal-start.ko.md) · [Adoption study](research/catch-signal-adoption.ko.md)

[One merchant, several returning assistants](research/catch-sync.ko.md) · [Run a loopback HTTPS trial](pilot/catch-sync.ko.md) · [Transfer costs](research/catch-sync-transfer.ko.md) · [Repeat verification](research/catch-sync-repeat.ko.md) · [Visible outcomes](research/catch-sync-screen.ko.md) · [Adoption study](research/catch-sync-adoption.ko.md)

[From merchant export to fresh cart](research/catch-source.ko.md) · [Try a local price file](docs/catch-scout.ko.html#source) · [Source timestamps and outages](research/catch-source-history.ko.md) · [Connect the seller and the assistant](pilot/catch-source.ko.md)

[Missed signals and price history](research/catch-scout.ko.md) · [Compare eight approaches in 16 conditions](docs/catch-scout.ko.html) · [Choosing a check under a budget](research/catch-scout-history.ko.md) · [OpenClaw integration](pilot/catch-scout-host.ko.md)

[Price histories and wake timing](research/catch-wake.ko.md) · [Compare 21 scenarios and transfer costs](docs/catch-wake.ko.html) · [Share one local subscription](pilot/catch-wake.ko.md)

[Verify the cart before the deadline](research/catch-finish.ko.md) · [Try a five-second check and download the app](docs/catch-finish.ko.html) · [Adoption research](research/catch-finish-adoption.ko.md)

[When to spend a single price recheck](research/catch-ring.ko.md) · [Try missing a brief sale](docs/catch-ring.ko.html) · [Run a private watch from a public stream](pilot/catch-ring.ko.md)

[One public file, two private watches and six store readers](research/catch-follow.ko.md) · [Try a week of changes](docs/catch-follow.ko.html) · [Test a private reader](pilot/catch-follow.ko.md)

[Recovering skipped price changes](research/catch-pages.ko.md) · [Try your CSV locally](docs/catch-pages.ko.html#ledger) · [Persistent agent walkthrough](pilot/catch-pages.ko.md)

[Preserving pending reviews across updates](research/catch-carry.ko.md) · [Test a restart or calculate seller recheck times](docs/catch-carry.ko.html#spacing) · [Try the offline extension](pilot/catch-carry.ko.md) · [Display retries](docs/catch-card.ko.html) · [Checkout costs](docs/catch-inbox.ko.html#cost)

[One history across three readers and a missing first price](research/catch-wire.ko.md) · [Try two private budgets](docs/catch-wire.ko.html) · [Agent and seller test protocol](pilot/catch-wire.md)

[A card that carries its own receipt](research/catch-card.ko.md) · [Try the in-app display](docs/catch-card.ko.html) · [Inspect three timed replays](docs/catch-inbox.ko.html#cards)

[Matched price histories and restarts during checkout](research/catch-preview.ko.md) · [When local filtering saves tenfold on extra requests](research/catch-cart.ko.md) · [Compare the measured displays and modeled checkout counts](docs/catch-inbox.ko.html#review)

[When a receiver stops after a commit](research/catch-handoff.ko.md) · [When shorter histories miss more discounts](research/catch-factor.ko.md) · [Eight screens and a pilot kit](docs/catch-inbox.ko.html) · [Size histories for your store](docs/catch-store.ko.html#factor)

[Two paths to the same assistant](research/catch-paths.ko.md) · [Measured receipt times](research/catch-network.ko.md) · [Next-month costs and missed receipts](research/catch-budget.ko.md) · [Try a store CSV](docs/catch-store.ko.html)

[How often to reissue a price drop](research/catch.ko.md) · [Replay a missed event](docs/catch.ko.html) · [Run a seller and a private watch](pilot/catch.ko.md)

- [Replay missing updates using local files (한국어)](docs/lantern-latch-pulse-tail.ko.html). [Run the seller and agent separately](pilot/lantern-latch-pulse-tail.ko.md) · [Compare timely displays and recovery costs](research/lantern-latch-pulse-tail.ko.md) · [Compare extra checks (한국어)](docs/lantern-latch-pulse-spare.ko.html) · [HTML and structured prices on four displays](research/lantern-latch-pulse-spare.ko.md)

[What price history adds when agents wait for a first quote](research/lantern-latch-pulse-gap-window-overlap-run.ko.md) · [Test six approaches offline](docs/lantern-latch-pulse-gap-window-overlap-run.ko.html) · [Seller and agent walkthrough](pilot/lantern-latch-pulse-gap-window-overlap-run.ko.md)

[Keeping other price watches running when a row disappears](research/lantern-latch-pulse-gap-window-overlap-partial.ko.md) · [Compare missing rows](docs/lantern-latch-pulse-gap-window-priority.ko.html#partial) · [Try the book and pen replay](pilot/lantern-latch-pulse-gap-window-overlap-partial.ko.md)

[Private watch performance and display deadlines](research/lantern-latch-pulse-gap-window-overlap-batch.ko.md) · [Compare workloads](docs/lantern-latch-pulse-gap-window-priority.ko.html#batch) · [Local replay with multiple watches](pilot/lantern-latch-pulse-gap-window-overlap-batch.ko.md)

[Repeat discounts on five local displays](research/lantern-latch-pulse-gap-window-overlap-shop.ko.md) · [Compare 12 store scenarios](docs/lantern-latch-pulse-gap-window-priority.ko.html#checkout) · [Offline agent check](pilot/lantern-latch-pulse-gap-window-overlap-shop.ko.md)

[Shared price history and private cursors](research/lantern-latch-pulse-gap-window-overlap.ko.md) · [Replay two returns](docs/lantern-latch-pulse-gap-window-priority.ko.html#trail)

[How recent is the discount?](research/lantern-latch-pulse-gap-window-witness.ko.md) · [Start with two saved price sheets](docs/lantern-latch-pulse-gap-window-priority.ko.html#snapshots)

[Pilot selection and duplicate attempts](research/lantern-latch-pulse-gap-window-priority.ko.md) · [Merchant replay](docs/lantern-latch-pulse-gap-window-priority.ko.html)

**Can a store help a personal agent deliver one requested alert while protecting the shopper's right to silence?**

**[Start with one Google merchant file](docs/launch.ko.html)** · [Offline agent and shop guide](pilot/launch.ko.md) · [Evidence](research/launch.ko.md). Check timing in a browser, compare with a saved WooCommerce catalog and rehearse a one-time alert locally. The Korean practice page includes a stand-alone Python ZIP.

**[What did a personal agent miss while offline?](docs/lantern-latch.ko.html)** [Check a seller log or replay agent decisions](pilot/lantern-latch.ko.md) · [Check timely displays after reconnecting](research/lantern-latch-recovery.ko.md) · [Batch price changes](research/lantern-latch-batch.ko.md) · [Assess correlated loss](research/lantern-latch-link.ko.md) · [Measure stale pixels](research/lantern-latch.ko.md) · [Compare matched HTML and JSON](research/lantern-latch-replay.ko.md) · [Replay 210 million public offer rows](research/lantern-latch-panel.ko.md)

**[How many carts does a regional price check need?](docs/lantern-sprint.ko.html)** [Audit a local seller log](pilot/lantern-sprint.ko.md) · [Compare first display times and 12-zone quotes](research/lantern-sprint.ko.md) · [Study 90,185 historical price decreases](research/lantern-sprint-panel.ko.md)

**[Can a watch catch the next deal after a lost update?](docs/lantern-flash.ko.html)** [Try two offline commands](pilot/lantern-flash.ko.md) · [Time an isolated OpenClaw tool and verify desktop pixels](research/lantern-flash.ko.md) · [Replay price changes across 78,634 store and item pairs](research/lantern-flash-panel.ko.md)

**[Who qualifies when the shipping area changes?](docs/lantern-route.ko.html)** [Try Tag 0.5.0 with a local agent](pilot/lantern-route.ko.md) · [Compare 250 budget crossings with fresh carts](research/lantern-route.ko.md) · [Time four HTML and JSON variants](research/lantern-route-feed.ko.md) · [Check shipping costs across 86,835 orders](research/lantern-route-panel.ko.md)

**[How many fresh guest carts do 100 watches need?](docs/lantern-guest.ko.html)** [Connect a local shop and agent](pilot/lantern-guest.ko.md) · [Time 100 concurrent checks and compare HTML with JSON](research/lantern-guest.ko.md) · [Estimate when grouping helps](research/lantern-guest-panel.ko.md)

**[Follow a WooCommerce edit to a personal agent](docs/lantern-tap.ko.html)** [Run Tag 0.4.0 locally](pilot/lantern-tap.ko.md) · [See verified alerts and restart behavior](research/lantern-tap.ko.md) · [Compare store-wide distribution costs](research/lantern-tap-panel.ko.md) · [Test delayed delivery](research/lantern-tap-delay.ko.md) · [Filter signals by supported discounts](research/lantern-tap-filter.ko.md)

**[Which discounts returned while the agent was offline?](docs/lantern-peak.ko.html)** [Try Tag 0.3.1 and an offline agent](pilot/lantern-peak.ko.md) · [Compare five alert policies](research/lantern-peak.ko.md) · [Replay 10,319 historical watches](research/lantern-peak-panel.ko.md) · [Check publication through WordPress shutdown](research/lantern-peak-publish.ko.md) · [Review event timing](research/lantern-peak-drop.ko.md) · [Measure signal loss](research/lantern-peak-wake.ko.md)

**[When the same discount returns](docs/lantern-bell.ko.html)** [Try a local watch and opt-in WooCommerce listing](pilot/lantern-bell.ko.md) · [Compare 19 opportunities with native cart checks](research/lantern-bell.ko.md) · [Model request counts on historical offers](research/lantern-bell-panel.ko.md) · [Test missed changes](research/lantern-bell-witness.ko.md)

**[When shipping becomes free](docs/lantern-tag.ko.html)** [Try the local WooCommerce plugin and card reader](pilot/lantern-tag.ko.md) · [Compare 462 PriceBuddy reads and timed displays](research/lantern-tag.ko.md) · [Examine historical delivery changes](research/lantern-tag-panel.ko.md) · [Check the scraper cache](research/lantern-tag-cache.ko.md) · [Test a feed reader](research/lantern-tag-reader.ko.md)

**[When a free delivery threshold looks like a fee](docs/lantern-terms.ko.html)** [Create a PriceBuddy configuration](pilot/lantern-terms.ko.md) · [Compare six delivery checks](research/lantern-terms.ko.md) · [Revisit 1,044 apparent changes](research/lantern-terms-panel.ko.md) · [Retain item exceptions](research/lantern-terms-groups.ko.md) · [Check shipping by destination](research/lantern-terms-adoption.ko.md)

**[What happened while the agent was offline?](docs/lantern-catchup.ko.html)** [Try a merchant export and resume a local watch](pilot/lantern-catchup.ko.md) · [Compare two timed runs](research/lantern-catchup.ko.md) · [Replay publication gaps](research/lantern-catchup-history.ko.md) · [Check offer terms](research/lantern-catchup-panel.ko.md) · [Test proxy caching](research/lantern-catchup-cache.ko.md)

**[What happened to sale number 101?](docs/lantern-folio.ko.html)** [Try the seller and agent tools](pilot/lantern-folio.ko.md) · [Compare six alert strategies](research/lantern-folio.ko.md) · [Replay moving page boundaries](research/lantern-folio-history.ko.md) · [Inspect 643,556 additional records](research/lantern-folio-scale.ko.md)

**[Which store should the agent check now?](docs/lantern-rollcall.ko.html)** [Try the WooCommerce sale list or a local seller CSV](pilot/lantern-rollcall.ko.md) · [Compare 312 watches](research/lantern-rollcall.ko.md) · [Explore publication gaps](research/lantern-rollcall-panel.ko.md) · [Include list costs](research/lantern-rollcall-history.ko.md) · [Test the limits of a tenfold improvement](research/lantern-rollcall-sweep.ko.md)

**[Publish a corrected price check time](docs/lantern-chime.ko.html)** [Start with one merchant CSV](pilot/lantern-chime.ko.md) · [Review 162 watch outcomes](research/lantern-chime.ko.md) · [Check gaps in public notices](research/lantern-chime-history.ko.md) · [Compare two calendar readers](research/lantern-chime-reader.ko.md) · [Estimate subscription delays](research/lantern-chime-adoption.ko.md)

**[What if the sale moves forward?](docs/lantern-knock.ko.html)** [Try a persistent local watch and audit lost alerts](pilot/lantern-knock.ko.md) · [Inspect 28 scheduled trials](research/lantern-knock.ko.md) · [Replay public promotion histories](research/lantern-knock-history.ko.md) · [Check bursts and polling cost](research/lantern-knock-scale.ko.md) · [Evaluate integration paths](research/lantern-knock-adoption.ko.md)

**[Keep tomorrow’s discount out of today’s price](docs/lantern-forecast.ko.html)** [Try the seller and agent tools](pilot/lantern-forecast.ko.md) · [Follow a WooCommerce sale through PriceBuddy to a desktop display](research/lantern-forecast.ko.md) · [Check premature notifications](research/lantern-forecast-alarm.ko.md) · [Compare publishing channels](research/lantern-forecast-adoption.ko.md)

**[When the same discount returns](docs/lantern-bridge.ko.html)** [Run the local PriceBuddy exercise](pilot/lantern-bridge.ko.md) · [Render seller options](pilot/lantern-bridge-seller.ko.md) · [Inspect a saved response](pilot/lantern-bridge-import.ko.md) · [Compare 12 sale windows](research/lantern-bridge.ko.md) · [Check variant matching](research/lantern-bridge-variant.ko.md)

**[Which watches should trigger a private check?](docs/lantern-circle.ko.html)** [Run the local adapter](pilot/lantern-circle.ko.md) · [Check for lost alerts](pilot/lantern-circle-audit.ko.md) · [Replay paired WooCommerce trials](research/lantern-circle.ko.md) · [Measure bursts](research/lantern-circle-history.ko.md) · [Compare 100,000 watches](research/lantern-circle-scale.ko.md)

**[Who saves traffic when a store shares its changes?](docs/lantern-sparse.ko.html)** [Check two merchant exports](pilot/lantern-sparse.ko.md) · [Compare WooCommerce alerts](research/lantern-sparse.ko.md) · [Measure device and origin traffic](research/lantern-sparse-wire.ko.md) · [Replay lost updates](research/lantern-sparse-history.ko.md)

**[Which discounts survive an agent restart?](docs/lantern-persist.ko.html)** [Run a local receiver and seller](pilot/lantern-persist.ko.md) · [Compare 120 WooCommerce outcomes](research/lantern-persist.ko.md) · [Test delayed updates on one subscription](research/lantern-persist-burst.ko.md) · [Replay price drops during outages](research/lantern-persist-history.ko.md)

**[Would a scheduled recheck help your store?](docs/lantern-rescue.ko.html)** Compare earlier and later campaigns offline. [Check merchant approvals](pilot/lantern-rescue-merchant.ko.md) · [Replay agent decisions](pilot/lantern-rescue.ko.md) · [See the timed WooCommerce study](research/lantern-rescue.ko.md) · [Compare retry costs](research/lantern-rescue-ack.ko.md)

**[Can an agent catch a five-second offer?](docs/lantern-flare.ko.html)** [Run a wake policy](pilot/lantern-flare.ko.md) · [Compare scheduled checks and coupon events](research/lantern-flare.ko.md) · [Replay 21.6 million shopping events](research/lantern-flare-history.ko.md) · [Measure batching effects](research/lantern-flare-scale.ko.md) · [Plan a merchant trial](research/lantern-flare-adoption.ko.md)

**[Will the offer travel with my cart?](docs/lantern-porch.ko.html)** [Run the agent check](pilot/lantern-porch.ko.md) · [Replay checkout observations](research/lantern-porch.ko.md) · [Measure response sizes](research/lantern-porch-cost.ko.md) · [Compare prices before purchase](research/lantern-porch-history.ko.md) · [Plan a merchant trial](research/lantern-porch-adoption.ko.md)

**[Can I still get all three items at this price?](docs/lantern-desk.ko.html)** [Try the guest cart](pilot/lantern-desk.ko.md) · [Compare checkout estimates](research/lantern-desk.ko.md) · [Test one set across 100 carts](research/lantern-desk-crowd.ko.md) · [Model simultaneous demand](research/lantern-desk-history.ko.md) · [Review store requirements](research/lantern-desk-adoption.ko.md) · [Check 10× thresholds](research/lantern-desk-scale.ko.md)

**[Will the discount still apply when the alert opens?](docs/lantern-pledge.ko.html)** [Try a private cart](pilot/lantern-pledge.ko.md) · [Compare HTML and JSON](research/lantern-pledge.ko.md) · [Study return visits](research/lantern-pledge-history.ko.md) · [Model seller budgets](research/lantern-pledge-budget.ko.md) · [Evaluate adoption](research/lantern-pledge-adoption.ko.md)

**[How many store requests can agents share?](docs/lantern-wave.ko.html)** [Run a local example](pilot/lantern-wave.ko.md) · [Check 100 grants and subsecond changes](research/lantern-wave.ko.md) · [Model deadline-aware waits](research/lantern-wave-wait.ko.md) · [Test cancellations before dispatch](research/lantern-wave-slot.ko.md) · [Plan a merchant pilot](research/lantern-wave-adoption.ko.md)

**[Check a coupon notice after saving it](docs/lantern-limit.ko.html)** [Run a local seller and agent example](pilot/lantern-limit.ko.md). Compare [six readers and publishers](research/lantern-limit.ko.md), [wording order](research/lantern-limit-pairs.ko.md) and [merchant workflows](research/lantern-limit-adoption.ko.md).

**[Which two flavors would you choose for the same total?](docs/lantern-blend.ko.html)** [Rank 20 products and replay your choice](pilot/lantern-blend.ko.md). Compare [deadline results](research/lantern-blend.ko.md), [store requests](research/lantern-blend-scale.ko.md), [search costs](research/lantern-blend-search.ko.md), [past promotions](research/lantern-blend-history.ko.md) and [merchant use cases](research/lantern-blend-adoption.ko.md).

**[What if the coupon stays the same but the basket now qualifies?](docs/lantern-turn.ko.html)** Try [a new budget match or a preferred combination](pilot/lantern-turn.ko.md). Compare [timely displays](research/lantern-turn.ko.md), [historical rule changes](research/lantern-turn-history.ko.md), [cart costs](research/lantern-turn-scale.ko.md), [change notifications](research/lantern-turn-signal.ko.md) and [merchant workflows](research/lantern-turn-adoption.ko.md).

**[Can shoppers mix two products?](docs/lantern-duet.ko.html)** Try [exact basket preferences](pilot/lantern-duet.ko.md), compare [timely alerts](research/lantern-duet.ko.md), [changing promotion memberships](research/lantern-duet-history.ko.md) and [merchant requirements](research/lantern-duet-adoption.ko.md).

**[When does a coupon cost more?](docs/lantern-tide.ko.html)** Compare [two totals in the same cart](pilot/lantern-tide.ko.md), [pre-expiry alerts under different shipping rules](research/lantern-tide.ko.md), [quantity limits in 581 promotion groups](research/lantern-tide-history.ko.md) and [merchant adoption](research/lantern-tide-adoption.ko.md).

**[One cart check for 100 alternatives](docs/lantern-flock.ko.html)** Try [one ranked request](pilot/lantern-flock.ko.md). Compare [verified totals and timely alerts](research/lantern-flock.ko.md), [simultaneous promotions](research/lantern-flock-history.ko.md) and [merchant adoption conditions](research/lantern-flock-adoption.ko.md).

**[What if one coupon becomes restricted?](docs/lantern-islands.ko.html)** Try the [local store and agent kit](pilot/lantern-islands.ko.md). Compare [timely displays and checks for 100 watches](research/lantern-islands.ko.md), [promotion history](research/lantern-islands-history.ko.md) and [adoption requirements](research/lantern-islands-adoption.ko.md).

**[What can an agent recover after a week away?](docs/lantern-return.ko.html)** Try the [single-owner watch example and local WooCommerce plugin](pilot/lantern-return.ko.md). Compare [measured guest checks](research/lantern-return.ko.md), [missed promotion changes](research/lantern-return-history.ko.md) and [compressed index responses](research/lantern-return-wire.ko.md).

**[Catch a newly eligible item under an existing code](docs/lantern-board-digest.ko.html)** Try the [merchant page builder](docs/lantern-board.ko.html) and [offline agent](pilot/lantern-board.ko.md). Compare [publication costs and pre-expiry displays](research/lantern-board.ko.md) with [observed promotion changes](research/lantern-board-history.ko.md).

**[Find one coupon among 442 product edits](docs/lantern-window.ko.html)** Compare merchant tags and private interest lists. Explore [the agent example](pilot/lantern-window.ko.md), [timely screen outcomes](research/lantern-window.ko.md) and [lossless updates for large promotions](research/lantern-window-edges.ko.md).

**[Will a new coupon reach the agent in time?](docs/coupon.ko.html#channel)** Adjust the publication time and the next product query. Follow the [offline SQLite example](pilot/lantern-channel.ko.md) and [results from product save to desktop display](research/lantern-channel.ko.md).

**[Help a returning agent find a new coupon](docs/coupon.ko.html)** Compare ordinary HTML, a single attribute and embedded JSON. Try the [offline merchant and agent example](pilot/lantern-bulletin.ko.md) and inspect [the screen trials and WordPress round trip](research/lantern-bulletin.ko.md).

**[Can an agent reuse a cart for the next sale?](docs/cart.ko.html)** Try the [local Python example](pilot/lantern-cart.ko.md). Compare [WooCommerce UCP carts and destination-specific Store API results](research/lantern-cart.ko.md) with the [underlying measurements](research/lantern-cart-data.ko.md).

**[Is a quiet coupon channel enough?](docs/refresh.ko.html#check)** Replay six policies on two stores and see [how an unrelated edit can cost an alert](docs/refresh.ko.html#focus). Try a [bounded final read](pilot/lantern-check.ko.md) and inspect the [tradeoffs of caching and suppressing changes](research/lantern-check.ko.md).

**[The price is right. Is it too early to alert?](docs/refresh.ko.html)** Compare ordinary Korean merchant notices and structured signals in [52 local scenarios](research/lantern-refresh.ko.md). Try the [offline agent example](pilot/lantern-refresh.ko.md) or inspect the [delivery queue](docs/refresh.ko.html#queue).

**[Whose last coupon use?](docs/lantern.ko.html#scope)** Compare [tool descriptions](docs/lantern.ko.html#discovery), [resume an approved watch](pilot/lantern-discovery.ko.md) and see [when one public read served 100 watches and when it went out of date](research/lantern-discovery.ko.md).

**[Should an agent check now or wait?](docs/lantern.ko.html)** Replay 16 store scenarios. Try the [offline restart exercise](pilot/lantern-clock.ko.md) and [opt-in seller plugin](pilot/lantern-timing.ko.md). Compare [MCP discovery](research/lantern-mcp.ko.md), [cart results](research/lantern-timing.ko.md) and [historical price changes](research/lantern-wait.ko.md).

**[Can this shopper still use the coupon?](docs/roster.ko.html#lantern)** Try 23 local store cases and eight follow-ups. [Estimate shared reads](docs/roster.ko.html#lantern-cost), [install the test plugin](pilot/lantern.ko.md) or inspect the [customer checks, missed alerts and request costs](research/lantern.ko.md).

**[Which matters more, the format or the eligible products?](docs/roster.ko.html)** Compare HTML and JSON in twelve matched promotions, change the cart limit and try the [Node and Python kit](pilot/roster.ko.md). See [display measurements](research/roster.ko.md), [mapper limits](research/roster-native.ko.md) and [historical changes](research/roster-history.ko.md).

**[Is the first choice still the cheapest?](docs/bookmark.ko.html#recheck)** Compare six ways to check for changes in price, shipping or coupon eligibility before showing an alert. [Display trial](research/recheck-rank.ko.md) · [100 products](research/recheck-hundred.ko.md) · [Price history](research/recheck-history.ko.md) · [Local kit](pilot/bookmark-start.ko.md)

**[Which item is cheapest after the coupon?](docs/bookmark.ko.html#allowance)** Compare one-cart decisions across 17 shipping settings and test two optional local plugins. [Measured results](research/allowance.ko.md) · [Boundary cases](research/allowance-edge.ko.md) · [Historical replay](research/allowance-history.ko.md) · [Kit guide](pilot/bookmark-start.ko.md)

**[Save a WooCommerce item from the active tab](docs/bookmark.ko.html)** Replay a size change, import a saved item and inspect the native Store API request locally. [Chromium and Node starter](pilot/bookmark-start.ko.md) · [Timed follow-up](research/bookmark-follow.ko.md) · [Measurements](research/bookmark.ko.md) · [Archived offers](research/bookmark-history.ko.md)

**[After the shopper leaves, which alerts reach the screen in time?](docs/doorway.ko.html)** Inspect two timed WooCommerce trials. Compare ordinary HTML, JSON-LD, an optional seller link and the built-in Store API. Replay quote limits across two archives. [Offline kit guide](pilot/doorway-start.ko.md) · [Measurements](research/doorway.ko.md) · [Adoption plan](research/doorway-adoption.ko.md)

**[How does a personal agent find a price watch?](docs/signpost.ko.html)** Change when a store announces support, try stale prices and compare existing WooCommerce pages with an optional link. [Start offline](pilot/signpost-start.ko.md) · [Paired trials](research/signpost.ko.md) · [Adoption options](research/signpost-adoption.ko.md)

**[Can the agent confirm an alert before the connection closes?](docs/booth.ko.html)** Compare campaign costs across five periods and check pairs of single-item carts. [Offline kit guide](pilot/booth-start.ko.md) · [Measured receipts](research/booth.ko.md) · [Timeout replay](research/booth-timeout.ko.md)

**[Which carts actually need a new quote?](docs/sieve.ko.html)** Replay two test stores, see when a fee change creates an opportunity and check what happens if a rate stays mislabeled. [Three-minute exercise](pilot/sieve-start.ko.md) · [Timed results and costs](research/sieve.ko.md) · [Failure cases](research/sieve-fault.ko.md)

**[Can you group alerts but keep single-item prices?](docs/stow.ko.html)** Compare the store's preparation and the agent's checks, test a local watch list and draft [UCP lookup requests](pilot/stow-lookup.ko.md). [Quick start](pilot/stow-start.ko.md) · [Timed trials and limits](research/stow.ko.md)

**[What if the agent wakes up after a sale?](docs/rebound.ko.html)** Try a store's delivered prices and export a notice schedule. [Three-minute exercise](pilot/rebound-start.ko.md) · [Restart tests, missed alerts and request costs](research/rebound.ko.md) · [Discount-only subscription costs](docs/rebound.ko.html#cost)

**[What does the first valid alert cost?](docs/gauge.ko.html#basis)** Count the store's and agent's carts together. [Adjust message loss and retry costs](docs/gauge.ko.html#delivery) · [Offline audit](pilot/basis-audit.ko.md) · [Measured trials and limits](research/basis.ko.md)

**[When only shipping got cheaper](docs/gauge.ko.html)** Compare first eligible alerts, change a private budget by one won, or check your own guest cart CSV offline. [Starter kit](pilot/gauge-start.ko.md) · [Evidence and costs](research/gauge.ko.md)

**[Which prices can an agent show after a disconnect?](docs/still.ko.html)** Replay local shipping and stock edits with your own budget and expiry. [Starter kit](pilot/still-start.ko.md) · [168 browser trials](research/still.ko.md) · [Batch verification](research/still-scale.ko.md)

**[From a price edit to a visible alert](docs/standby.ko.html)** Compare 116 local runs across offer formats, checkout paths and delivery delays. [Offline store report](pilot/standby-start.ko.md) · [Evidence and limits](research/standby.ko.md) · [Adoption criteria](research/standby-adoption.ko.md)

**[How large should a shared offer file be?](docs/dispatch.ko.html)** Compare six layouts, then run `node tools/dispatch_demo.cjs` to exercise independent limits and withdrawals. [Agent and seller instructions](pilot/dispatch.ko.md) · [Evidence and trade-offs](research/dispatch.ko.md) · [Node-RED recovery](pilot/dispatch-host.ko.md)

**[Which offer deserves a single cart check?](docs/patrol.ko.html#rung)** Compare rounded totals and shipping ceilings on a private archive. See when a public number reveals the exact fee. [Pilot](pilot/rung.ko.md) · [Experiments](research/rung.ko.md) · [Marketplace replay](research/rung-history.ko.md)

**[What if shipping became free while the agent was offline?](docs/patrol.ko.html#return)** Compare two local shop trials and replay a gap in your own archive. [Restart demo](pilot/stamp.ko.md) · [Store and screen evidence](research/stamp.ko.md) · [88 connection schedules](research/stamp-history.ko.md)

**[Find first qualifying offers in your own files](docs/patrol.ko.html)** Compare archived US OpenAI product feeds or Korean WooCommerce observations offline. [Pilot](pilot/patrol.ko.md) · [Store experiment](research/patrol.ko.md) · [Historical hourly evidence](research/patrol-hour.ko.md)

**[Can a shipping correction arrive before a sale ends?](docs/switch.ko.html)** Replay 40 timed sales or compare two files from a staging store. [Agent and shop guide](pilot/switch.ko.md) · [Experiments](research/switch.ko.md)

**[Which offer fits my address?](docs/zone.ko.html)** Compare one or two private cart checks and preview your own shipping rules offline. [Integration](pilot/zone.ko.md) · [Three experiments](research/zone.ko.md) · [100-product replay](research/zone-sparse.ko.md)

**[Can a shipping change hide a sale?](docs/fare.ko.html)** Compare seller updates, user-approved corrections and the time needed for a fresh check. [Merchant and agent guide](pilot/fare.ko.md) · [Two experiments](research/fare.ko.md) · [Transaction data limitations](research/fare-history.ko.md)

**[Which prices stayed visible before expiry?](docs/fold.ko.html)** Compare short and long HTML and JSON messages, change the minimum time on screen, and see what happens if the first handoff is lost. [Local setup](pilot/fold.ko.md) · [Paired evidence and limitations](research/fold.ko.md)

**[Watch the first second of a 25-product sale](docs/tray-display.ko.html)** · [Compare costs and reply loss](docs/tray.ko.html) · [Developer guide](pilot/tray.ko.md) · [Two local stores and eight months of prices](research/tray.ko.md). Try `node tools/tray_demo.cjs --allow-local` with Node.js 24.

**[Recover a failed cart check](docs/refill.ko.html)** · Try five watches on one connection with `node tools/refill_demo.cjs --allow-local` (Node.js 24). Compare [merchant and agent setup](pilot/refill.ko.md), [local HTTP measurements](research/refill.ko.md) and [eight months of historical prices](research/refill-history.ko.md).

**[Reconnect a watch after missing two offers](pilot/rejoin.ko.md)** with `node tools/rejoin_serve.cjs demo 4782 --allow-local`. Open the loopback URL on the same machine to compare current delivery costs. [Node agent](pilot/rejoin-agent.ko.md) · [Chromium and WooCommerce experiment](research/rejoin.ko.md) · [Historical replay](research/rejoin-history.ko.md)

**Replay a missed alert offline** with `node tools/meter_demo.cjs` on Node.js 24. Change the SKU, price limits and lost observation with `node tools/meter_demo.cjs B0 97000 100000 6` for JSON output.

**[Watch changing shipping terms](docs/aisle.ko.html#bounds)** Run a [local WooCommerce reader](pilot/meter.ko.md) for up to 100 approved products. [Two checkout trials](research/meter.ko.md) and [eight months of price replays](research/meter-history.ko.md) separate freshness, format and missed signals.

**[Connect a WooCommerce catalog](docs/aisle.ko.html#bounds)** Review public products and shipping ranges locally. [Merchant and agent setup](pilot/bounds.ko.md) · [Cart checks and limitations](research/bounds.ko.md)

**[Find the first discount within two private limits](docs/aisle.ko.html#frontier)** Try a missed sale, a shipping change or a late subscription. [Offline kit guide](pilot/aisle.ko.md) · [Seller and agent example](pilot/frontier-groups.ko.md) · [Cart controls and historical replay](research/frontier.ko.md)

**[Start from a mixed product feed](docs/aisle.ko.html#mixed)** Review upcoming sales alongside ordinary stock in CSV, TSV, RSS XML or Merchant JSON. [Reuse one schedule in Node and Python](pilot/mixed-python.ko.md) · [Matched HTML and cart checks](research/mixed.ko.md) · [WooCommerce conversion](research/mixed-feed.ko.md) · [Timing sensitivity](research/mixed-calendar.ko.md)

**[If a message arrives a day late](docs/aisle.ko.html#meet)** Book two checks using overlapping sale and shipping dates. [Host guide](pilot/aisle.ko.md) · [Two cart panels](research/meet.ko.md) · [Eight months of prices](research/wake-history.ko.md) · [Packet sizes](research/wake-cost.ko.md) · [Calendar evidence](research/wake-early.ko.md)

**[Recover a missed discount](docs/aisle.ko.html#carry)** Include current prices when another item drops or the store changes delivery fees. [Try the seller and agent](pilot/aisle.ko.md) · [Six local store runs and historical tests](research/carry.ko.md)

**[When should an agent check five watched items?](docs/aisle.ko.html#when)** Change the delivery time or withdraw the forecast. [Export and resume](pilot/aisle.ko.md) · [Original schedule](research/when.ko.md) · [Corrections, costs and delays](research/mend.ko.md)

**[Have one Shopify CSV?](docs/aisle.ko.html)** Preview the public prices offline, export a ZIP and read one requested item from a separate agent. [Walkthrough](pilot/aisle.ko.md) · [Paired cart tests and transfer costs](research/aisle.ko.md)

**[What if only the delivery fee fell?](docs/twin.ko.html#since)** Keep unresolved requests open across a restart. [Try one shared price file](pilot/twin.ko.md) · [Cart and display results](research/since.ko.md) · [HTTP measurements](research/since-range.ko.md)

**[What if the agent missed yesterday’s drop?](docs/twin.ko.html#pricewindow)** Try a later check or compare three Shopify files locally. [Agent integration](pilot/twin.ko.md) · [Cart and display study](research/pricewindow.ko.md) · [Retail prices](research/pricewindow-panel.ko.md) · [Intermittent checks](research/pricewindow-history.ko.md)

**[Can an agent act before the full file arrives?](docs/twin.ko.html#clearwin)** Change the wake time and see when a hidden coupon could beat the visible winner. [Store file audit and restart example](pilot/twin.ko.md) · [Timed display results](research/clearwin.ko.md) · [Grocery eligibility](research/clearwin-source.ko.md) · [Delayed recovery](research/clearwin-history.ko.md)

**[Which coupon wins at a different delivery fee?](docs/twin.ko.html#splitfare)** Try a public offer list with private shipping and eligibility rules. [Agent example](pilot/twin.ko.md) · [Cart and screen results](research/splitfare.ko.md) · [Where this rule fails](research/splitfare-source.ko.md) · [Cost of recovering missing offers](research/splitfare-history.ko.md)

**[Which coupon will still work when the shopper is ready?](docs/twin.ko.html#relaytime)** Compare overlapping offers on one shared calendar. Each local agent can exclude one coupon and apply its own spending cap. [Offline example](pilot/twin.ko.md) · [Live expiry tests](research/relaytime.ko.md) · [Coupon overlap](research/relaytime-source.ko.md) · [Historical demand](research/relaytime-history.ko.md)

**[Can a smaller coupon save the buyer more?](docs/twin.ko.html#voucher)** Test a fixed coupon across one item or a local Shopify export. Compare the lowest qualifying discount with the cost of losing free shipping. [Agent example and withdrawal](pilot/twin.ko.md) · [Guest carts and matched displays](research/voucher.ko.md) · [When to check again](research/voucher-events.ko.md)

**[When shipping becomes free](docs/twin.ko.html#personal)** Try a price that stays constant while the cost of delivery changes. [Build a local rate table from a current export](docs/twin.ko.html#seller) · [Local shop replay and cost limits](research/postage.ko.md). [Agent example](pilot/twin.ko.md) · [What changed on screen](research/patience-display.ko.md) · [Cost and replication limits](research/patience.ko.md).

[Compare two Shopify exports offline](docs/twin.ko.html) · [Local agent and shop guide](pilot/twin.ko.md) · [Recheck budgets](docs/twin.ko.html#budget) · [Price replay](research/twin.ko.md). Distinguish a newly lower price from a new compare-at label or a smaller pack. Add a [Google sale schedule](docs/twin.ko.html#deadlines) and test how [inaccurate deadlines](research/windowcap-display.ko.md) or [first-time price drops](research/windowcap.ko.md) change which options get a checkout check.

**[What if the price changes after the cart replies?](docs/swift.ko.html#beacon)** · [200 desktop traces](research/beacon.ko.md) · [Two price histories](research/beacon-history.ko.md). Compare missed changes, false cancellations and the cost of checking again. A working counter endpoint can still return yesterday’s value.

**[Follow a sale from WooCommerce to a desktop](docs/wire.ko.html)** · [Staging diagnostic](pilot/wire.ko.md) · [OpenClaw trial](research/wire.ko.md) · [Signal loss replay](research/wirehistory.ko.md). Compare six paths on the same store and test whether a scheduled change is visible inside the product update hook. [Compare sequential and batched cart requests](docs/swift.ko.html) in the [Swift exercise](pilot/swift.ko.md). Across eight [local deadline tests](research/swift.ko.md), sequential requests produced one timely display and batched requests produced four. HTML and API reads tied for each method.

**[When a discount appears later](docs/shift.ko.html)** · [Local setup](pilot/shift.ko.md) · [Paired results](research/shift.ko.md). Replay seven methods on the same WooCommerce sale. See why a reliable start signal can match an agent that follows every edit.

**[Which product updates warrant a recheck?](docs/nativewatch.ko.html)** · [WooCommerce setup](pilot/nativewatch.ko.md) · [Evidence](research/nativewatch.ko.md). Replay native webhook delivery, delayed jobs and a single authorized retry. A separate [OpenClaw exercise](research/nativehost.ko.md) covers restart and withdrawal.

[한국어 전략과 실행 순서](README.ko.md) · [Offer Watch profile](PROFILE.md) · [Experiment results](research/experiments.md) · [Pilot](pilot/plan.md) · [Roadmap](ROADMAP.md)

> Let me know once if the queen mattress drops to ₩700,000 delivered this week. Don’t buy it.

The store changes its catalog and sends a signed reference to the new revision. The agent wakes, reads the current offer from its configured source and checks the exact variant, delivered total, currency, stock, permission and expiry. The store never needs the shopper's price ceiling. A repeat delivery cannot create a second inbox entry for the same watch.

[Compare 147 display paths during packing edits](docs/settle.ko.html) · [Shop and device exercise](pilot/settle.ko.md) · [Evidence and limits](research/settle.ko.md)

In the released local test, a fixed Korean sentence in the price HTML and a numeric field each captured seven of eleven eligible alerts. Checking for pending edits on the final quote cut incorrect displays from three to one across twelve cases. In nine follow-up scenarios, a device that waited according to its deadline captured six alerts with or without merchant assistance. The [additional checks](pilot/settle-device.ko.md) address stale reads during startup and sending a test address too late.

[Try 100 local notification paths and estimate the cost of corrections](docs/notice.ko.html) · [Seller and agent example](pilot/notice.ko.md) · [Study design and results](research/notice.ko.md)

Can a merchant help an agent choose another item before a fee change invalidates its one guest cart? In the final local comparison, waiting according to screen availability and listening for completed edits captured 13 of 17 first choices. Adding advance warnings captured 12, reducing confirmed incorrect displays from two to one. Both methods failed when a slow save coincided with the loss of both messages. A separate [daily price replay](research/notice-history.ko.md) tests which product changes matter.

[Compare 42 local display trials and download the offline kit](docs/handoff.ko.html) · [Handoff protocol](pilot/handoff.ko.md) · [Evidence and failure cases](research/handoff.ko.md)

A personal agent can wait for a free notification slot before sending a delivery address. In five designed shop scenarios, both waiting until then and waiting before the first request captured all four eligible first choices. Finishing early captured one. Each method used 23 requests. Every method showed an over-budget offer in a separate test where the packing fee changed after the final check. The offline page separates the two measured builds from a paired model of HTML, JSON and private fees.

[Try a five-second deadline](docs/scarcity.ko.html) · [Observed guest carts](research/scarcity-woo.ko.md) · [Invitation study](research/scarcity.ko.md) · [Local practice](pilot/scarcity.ko.md)

In an isolated WooCommerce shop with one unit, 100 independent guest carts confirmed the same delivered price and reserved zero units. A local exercise shares a cumulative alert limit among cooperating services for shoppers who explicitly accept a queue. It tests permissions to issue alerts. Delivery and purchases remain unmeasured.

[Request fees only when needed](docs/next.ko.html#packing-cost) · [Wire study and version limits](research/select.ko.md) · [Sharing limits across 86,611 orders](research/select-scale.ko.md)

In four local scenarios, an existing client exchanged 50,640 HTTP bytes with the selective plugin, exactly the same as with disclosure disabled. The participating client displayed all three eligible first choices with either publication method. Counting request and response headers reduced its estimated savings to 4.95%. The selective HTTP study preceded the unknown-fee fix. The revised selective plugin was paired with the reader offline on 27 fee combinations and one newly discounted item with an unknown fee.

[Recheck a packing fee before choosing](docs/next.ko.html#packing) · [Packing setup](pilot/packing.ko.md) · [Display and transfer cost](research/packing.ko.md)

When A becomes affordable while B is in a cart, the price of B can still be correct. In a local trial with ten alert opportunities, checking the full ranking in the empty and final cart led to nine first choices with no lower-ranked alerts. An additional cart, separately approved for a change in rank, recovered the tenth. This last comparison was added after a preliminary run.

[Choose one of several substitutes](docs/next.ko.html#bouquet) · [Run Bouquet locally](pilot/bouquet.ko.md) · [Read the comparisons](research/bouquet.ko.md)

A shopper supplies a ranked list, a delivered ceiling per item and permission for one guest cart. Without a start notification, the agent checked a single WooCommerce product list. Price HTML led to the first eligible choice on 3 of 8 local opportunities. Reading both the switch from regular price and the deadline raised that to 7 of 8 in either markup or API fields. A packing fee only visible in a cart blocked the last choice. This small designed comparison measures desktop displays. No customer outcomes have been measured.

[Try a preferred check time](docs/next.ko.html#evening) · [Evening experiment](research/evening.ko.md) · [Local setup](pilot/evening.ko.md) · [One optional public read](pilot/evening-refresh.ko.md)

A shopper can request one evening check and explicitly allow an earlier one for a short sale. When corrections were withheld in an isolated WooCommerce trial, each reader used one product request and at most one cart. A reader using only the current price from the response met the timing and display criteria in two of five eligible cases. Reading the deadline from either the price markup or the API extension succeeded in four. All three missed a change made after the public read.

[Try twelve schedule changes](docs/next.ko.html#retime) · [Retime setup](pilot/retime.ko.md) · [Screen results](research/retime.ko.md) · [WooCommerce saves](research/retime-woo.ko.md) · [Published changes](research/retime-history.ko.md) · [Recheck policy](research/retime-policy.ko.md)

A WooCommerce Action webhook can move an authorized check forward after a manager edits an upcoming sale. A four-second check caught all six eligible windows when every edit came at two seconds. It missed all four follow-up windows with later edits. Moving even the final check caught those four but lost a sale that returned to its original time. Retime reserves the last check by default. These are isolated, staged trials.

[Try eight scheduled sales](docs/next.ko.html#agenda) · [Agenda setup](pilot/agenda.ko.md) · [Results and adoption](research/agenda.ko.md) · [Checkout boundaries](research/agenda-woo.ko.md) · [Real price histories](research/agenda-history.ko.md) · [Browser timers](research/agenda-timer.ko.md)

The store can share one suggested check time from an existing WooCommerce schedule. A local agent can move a remaining read forward after a confirmed start and still check the current delivered price before showing one alert. The trial includes cancellations, early starts, missed jobs and a case every reader missed.

[What if the agent slept through an entire sale?](docs/next.ko.html#ledger) · [Ledger setup](pilot/ledger.ko.md) · [Findings](research/ledger.ko.md) · [Historical prices](research/ledger-history.ko.md) · [Private charges](research/ledger-woo.ko.md) · [Broker measurements](research/ledger-broker.ko.md)

In five isolated reconnect trials, a first-qualifying-sale watch needed two alerts. The current sale alone produced three extra alerts. The previous sale minimum still produced one extra. The merchant's summary of closed sales kept both useful alerts and suppressed the three later ones. The price history covers public prices. Every current total still needs a fresh cart.

[Wait for the next sale](docs/next.ko.html) · [Next kit](pilot/next.ko.md) · [Measured results](research/next.ko.md) · [Corrections](research/next-woo.ko.md) · [Repeat prices](research/next-history.ko.md) · [Registration costs](research/next-interest.ko.md)

For someone already looking at a discount, a new sale can start at exactly the same price. Across four isolated stores the native HTML reader caught one of three restarts. Adding evidence of the preceding regular price and checking it in a fresh guest cart caught all three in either HTML or JSON. This one-alert experiment supports immediate manual changes. It cannot recover an entire sale that went unobserved.

[Compare extensions and cancellations](docs/stream.ko.html#cutoff) · [Cutoff kit](pilot/cutoff.ko.md) · [Screen trials and adoption plan](research/cutoff.ko.md) · [Price history](research/cutoff-history.ko.md) · [Browser state](research/cutoff-browser.ko.md) · [Changes during a cart read](research/cutoff-woo.ko.md)

Across three local two-alert trials, a guest agent using only the delivered price showed the correct total for at least three seconds during two of six sale windows. Including the sale ID and times produced five of six in either HTML or JSON. One delayed extension consumed a second alert when the device read the end time alone. These are controlled displays. The kit defaults to one alert and needs a separate local display owner.

[Compare short guest watches](docs/stream.ko.html#sprint) · [Sprint kit](pilot/sprint.ko.md) · [Measured displays](research/sprint.ko.md) · [Store load](research/sprint-woo.ko.md) · [Delivery rate errors](research/sprint-drift.ko.md) · [Historical opportunities](research/sprint-history.ko.md)

On isolated WooCommerce stores, an approved cart with shipping recalculated per request finished 334 of 400 six-second checks in time, compared with 144 with fresh carts. Separate delivery changes exposed stale totals in 26 of 70 ordinary cart reads. Use this experiment only for short, scheduled checks in a local test store. Historical prices gave little reason to prebuild carts for long watches.

[Compare a shared public update](docs/stream.ko.html) · [Stream exercise](pilot/stream.ko.md) · [Paired HTML and JSON trials](research/stream.ko.md) · [Observed overlap](research/stream-interest.ko.md) · [Store capacity](research/stream-woo.ko.md) · [MQTT reconnects](research/stream-bridge.ko.md)

Two isolated shops sent five changes to a local host managing three authorized watches. The ordinary page produced four timely displays across eight opportunities. Adding the delivered total to HTML or passing it in JSON produced eight each. No above-limit notification appeared. Compare costs at the merchant, intermediary and cart separately.

[Compare storage with screen outcomes](docs/bell.ko.html#ack) · [Local receipt exercise](pilot/ack.ko.md) · [Two-store handoff trial](research/ack.ko.md) · [Webhook failures](research/ack-woo.ko.md) · [Message cost replay](research/ack-history.ko.md)

The experimental Ack kit records one public revision before replying. If processing stops after the receipt, the agent can reread the last unexpired revision on restart. A receipt contains only a revision tag. The seller cannot infer screen delivery from it. Test a single send on reliable channels and count return traffic when comparing retries.

[Test a one-field change](docs/bell.ko.html) · [Local event consumer](pilot/bell.ko.md) · [Screen evidence](research/bell.ko.md) · [Historical replay](research/bell-history.ko.md) · [Cost of recovery](research/bell-recover.ko.md)

With four guest checks, adding a public total to a change notice let the device skip an irrelevant fee increase and preserve its last check for a second waiver. In the first local trial, the two alerts left about six and seven seconds to act. A seven-second page reader also caught both and left about three seconds each. Compare delivery loss, a delayed notice and an opt-in second alert before choosing a schedule.

[Compare seller and agent costs](docs/lead.ko.html#counter) · [WooCommerce guest total guide](pilot/counter.ko.md) · [24 isolated desktops](research/counter.ko.md) · [Historical cost model](research/counter-history.ko.md)

A packing fee disappeared twice while the item price stayed fixed. An agent visiting every seven seconds missed both waivers on the ordinary product page and displayed both when the store refreshed its guest total after each change. With eight and nine seconds to act, every method missed both at a 30-second interval in this schedule. Publish predictable shipping rules with [a reliable expiry time](research/counter-expiry.ko.md). Test shared totals where hidden fees change and cart checks overlap.

[Replay your store’s delivered totals offline](docs/lead.ko.html#audit) · [24 display trials, costs and limits](research/mismatch.ko.md) · [Merchant change detection](research/mismatch-woo.ko.md)

Paste pairs of public and independently confirmed totals for the same product and shipping terms. See which visits would use the cart budget and which price crossings each setting could catch. In one controlled store, shortening publication lag from 30 to 7 seconds recovered a second timely alert under the original policy. Extra checks remain optional because they also lost opportunities in historical replays.

[Test a seller page with independent polling](docs/lead.ko.html#poll) · [WooCommerce test adapter](pilot/store-clock.ko.md) · [Results and limits](research/unsignalled.ko.md)

In a disposable store, agents polling every seven seconds could check four fresh guest carts. Ordinary text changes led to one timely display in two sales. Adding a visible delivered total or shipping details in JSON-LD led to both. A reader that knew the shipping template matched both results on the original page. A second trial reversed the outcome when polling and publication delay were both 30 seconds. The downloadable Linux tool is experimental and intended for authorized test stores.

[Replay a second discount](docs/lead.ko.html#revisit) · [Agent setup](pilot/revisit.ko.md) · [Live trial](research/revisit.ko.md) · [Request costs](research/revisit-scale.ko.md)

An optional local watch can remember a separately authorized second crossing after a restart. In a disposable WooCommerce shop, two one-minute discounts reached the same delivered total. After a 23-second delay, both fresh HTML and JSON led to two verified on-screen alerts. The first file alone missed both. The one-alert setting stayed quiet the second time. Full-list filtering saved individual cart checks, while direct lookup used fewer requests when one call could quote every item.

[Build a price list in your browser](docs/lead.ko.html) · [Compare isolated notification screens](docs/lead.ko.html#proof) · [Local reader](tools/lead_reader.py) · [Study and counterexamples](research/lead.ko.md)

With two OpenClaw reads capped at 1,536 characters each, full-sentence HTML produced 6 confirmed displays in 60 synthetic offers. Sorting a short table by delivered total produced 60 when all 100 products were authorized under the same limit. When only 20 products were watched and cheaper items filled the first rows, that sort missed all 40 opportunities. A separate local-first trial confirmed 40/40 displays after filtering a complete JSON file on the device. This uses additional local data. The trials measured native notification pixels on isolated desktops. Customer attention and conversion remain unmeasured.

[Compare sixteen update scenarios](docs/pin.ko.html#trail) · [Four isolated browsers](research/trail.ko.md) · [Constrained OpenClaw reads](research/trail-agent.ko.md) · [Price histories](research/trail-history.ko.md)

With a 1,536-character cap and two tool calls, moving changed products to the top of the same HTML table increased verified candidates from 20 to 60 out of 72. The local publisher can also include up to 16 changed rows in one public file. An independent replay of 100 devices and one price change per minute cut raw response bodies from 23.50 to 1.73 MB at the same refresh interval. The screen trial separates the effect of changing the data from checking the source more often.

[Compare ten change scenarios](docs/pin.ko.html#pulse) · [Try a local publisher](pilot/pin.ko.md) · [Real screen, simulated costs and misses](research/pulse.ko.md) · [Database measurements](research/pulse-sql.ko.md)

In a disposable shop a fee change alone moved one product from ₩101,000 to ₩100,000. A restarted Chromium showed one alert on an isolated display. A separate one-hour replay with 100 independent watches and two late price drops reduced dynamic shop calls from 6,102 to 217 using a shared change signal. Device requests rose by 202. A missed update hid both three-minute discounts in a failure test. Direct lookup remains the default.

[Compare shop and device costs](docs/pin.ko.html#board) · [Publish a local price list](pilot/pin.ko.md) · [Browser, history and replay](research/board.ko.md)

The experimental publisher outputs a short HTML page, a text version and a JSON file from the same store read. A one-hour model with 100 people watching one product each reduced dynamic shop calls from 6,102 to 564. Generating the list every ten seconds increased estimated database reads by 57% and sent more data to the devices. Direct checks remain the default. The optional list can delay detection of a change within its 15-second acceptance window.

[Try a delivered-price threshold](docs/pin.ko.html#delivery) · [Merchant setup](pilot/pin.ko.md) · [Guest cart comparison](research/parcel.ko.md)

A ₩1 price drop removed free shipping and raised the total by ₩3,999 in a disposable WooCommerce shop. In the optional KR delivery mode, Chromium displayed two grouped alerts covering six products. All six detail rows matched independent guest carts. A changed deadline delayed one alert by a round. The merchant plugin runs in a local test environment only. A fee applied solely inside the cart can still invalidate a public estimate.

[Build a one-store watch from product URLs](docs/pin.ko.html) · [Setup and removal](pilot/pin.ko.md) · [Screen evidence and baselines](research/pin.ko.md) · [Agent input limits](research/url-agent.ko.md)

This experimental Chromium add-on asks for access to one HTTPS shop. It binds approved public KRW prices to exact links, IDs and SKUs. A disposable WooCommerce store returned identical rows in 380 individual requests or four batched requests, including enrollment and verification. In a private desktop run the browser showed one notice covering 77 price drops, then one repeat after a single price rose and fell again. Check delivery fees and checkout availability separately.

[Plan checks for an approved product](docs/activation.ko.html) · [Real sales and private Linux displays](research/activation.ko.md) · [Price filters](research/activation-woo.ko.md) · [Same-URL cached results](research/activation-agent.ko.md) · [Advance notice across retailers](research/activation-history.ko.md)

In a timed repeat with six eligible events, checking at opening led to one verified display. Adding two checks yielded five. A live campaign label in the shopping cart covered the stale paragraph as well. Four of five source folders offered no advance observation of a sale start, so keep a way to check watched IDs without a scheduled start. The sample does not establish delivery to customers.

[Create and check a public notice](docs/return.ko.html) · [CLI and walkthrough](pilot/return.ko.md) · [Matched WordPress posts](research/return-card.ko.md) · [OpenClaw sessions](research/return-agent.ko.md) · [Desktop cancellation](research/return-native.ko.md) · [Four additional retailers](research/return-history.ko.md) · [A later period](research/return-more.ko.md)

In a [second set of 28 unfamiliar layouts](research/unseen.ko.md), the reader recovered 148/224 eligible changes from ordinary HTML, 206 with the initial price, and 224 with either field labels or a visible # before the sale ID. [Stored descriptions](research/unseen-store.ko.md) reached [OpenClaw](research/unseen-agent.ko.md), but the scheduled sales were still inactive when tested. Check [page placement](research/placement.ko.md) and [live terms](research/store-return.ko.md) before notifying anyone.

We saved five visually identical offer formats under two WordPress roles and restarted the reader. With one known sentence layout, author posts led to 3/12 timely correct displays for plain HTML and 3/12 with added JSON-LD. Custom field annotations survived and yielded 12/12. A reader familiar with all four sentence layouts reached 12/12 with every format. These were isolated Chromium price cells and synthetic quotes.

[Is this still the approved sale?](docs/window.ko.html) · [Local store and agent exercise](pilot/window.ko.md) · [Retail history](research/change-history.ko.md) · [Recovery sizes](research/end-patch.ko.md) · [Model comparison](research/change-agent.ko.md)

If a shopper requests one alert for a particular sale, preserve their original permission deadline even when the seller extends the sale. In [44 decisions across two isolated WooCommerce stores](research/cart-window.ko.md), native Offer timestamps and a current cart identified all 10 eligible cases but also allowed 8 cases from other campaigns. Checking a sale identifier in the same cart response retained those 10 cases and excluded all 8. This measures eligibility before delivery.

[How much time remains to buy?](docs/mobile.ko.html) · [Agent and Android lab](pilot/mobile.ko.md) · [Historical replays](research/mobile-timing.ko.md) · [Device evidence](research/mobile.ko.md)

For a shopper who needs an hour to act, allow for both that hour and the time it takes to check and display an offer. Keeping the first check and moving only the last one gave 14,877 timely matches instead of 963 in one held-out Spot price replay. The baseline reserved only five minutes, the threshold was a 5% drop and all updates were assumed lost. This measures timing opportunities.

[What happens after Chromium exits?](research/closed.ko.md) · [Replay the paired screens](docs/closed.ko.html) · [Offline audit](pilot/closed.ko.md) · [Store activity](research/closed-history.ko.md) · [Push records](research/closed-messages.ko.md)

A local agent picked up one approved watch through Chromium native messaging. Across nine controlled opportunities it requested eight private quotes and produced six timely displays. The browser-only path requested three quotes and produced two. Two additional trials cover unannounced shipping changes and dropped signals. These are synthetic scenarios on isolated desktops.

**Research preview · changes since 0.4.1 are unreleased.** We use invented campaigns, historical prices, simulated notifications and local receivers. No buyer's device, live campaign or purchase conversion was measured. Keep the HTTP lab on loopback.

## Can an approved watch survive a browser restart?

[Replay the actual screens](docs/browser.ko.html) · [Try the offline Chromium extension](pilot/browser.ko.md) · [Read the trial](research/floor-browser.ko.md) · [Seller controls](research/floor-seller.ko.md) · [Finite daily checks](research/floor-history.ko.md) · [Prior art](research/floor-adoption.ko.md)

Approve a synthetic watch, close the popup and revisit the extension after two simulated sales. The downloadable exercise has no website permissions. A separate loopback trial checks what reached private Linux desktops when the browser restarted, the store changed wording or a seller reissued a stale price.

## Which private quotes can an agent safely skip?

[Compare four delivery scenarios](docs/mqtt.ko.html#private) · [HTTP measurements](research/quote-wire.ko.md) · [Native UCP](research/quote-ucp.ko.md) · [Recheck a cart](research/quote-reuse.ko.md) · [Historical prices with synthetic eligibility](research/quote-filter.ko.md) · [Adoption options](research/quote-adoption.ko.md)

Across four controlled cases, all 82 eligible totals were identified among 128 candidates. Filtering with current seller guarantees and returning a compact quote used 58,056 bytes of private HTTP traffic. Checking everyone with the batched Store API used 10.66 times as much. Native UCP used 4.55 times as much for everyone and 2.91 times as much with identical filtering. Trusting an old shipping table missed 30 opportunities. Display and conversion remain unmeasured in this panel.

## How many agents can act on one notice?

[Compare measured traffic](docs/mqtt.ko.html) · [Trace a store edit to a private screen](research/mqtt.ko.md) · [Try the Node-RED examples](pilot/mqtt.ko.md) · [Recover seller changes](research/mqtt-origin.ko.md)

With 128 watches on one product, one local receiver identified the same 64 candidates as individual subscriptions. MQTT traffic including the publisher fell from 27,959 to 400 bytes. Adding an assumed 1 KiB per private check reduced the ratio to 1.42. In a separate loopback run, WooCommerce, Mosquitto and Node-RED led to two independently approved displays across two offers.

## Can a first visit lead to a timely alert on the next sale?

[Try subscription discovery](docs/subscribe.ko.html) · [Run the local lab](pilot/subscribe.ko.md) · [Audit 256 desktop traces](research/subscription.ko.md) · [WordPress checks](research/sub-native.ko.md) · [Traffic estimates](research/sub-cost.ko.md) · [282 return scenarios](research/sub-return.ko.md)

On 12 synthetic late offers, stopping after the fallback read led to 4 confirmed displays. Keeping the same subscription open for processing until the cutoff led to 11. Both paths used 64 public requests. The second made 7 extra private cart checks. Both missed a change that came after the read and lost its delivery.

## Can a merchant reuse an existing promotion?

[Interactive replay](docs/promotions.ko.html) · [Offline kit](pilot/promotions.ko.md) · [Two controlled runs](research/promotions.ko.md) · [Sensitivity](research/promo-budget.ko.md)

Changing free shipping left a local Google for WooCommerce promotion unchanged. With two emails and one private quote per event, the largest discount produced one confirmed display in 12 trials. Adding the store's delivery conditions and using them to select the quote produced 12. We deliberately rotated a single qualifying code among 12 synthetic coupons. Across two runs HTML and the same text with JSON each produced 23 confirmed displays in 24 trials. Run `python3 -B -m tools.promo_replay` for the offline sample.

## What if the price stays flat and a coupon appears?

[Try coupon selection](docs/perks.ko.html) · [Offline kit](pilot/perks.ko.md) · [32 + 12 campaigns](research/perk.ko.md) · [Merchant events](research/perk-native.ko.md) · [Region and eligibility](research/perk-sharing.ko.md)

A ₩20,000 coupon can cost more than a ₩10,000 coupon once shipping is added. In 24 controlled events the largest discount produced six confirmed displays. Including delivery in a visible table produced 23, as did adding JSON to the same text. One screen in each of those arms was inconclusive. Private carts and permissions stayed separate.

## When a coupon changes after the email goes out

[Try out-of-order delivery](docs/perks.ko.html#resume) · [Resume a watch](pilot/resend.ko.md) · [28 campaigns and 15 follow-ups](research/resend.ko.md) · [OpenClaw exercise](research/resend-openclaw.ko.md)

Across 15 eligible opportunities in the main panel, the last HTML message led to nine confirmed displays. Using the highest revision across email and a public page led to twelve. Both sources can lag. The follow-up measures when another public read can save private cart checks.

## What if the agent missed the restock?

[Replay missing notices](docs/catchup.ko.html) · [Try native WooCommerce rows](pilot/option-updates.ko.md) · [32 campaigns](research/fresh.ko.md) · [Public price history](research/fresh-history.ko.md)

Across 24 synthetic campaigns, checking all 24 approved sizes took 576 personal cart checks. A fresh public list took 24 checks and 24 shared reads, with the same 24 timely displays. A complete HTML message also worked in these cases. In two separate trials the price changed again after the notice was prepared. Only a new read or a direct check could see that change.

## Which approved size should get the one alert?

[Try two sizes offline](docs/variants.ko.html) · [Seller and agent walkthrough](pilot/variants.ko.md) · [40 store trials](research/variant.ko.md) · [Public catalogs](research/variant-supply.ko.md) · [Concurrent receipts](research/variant-race.ko.md)

With at most one cart check, sorting by item price yielded 14 timely displays out of 22 eligible cases, both with and without JSON-LD. Using the current shipping threshold yielded 22. In separate exception cases, this shortcut yielded 2/5 and checking all approved options yielded 5/5. These are synthetic campaigns on virtual displays.

## Will the relevant offer fit in the agent’s input?

[Check six formats offline](docs/digest.ko.html) · [Seller and agent walkthrough](pilot/digest.ko.md) · [40 local campaigns](research/digest.ko.md) · [Reader checks](research/digest-reader.ko.md)

With a 20,000-byte body limit and 384 products, a plain HTML digest produced 14 timely displays in 16 trials. Repeating JSON-LD after each product produced 3. A common deadline and an HTML table produced 16. On 48 products or with the full body, each of the five timed formats produced 4 out of 4. Test the body the agent actually receives. If the whole message is available on the device, select approved items before applying the limit.

## When one shipping change affects a whole catalog

[Compare eight messages and make a notice](docs/rules.ko.html) · [Seller and agent walkthrough](pilot/rule-notice.ko.md) · [Results and limits](research/rule-mail.ko.md)

In the repeat run, a plain HTML digest and a change notice with recovery each produced 20 timely displays in 20 shipping-only cases. On 192 products the digest took 21,502 bytes and the change notice 445 bytes. Including the same initial price list reduces that ratio from 48.3 to 3.94. A rule without current prices missed all four qualifying price cuts in the exception set. Start with one self-contained message. Try changes alone only where the seller can confirm item scope and restore a lost price list.

## What if only delivery becomes free?

[Compare backup checks](docs/inbox.ko.html#guard) · [28 local runs and 16 follow-ups](research/change.ko.md) · [Merchant and agent exercise](pilot/shipping-update.ko.md) · [Shipping settings](research/adoption-shipping.ko.md) · [Recovering missed price changes](research/reconnect-history.ko.md)

Two irrelevant shipping edits exhausted both checkouts in eight trials. Agents that read the public rule and applied the local coupon saved a check for the real change and showed all eight alerts in time. When messages were late or missing, waiting for shipping updates alone caught only four of ten eligible exceptions. Compare against an agent that already schedules backup checks. All screens were virtual.

## Can an agent catch a sale without knowing its start?

[Compare two checks](docs/inbox.ko.html) · [32 sales and eight reversed message orders](research/surprise.ko.md) · [Plan checks using past observations](pilot/surprise-plan.ko.md) · [Public price range replay](research/surprise-bands.ko.md)

On 24 short local sales with accurate shipping review times, two fixed checks produced 8 timely displays, checking after a price email and again two seconds later produced 12, and combining the suggested time with a backup produced 24. On six eligible exceptions the fixed checks won 4 to 3. Adding a machine-readable time attribute to the same sentence did not improve quote discovery. All displays were virtual.

## What happens between generating a price email and showing an alert?

[Open the offline comparison](docs/inbox.ko.html) · [24 local sales](research/inbox.ko.md) · [Mailbox reconnections](research/inbox-lab.ko.md) · [Message extraction](research/inbox-reader.ko.md)

A single inbox poll led to 6 confirmed displays on 20 eligible watches. Catching up on connection and listening for changes led to 15 confirmed and one uncertain display. HTML and HTML with added JSON-LD led to the same 16 saved alerts when the SKU and deadline were known. With a known schedule, one direct checkout check at 3.9 seconds reached all 20. This used local SMTP and IMAP, private virtual screens and synthetic subscribers. No external mail was sent.

## Does a store with price alerts need another integration?

[Compare two campaigns](docs/compare.ko.html) · [Local price bands](pilot/price-bands.ko.md) · [WPC plugin and 144 screen traces](research/mail.ko.md) · [Devnet manual queue](research/devnet.ko.md) · [Historical prices](research/mail-history.ko.md)

In 18 local WooCommerce trials, an agent waking immediately when a target price email was generated showed the requested delivered total in time on 7 of 15 eligible watches. One retry after a failed quote reached 11. Checking two windows independently reached 15. We blocked outbound mail and used private virtual displays. The [checkout cost analysis](research/mail-bands.ko.md) separates modeled opportunities from those observations.

## Does the same shopper miss every sale?

Across four local series of six sales, 48 of 84 eligible watches led to a timely first display with HTML. Adding the same price in JSON-LD also led to 48. Using regional shipping rules to prioritize quotes led to 75. Two extra public reads on revision mismatches brought that to 78. One rotation policy missed an entire group of 24 despite checking each watch once.

[Screen evidence and limits](research/turns.ko.md) · [Audit repeated sales](docs/turns.ko.html) · [Plan the next checks](pilot/turns-queue.ko.md) · [Checkout request measurements](research/turns-batch.ko.md)

## When 100,000 watches compete for eight checkout checks

In [35 local sales](research/pool.ko.md), four qualifying campaigns allowed up to eight independent quotes per approach. HTML and the same price with JSON-LD each led to 11 timely displays. Shipping terms led to 24. Spending one check on a separate guest quote to test the advertised region led to 28. One of the four campaigns deliberately reversed the guidance. With accurate terms, the extra check displaced one valid alert each time. The count measures use of scarce checks. It says little about coverage of the full queue.

[Shared request calculator](docs/pool.ko.html) · [Merchant exercise](pilot/pool.ko.md) · [Observed shopping activity](research/pool-interest.ko.md) · [NGINX cache timing](research/pool-cache.ko.md)

## Can a coupon make an order more expensive?

A coupon can push an order below the free shipping threshold. In [two local WooCommerce runs](research/basket.ko.md), adding the same price as JSON-LD left timely displays at 19 of 21 eligible events. Applying a coupon in a fresh cart and removing it when needed confirmed the lowest allowed total on 18 displays in the first run and 21 in the repeat. That took 154 internal API calls per run, compared with 252 for two separate carts. [Reading a shopper’s existing cart](research/basket-drift.ko.md) can change its coupons. Use a separate authorized quote.

[Offline calculator](docs/basket.ko.html) · [Merchant exercise](pilot/basket.ko.md) · [OpenClaw text extraction](research/basket-clients.ko.md) · [Historical prices with hypothetical delivery rules](research/basket-history.ko.md)

## Which changes can an agent catch with three requests?

[Compare costs and replays](docs/relay.ko.html) · [Offline exercise](pilot/relay.ko.md) · [168 display traces and 88 follow-ups](research/relay.ko.md) · [WooCommerce hooks](research/relay-hooks.ko.md) · [Browser reconnects](research/relay-browser.ko.md) · [Price history costs](research/relay-cost.ko.md)

With at most three accesses after enrollment, plain HTML and HTML with matching JSON-LD each produced nine timely displays in 18 eligible local trials. A single connection carrying public prices on item and shipping changes plus at most two independent checkout checks produced 16. A held connection counts once here. Seller observation, reconnection and keepalive costs can change the adoption decision.

## When should the agent check again?

[Offline calculator](docs/wake.ko.html) · [Try the local example](pilot/wake.ko.md) · [160 virtual display traces](research/wake.ko.md) · [Tool caches](research/boundary-reader.ko.md) · [Browser corrections](research/boundary-chromium.ko.md) · [Real price history](research/boundary-history.ko.md)

With two follow-up reads, fixed timing found six of nine scheduled sales. Shortening the same HTML response’s lifetime at public price changes produced nine receipts and eight confirmed displays. One trace contained an unclassified pixel sample. Adding JSON-LD alone changed no receipt decisions. Preserve periodic checks when dates can change, verify that the reader reaches a current source and confirm the delivered total before display.

## Which page should the agent read next?

[Try the offline sitemap checker](docs/sitemap.ko.html) · [Run a four-shop example](pilot/directory.ko.md) · [288 display traces](research/sitemap.ko.md) · [Two new price panels](research/directory-transfer.ko.md) · [Small watch lists](research/directory-small.ko.md) · [HTTP/2 transfer](research/directory-wire.ko.md)

With four reads during a short price cut across 100 watches, rotating pages produced one confirmed display in 25 trials. Prioritizing pages with changed WordPress sitemap timestamps produced 24. Both paths had one inconclusive trace. Plain catalog HTML and the Store API each confirmed 25 with fewer requests. A scheduled start can leave the timestamp unchanged. Compare existing batch and delivery channels before adding new publication work.

## What survives the agent's reader?

[Local seller tool](docs/offer-line.ko.html) · [Compare 224 screen observations](docs/holdout.ko.html) · [Evidence and replication](research/holdout.ko.md) · [Try it offline](pilot/holdout.ko.md)

An independently written reader saw 16 unfamiliar single-product templates, followed by eight new templates from another author. On the new eight, adding Product/Offer JSON-LD raised single timely displays from three to eight for the raw HTML reader. After OpenClaw text extraction both versions yielded two. A prearranged line in the visible description yielded six. The first English author consistently used a cutoff phrase the parser missed. A follow-up tested wording and timestamp changes separately. These are synthetic merchant layouts and private virtual displays.

## If a price was saved but never appeared

[Compare 128 screen traces](docs/resume.ko.html) · [Local demo](pilot/resume.ko.md) · [Full results](research/resume.ko.md) · [Browser worker trial](research/resume-owner.ko.md)

Run `python3 -I -B pilot/offerwatch/scripts/watch.py resume-demo`. In 12 deliberately interrupted or controlled events that remained eligible, a new-insert-only consumer showed four prices exactly once. Reserving one attempt just before display confirmed nine, missed two and left one unresolved under each HTML format. Retrying after a fresh check confirmed ten but displayed two twice. No paired win from adding JSON-LD alone was confirmed. The local skill does not send notifications.

## If the receiver restarts

[Replay 128 isolated screen traces](docs/agent.ko.html#recovery) · [Paired analysis](research/receipts.ko.md) · [Receiver instructions](pilot/offerwatch/references/inputs.md#optional-receiver-handoff)

Run `python3 -I -B pilot/offerwatch/scripts/watch.py recovery-demo` to exercise a separate local receiver process and a lost acknowledgment. In a fault-enriched WooCommerce study, rechecking the quote and deduplicating by consent recovered six interrupted handoffs under each HTML format. Twelve of fifteen eligible sales produced a single confirmed display. The three that closed or changed before retry were missed. Markup alone produced no confirmed paired win. Saving a local entry and seeing a price on a device are separate outcomes.

## Try the portable agent skill

[Download and replay the skill offline (한국어)](docs/agent.ko.html) · [Skill instructions](pilot/offerwatch/SKILL.md) · [Input contract](pilot/offerwatch/references/inputs.md) · [Evidence](research/skill.ko.md)

Run `python3 -I -B pilot/offerwatch/scripts/watch.py demo` on Linux with Python 3.10 or newer. Build the four-file ZIP with `python3 -B -m tools.skill_kit`. The skill checks approved local files, records at most one match and sends nothing. An operator must refresh the public and private inputs.

Across 48 synthetic watches in a disposable WooCommerce store, four of the 20 matches first qualified after shipping changed at a fixed public price. OpenClaw and Hermes ran the demo through explicitly invoked execution tools. Codex indexed the skill and we executed its demo separately. One foreground command replaced 100 separate invocations in a timed local comparison. Both read local files repeatedly. Model cost and device receipt remain unmeasured.

## Finding one short sale across 100 watches

[Replay 20 trials and choose a page size](docs/sweep-report.ko.html) · [Four-minute walkthrough](pilot/sweep.ko.md) · [Design and limitations](research/sweep.ko.md) · [HTTP/2 measurements](research/h2-choice.ko.md)

Under a cap of ten public reads per round, individual HTML caught two of ten short sales. A single 100-item HTML page and a Store API batch each caught all ten on virtual desktops. Adding JSON-LD to either HTML layout left the count unchanged. Six follow-up trials tested repeated checkout decisions when a delivery rule changed at a constant merchandise price.

## Who still qualifies after a shipping change?

[Compare 288 local display traces](docs/personal-report.ko.html) · [Walkthrough](pilot/personal.ko.md) · [Count requests from an aggregate CSV](pilot/read-cost.ko.md) · [Methods and limits](research/personal.ko.md)

Filtering by the advance notice missed three of eight eligible watches after a change in free shipping. A shared public recheck at the start recovered all three. Adding structured data to a known HTML template yielded the same eligible counts. Across three scenarios, rechecking and shortlisting cut post-enrollment public reads from 96 to nine and personal cart checks from 45 to 19 while retaining 16 of 16 timely displays on virtual desktops. [Historical click overlap and synthetic transfer tests](research/page-cost.ko.md) show when sharing many different products can increase payload size.

## When the seller changes a scheduled sale

[Inspect 184 screen traces and score a local reader](docs/recheck-report.ko.html) · [Rehearsal](pilot/recheck.ko.md) · [HTTP findings](research/recheck.ko.md) · [Shared reads](research/recheck-load.ko.md)

On eleven rescheduled sales in an isolated store, retaining the first notice passed five strict display checks. Two fixed rechecks and two conditional waits each passed ten, with or without additional Offer markup. The two methods missed different sales. In a separate loopback test with 64 local watches of the same public item, sharing one reader reduced follow-up requests from 128 to two. Device delivery and independent merchant reuse remain unverified.

## What survives the agent’s reading tool?

[Inspect 112 screen traces](docs/announcement-report.ko.html) · [Prepare one item](pilot/announcement.ko.md) · [Methods and limitations](research/announcements.ko.md) · [Restart test](research/clock-jobs.ko.md)

After OpenClaw extracted the article, Korean copy with or without time attributes or JSON-LD led to identical lookup schedules. A short, single-item HTML notice and its Markdown equivalent each passed nine of ten strict display checks with one inconclusive trace on aligned sales. Both missed the two rescheduled sales. The earlier experiment below used raw source access.

## Can an agent learn the start before the sale?

[Merchant preview (Korean)](docs/start-card.ko.html) · [Compare 192 display traces](docs/start-report.ko.html) · [Methods and limits](research/start.ko.md) · [Merchant file adapter](pilot/sale-times.ko.md)

On eight four-second sales, native price HTML and native JSON-LD each produced four timely, non-lingering displays. Adding a future Offer to identical advance copy raised that count from six to eight. HTML time elements and a reader that knew both text formats also reached eight. With stale schedules the future Offer reached just two of five. A separate [revision experiment](research/start-corrections-plan.ko.md) distinguished reordered messages from lost corrections. All stores, checkouts and screens were isolated.

## Run an independent rehearsal

[Offline screen comparison (Korean)](docs/frames.ko.html) · [Observer instructions](pilot/START.ko.md) · [Merchant trial](pilot/merchant-reuse.ko.md) · [Lookup budget](research/watch-budget.ko.md)

Build a small, self-contained practice kit with `python3 -B -m tools.pilot_kit`. It includes a 520-frame exercise and three reference images. [Five temporary stores](research/merchant-rehearsal.ko.md) retained 1,470 drafts out of 1,500 planned products. Substituting the saved dates for the original plan hid 270 discrepancies and removed all 30 missing entries from the comparison. A counterfactual replay priced advance timing information against periodic checks, shared requests and perfect activation signals. Actual device delivery, labor savings and merchant reuse remain open.

## Will an existing subscription notice a second sale?

[Compare feeds offline (Korean)](docs/updates-report.ko.html) · [Display results](research/updates.ko.md) · [Merchant walkthrough](pilot/feed-check.ko.md)

In an isolated Blogwatcher test, adding JSON-LD to HTML left the original product link unchanged and yielded no new articles. Distinct change notices led to timely displays on 5 of 8 synthetic sales each for RSS, Atom and plain HTML links. A separate HTML body comparison also reached 5. On a challenge panel, reading a dedicated seller-checked feed directly reached 10 of 11, versus 9 for checked HTML and 1 for the original automatic discovery. The follow-up changed the publication process, discovery and seller workload together.

## Can 100 agents get an answer sooner?

[Offline cost and deadline calculator (Korean)](docs/cohort-report.ko.html) · [Cohort experiment](research/cohort.ko.md) · [HTTP arrival timing](research/public-burst.ko.md) · [Order history](research/catalog-overlap.ko.md)

Across two paths with 100 synthetic watches per arm, sharing one public read per observation and filtering candidates locally cut SQL from 352,314 to 26,648. When everyone qualified, receipts before three seconds fell from 48 to 36. In two follow-ups with ten eligible watches each, filtering reached all ten local inboxes within one second each time. Direct cart reads reached four and zero. These are isolated measurements. Device delivery and independent repeat adoption remain open.

## Which shipping changes reach the agent?

[Check coupon choices, observed displays and store costs offline](docs/zone-report.ko.html) · [Paired results in Korean](research/zone-delivery.ko.md) · [Merchant exercise](pilot/zone-check.ko.md)

OpenClaw text extraction removed the hidden JSON. On six eligible synthetic campaigns the regional text monitor reached one isolated screen in time with either version. A visible summary checked against the prose reached four, a template-specific adapter five, and an uncapped cart check six. Only the first pair holds the reader and visible copy constant. A separate [coupon test](research/zone-coupon.ko.md) found that applying a coupon can increase the total by invalidating free shipping. Preserve the shopper’s choice when ranking [cart checks](tools/zone_quote.py).

## When the product price stays the same

With mandatory use of a ₩10,000 coupon a free-shipping rule changed the delivered total from ₩105,000 to ₩90,000. A price-only agent missed the opportunity. Across two local WooCommerce trials a shipping-change signal cut post-enrollment cart checks from 48 to 4 and recorded the same eligible result at the same observation. The experiment also needed 56 shared settings reads. A follow-up recovered a lost signal on the next read by repeating the current revision until the agent could confirm it. These are persisted decisions in a lab. Device delivery remains unmeasured.

[Try different update sizes and missed signals](docs/refresh-report.ko.html) · [Methods and limitations in Korean](research/price-refresh.ko.md) · [Local price update tool](tools/woo_delta.py)

## How many offers fit in a single tool response?

The [local-only WooCommerce trial](research/woo-prices.ko.md) lets a manager select public SKUs once for 30 minutes. Each anonymous read checks the selection again. At a 4,096-character limit, the installed OpenClaw reader returned 7 full Store API rows, 62 compact JSON rows or all 100 tested compact rows as plain text. With 64-character SKUs and longer IDs, the text path fit 41. Both the text path and direct single-item HTML reached isolated screens during two eligible 14-second sales. These small lab trials establish a capacity difference under truncation. Real-device delivery and merchant reuse remain open. [Interactive Korean report](docs/price-report.ko.html) · [Paired data](results/woo-prices.json) · [Screen evidence](results/woo-price-trial.json)

## Is the buyer seeing an old price?

[Interactive report in Korean](docs/fresh-report.ko.html) · [Real-time cache trials](research/freshness.md) · [Offline price list](research/woo-list.ko.md) · [Two-cache sensitivity](research/cache-phases.md)

We warmed Chromium before scheduling three 14-second WooCommerce sales. Using the complete public response as an HTTP validator caught both eligible offers with 3.48–5.49× fewer body bytes through the qualifying cart. A validator based on the product edit timestamp missed the entire delayed sale. The installed OpenClaw tool also cached extracted results independently. A [local snapshot tool](tools/woo_list.py) rejects expired and incomplete batches before selecting carts. It does not contact a store or send alerts.

## Can the agent see the sale schedule?

[Interactive results in Korean](docs/slot-report.ko.html) · [Paired experiment](research/slots.md) · [Offline seller tool](docs/sale-note.ko.html)

We passed 32 synthetic announcements in five formats through OpenClaw's installed Readability module. On every page the ordinary text survived identically with or without Offer JSON-LD. A concise schedule in a paragraph survived all 32 times. Identical-looking text in an aside disappeared every time. In the [WooCommerce follow-up](research/woo-note.ko.md), the extractor sometimes returned the reviews form. Use the seller tool to compare the exact line against text a reader actually received.

## Check the schedule after import

The [WooCommerce staging plugin](research/woo-preflight.md) compares the original UTC plan with saved dates in batches of 100. Of 500 synthetic imports across five stores, 21 had no second in common with the planned sale. These SKUs appear first. The check does not change products or send alerts. [한국어 설치 안내](research/woo-preflight.ko.md)

## Find a discount created after enrollment

[Blind trials](research/discovery.md) · [Read cost and omissions](research/woo-batch.md) · [한국어 일괄 조회 안내](research/discovery.ko.md)

An item cost 90,000 KRW in the guest cart before the store's delayed job had put it in the sale list. A list of exact product IDs found it. Polling HTML and the same page with native JSON-LD both found it too. We tested eight restarted readers in three disposable stores, using independent guest carts and 24 private virtual screens.

A [separate OpenClaw Gateway](research/woo-live.md) requested fresh WooCommerce guest carts through one read-only MCP tool. At a constant item price, a shipping change brought the cart below the limit. The condition woke the local provider stub only on that third check. Channel delivery was disabled.

For a first integration, plan reads in groups of up to 100 IDs and compare private limits locally. In two 240-item panels this cut product requests from 240 to three while retaining all 89 candidates. Server processing was 1.77–2.14× faster. The following commands work offline on the included example. Neither sends a request. A candidate still needs a fresh cart, permission and a display check.

```sh
python3 -B -m tools.woo_watch plan examples/woo-watch.json
python3 -B -m tools.woo_watch review examples/woo-watch.json examples/woo-response.json
```

## Can the store honor the price before the sale ends?

[Inspect a WooCommerce CSV offline (한국어)](docs/woo.ko.html) · [Merchant instructions](research/woo.ko.md) · [Results and reproduction](research/woo.md)

A Seoul test store saved a timed sale nine hours early. Its duration still looked right. In five temporary WooCommerce 11.4.1 installations, the intended start and end survived 60 of 110 deliberately varied inputs and all 110 UTC projections. A separate one-minute sale checked the guest total and the agent's inbox in real time.

Even a one-won coupon could cost the shopper 14,999 KRW by removing free delivery. Across 40 carts and two Korean descriptions, adding a machine-readable copy of the terms raised exact qualifying candidates from 15 to 30 for a reader that recognized one description. A reader that understood both found 30 either way. These are controlled examples with synthetic inventory.

## What does another 20% off mean?

The [offline calculator in Korean](docs/discount.ko.html) compares the list price with the amount actually available at enrollment. Across [738,712 historical comparisons](research/store-prices.md), a discount field alone would produce 82,358 candidates below the requested savings. Checking for any decrease still left 1,921. The new [private watch helper](pao/savings.py) freezes the limit once. [Replay a feed](research/catalog.md) and compare it with an independent checkout ledger.

We also checked [publisher statements against regional listings](research/publisher.md) and used [grocery campaign records](research/coupons.md) to test which coupon a household might value. No personal records are included.

## Did the price appear before expiry?

The [virtual display experiment](research/native.md) closes Chromium, restarts the agent and observes actual Linux notification pixels on a private screen. Across ten paired timing conditions including repeats, the limited reader went from 6 timely alerts to 8. The stronger reader got 8 with either page. A paused queue later showed 15 invalidated alerts. Holding candidates and rechecking on resume showed none of those 15 and all five still valid. [Korean interactive report](docs/native.ko.html) · [Audit a local trace](research/native-evidence.md)

In a separate [32-phase sweep](research/native.md#a-12-effect-with-a-narrow-audience) the same markup change yielded 2/32 to 24/32 for a reader that missed the date label and 24/32 to 24/32 for one that read it. The 12× example assumes a two-second sale and one check per 32 seconds. Measure reader mix, actual activation lag and existing coverage before projecting any gains.

## When should the agent spend one of its checks?

[Try a two-minute sale](docs/timing.html) · [Markup and scheduled checks](research/opening.md) · [Stress test](research/opening-stress.md) · [Seller date reader](research/window.md) · [SQLite timer](research/schedule.md) · [MCP receipt](research/opening-bridge.md)

Move the activation lag to 30 seconds, then delay the read by 30 seconds. Compare a reader that already understands the visible announcement. Try stale prices with a final check against the same listing and against independent checkout. A new time hint can accelerate a wrong alert too.

The [historical prices study](research/grocery.md) asks which quotes to recheck under a fixed budget. [Archived station updates](research/station-history.md) and their [fault scenarios](research/station-stress.md) compare periodic checks, change references and local filtering by public amount. These studies separate time to a valid display from eventual coverage and total reads.

## Replay a sale before changing a feed

[Inspect saved product HTML or JSON-LD](docs/replay.html#offer) · [Input limits and CI examples](research/offer.md)

Paste a saved page, choose the exact SKU and enter the observation time. Inspect a fixed domestic offer in KRW or USD, revise the proposed terms and test against independent checkout evidence. Confirm all taxes and fees first. The [USD example study](research/us-transfer.md) shows how a one-cent discrepancy invalidated every displayed price. The downloadable fragment excludes the test ceiling and checkout record.

~~~sh
node tools/offer.cjs --sample | node tools/offer.cjs --replay - | node tools/replay.cjs --require-clean -
node tools/offer.cjs --sample-us | node tools/offer.cjs --replay - | node tools/replay.cjs --require-clean -
~~~

### From a merchant catalog to an agent inbox

1. [Audit missing fields and conflicting terms](research/catalog-audit.md). In a [historical sample](research/market-sample.md), only one of 87,827 otherwise promising links joined an expiry with a shipping country and rate. Separate terms may exist outside the sampled graph.
2. [Compile confirmed seller rules](research/prepare-catalog.md). A [date policy experiment](research/market-dates.md) tests an inclusive last day and reports the sensitivity to one large host. Never infer the seller's policy from currency.
3. [Read one SKU over local MCP](research/catalog-stdio.md). A [Python client and Node server](research/catalog-bridge.md) exercise a withdrawal, restart and one-shot local receipt. A [payload comparison](research/catalog-context.md) includes the smaller direct SKU response and a cached catalog.

### Compare alerts at the time of display

[Open OfferWatch Replay](docs/replay.html) · [Merchant example](docs/replay.html?sample=catalog) · [Reader comparison](docs/replay.html?sample=markup) · [Where this fits alongside Adobe and other tools](research/positioning.md)

Move the delay from 24 to 25 seconds on the short sale. The shopper can no longer order at the quoted price. Both feeds were read at the same instant. Try all five panels offline, then [import your own paired observations](research/replay.md). Use synthetic limits and a separate checkout history.

~~~sh
python3 -B tools/pack_replay.py
python3 -B tools/catalog.py examples/catalog --start 2030-01-01T00:00Z --end 2030-01-01T01:00Z --ceiling 700000 --checks 0 600 2400 | node tools/replay.cjs --require-clean -
python3 -B -m pilot.paired --contrast AB pilot/sample-ab.csv
~~~

The first command builds three independent offline HTML files. The second checks [two scheduled promotions](research/catalog.md). The third demonstrates [paired device analysis](pilot/paired.md) with synthetic records.

| Decision | Evidence |
| --- | --- |
| Choose what to trust | [72 browser trials and eight rechecks](research/markup-browser.md) observed the rendered inbox after the merchant tab closed. A visible-first reader gained one valid alert across seven opportunities. Both script-first readers introduced three wrong displays across twelve histories. |
| Publish a structured offer | [Adding JSON-LD](research/markup.md) improved one reader from 78 to 111 valid alerts out of 324 opportunities. A stronger reader fell from 117 to 111. Stale fields caused 96 more errors for that reader. [Two Qwen3 models](research/markup-model.md) made 144 local reads. Both still needed variant, stock and currency checks. |
| Recheck the total near display | [100,800 new histories](research/scale.md) gave 143 invalid displays at baseline, ten with disclosure, fresh quotes and a final read one second before display, and 148 at 15 seconds. A further 43,200 histories tested the cost of waking on sellouts. |
| Keep display time fixed | [Device stalls](research/delivery.md) across 72,000 histories and 43,200 follow-ups. With a predictable queue, deferring checkout 14 seconds cut errors from 101 to six with the same 15,151 timely displays. A second stall after a refresh could still cost valid alerts. |
| Reduce calls across watches | [100 watches on one public offer](research/fanout.md) allowed 500 callbacks to become five. [Historical orders](research/retail.md) show how sensitive this is to overlap. Across 100 distinct products, [one approved batch on reconnect](research/recovery-batch.md) saved 99 HTTP calls while retaining all 100 product checks. |

## Connect two agents

[Four price changes, one alert](research/webhook-a2a.md). A Python shop sends signed changes to the MCP Events SDK. The receiving host forwards each reference over A2A HTTP. The personal agent reads a current offer and keeps the shopper's ceiling local. A second test forces a failed cancellation and checks the store's retry queue after recovery. [Inspect the recorded decisions](docs/bindings.html#sdk).

Run `sh tools/check-sdks.sh --install` with Python 3.10+, Node.js 24, npm and a POSIX shell. The first run downloads locked packages. Rerun with `sh tools/check-sdks.sh`. The host roles are local and use synthetic data. See [the 15 A2A cases](research/a2a.md) for relay admission and timing tests.

## Test your store

[Open the merchant audit](docs/audit.html) to check one authorized alert against original and corrected quotes at the same moment. Bring synthetic price limits and independent checkout totals. All comparisons run locally. A mismatch report lists row numbers and fixes. The [command line](research/audit.md) also supports a strict gate for automated checks.

~~~sh
node tools/audit.cjs --sample | node tools/audit.cjs -
node tools/audit.cjs --require-clean examples/audit-clean.json
~~~

- [Reader agreement](research/audit-bridge.md). HTTP GET and MCP agreed across 24 observations. The independent checkout ledger still exposed four incorrect alert proposals.
- [After the store tab closes](research/browser-watch.md). Ten Chromium cases made a real WebMCP proposal and closed the store. A separate local agent used signed callbacks. Five inbox commits led to two visible notifications after final checks. No external device was contacted.
- [Seat openings](research/seats.md). The 8,192 map and price combinations and 29 timelines exposed two stale-state failures. See the [corresponding price fix](research/handoff-fixes.md) and the [25 additional cross-language cases](research/conformance-delta.md).

## Agent and shopping experiments

| Question | Evidence | Decision |
| --- | --- | --- |
| [Can the model set an alert?](research/agent-experiments.md) | 416 local classifications of 136 distinct bilingual messages. Eight OpenClaw turns with real inference across two model sizes. [Inspect the proposals](docs/intent.html). | Require confirmed structured permissions and expose cancellation independently. Derive prices from a verified quote. |
| [Can a failed callback be recovered?](research/reliability.md) | Fixed retries for incomplete quotes and cancellation during registration. 960 histories matched the prescribed behavior. The receiver still missed 36 of 108 first-sale windows. | [One authorized reconnect read](research/reconnect.md) can rescue a live sale. It has a cost and cannot revive an expired deal. |
| [Which policy wins?](research/field.md) | 216,000 synthetic histories and 43,200 new follow-up histories. Adaptive recovery caught 52.60% vs 46.04% for bounded recovery in the main holdout. [Explore 13 scenarios](docs/bench.html). | Check the read budget and callback attempts separately. A fresh quote can still change before display. |
| [What should a merchant change?](research/merchant-changes.md) | At the same four-read cap, disclosing charges gained 747 valid watches on the follow-up set with no losses or increase in invalid receipts. | Expose the payable total first. Measure corrections before speeding up publication. |

The model, HTTP and synthetic replay results have different denominators. No shopper was messaged. [Korean decision memo](research/validation.ko.md)

## Try it in three minutes

Open [the interactive lab](docs/index.html) locally. Withdraw permission while a signal is queued. Then try **Compare strategies** with a 60-minute delay. Use [Agent bindings](docs/bindings.html) to see which message goes to a second agent and which information stays local. The pages work from disk in English and Korean and have no analytics or remote dependencies.

From the repository root with Python 3.10+ and Node.js 20+, run these commands. No package install or cloud key is needed.

~~~sh
python3 -B -m pao.demo
python3 -B -m pao.conformance
python3 -B verify.py
~~~

The first command uses two actual local HTTP servers, SQLite and a background delivery worker. One active user receives the ₩700,000 quote. The revoked watch stays silent. Expect zero idle offer reads in the 100 ms observation window and one verification read after the change. Setup, including initial and reconciliation reads, is separate. Two verified callbacks include a challenge for each subscription. Only one change is dispatched. The last command runs the test suites and rebuilds the reports in isolation. [Optional Chromium checks](research/bindings.md) exercise the browser tools.

To preview the Pages site over HTTP, serve just its public directory.

~~~sh
python3 -m http.server 8080 --bind 127.0.0.1 --directory docs
~~~

For a virtual week with 36 active grants run `python3 -B -m experiments.week`. Both services restart while 24 callbacks are pending. Six watches are withdrawn before dispatch. Expect 18 single receipts across two discounts and a restock. All revoked, unchanged and exact-expiry cases remain silent. This test advances a virtual clock and drains the queue manually.

## What the experiments changed

| Decision | Result in the lab | Practical consequence |
| --- | --- | --- |
| [When to spend two reads](research/experiments.md) | Across 43,200 matched opportunities, a signal plus a scheduled check caught 19,152 before expiry. Two scheduled reads caught 15,360. For delivery under 15 minutes, scheduled led 12,480 to 12,432. | Choose a deadline and measure reliability before choosing a trigger. |
| [When the signal arrives promptly](research/experiments.md#exact-budget-comparison) | In 16,200 cases with fresh delivery and two reads used by every strategy, reacting to the signal caught 9,600 and the hybrid caught 8,040. | A reliable subscription can work without recurring page scans. This subset selects for delivery success. |
| [Whether markup is enough](research/storefront.md) | 90 local page trials used 144 GETs. Cross-checking JSON-LD reduced invalid receipts from 6 to 4 and valid hits from 9 to 7 out of 15. | Read an authoritative quote. Stale metadata can suppress good deals. |
| [When to stay silent](research/experiments.md#failure-controls-and-the-limit-of-rechecking) | The guarded policy still alerted for one cancelled sale when both the hint and page were stale. | Check for a genuinely independent revision, including corrections and cancellations. |

All counts are conditional on the declared clocks, delivery assumptions, costs and permissions. The two-read budget is a cap. Lost events leave unused reads. Webhooks also have a cost. The [first edition of OfferWatch Bench](BENCHMARK.md) includes parsing, polling phase and matched timing controls. The website's six-hour timing model and the newer two-read study answer different questions.

## Implement one part

| If you build… | Start here |
| --- | --- |
| A storefront | Add a versioned [current offer](examples/openapi.json) including shipping, expose a read tool and publish changes from the same transaction as the catalog update. [Operator steps](pilot/README.ko.md) |
| A personal agent | Keep the watch and its expiry locally. Check the grant again at final delivery. [Python lab](pao/http.py) · [Node decision example](examples/decision.cjs) |
| A protocol adapter | [MCP Events, WebMCP, Poppy, A2A, CloudEvents and more](research/standards.md) · [Implemented subset](PROFILE.md#5-transport-bindings-and-local-limits) |
| An evaluation harness | [18 decision vectors](examples/vectors.json) · [Manual assignments](pilot/plan.md) · [Ledger import](pilot/import.md) · [Assignment checks](pilot/reconcile.md) · [Matched outcomes](pilot/paired.md) |
| A product integration | Read [the product evidence](research/agents.md) for OpenAI dots, Claude Duet, Meta Muse, Instinct and Pickle. Check permission, availability and actual receipt evidence separately. |

Run a second language implementation against the same cases. The JavaScript example operates on fixture state. The Python implementation exercises the wire and inbox. Both were developed in this repository. We still seek independent reproductions.

~~~sh
mkdir -p artifacts
node examples/decision.cjs > artifacts/node-counts.json
python3 -B -m pao.conformance --compare artifacts/node-counts.json
~~~

## What worked with other implementations?

- A [Go consumer](optional/go/README.md) built from the written profile agreed on the original 18 counts. Go, Node and Python also matched all 21 [unlabeled cases](PROFILE.md#additional-suite-with-hidden-answers), including the actual revision of each qualifying receipt. One retracted sale would otherwise pass with the wrong price version.
- The [official MCP client](research/mcp-client.md) discovered and read a current quote over loopback. The [SDK push example](research/stream.md) used one connected stream, zero event polls and two reads. A withdrawn discount stayed silent. Only the later ₩680,000 offer reached the inbox.
- The [official Standard Webhooks and CloudEvents JavaScript SDKs](research/interop.md) exposed a timestamp spelling mismatch. After the adapter fix, either arrival order gave one inbox entry.
- An [installed OpenClaw Gateway](research/openclaw.md) ran an agent hook for one verified price change. The repeated request returned the same completed run. A local stub supplied the model response. Outbound messaging was disabled.

## Why this project exists

Price alerts, scheduled monitoring, agent discovery and event delivery all predate this work. The term [Personal Agent Optimization](https://promptingcompany.com/blog/personal-agents) is also in use. Spell out **Proactive Agent Optimization** when citing this project. Its research question is whether changing the merchant's publication method improves *verified, requested receipts* under a comparable budget, including the cases where silence is correct. The profile gives different transports one decision test and one way to describe missing evidence.

Read the [design record](docs/designs/watch.md), [change history](CHANGELOG.md) and [contribution guide](CONTRIBUTING.md). The preview has no license grant yet. External reuse and public distribution await the owner's license decision.
