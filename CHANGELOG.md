# Changes

## Unreleased

- [OfferWatch](docs/index.html) replays a recorded alert in Korean and English. [Launchpad](pilot/renew-launch.ko.md) adds an opt-in product list, a buyer link and an offline planner. [Sudden-sale tests](research/catch-renew-flash.ko.md) compare live HTML and JSON at equal request counts.
- [Compact](research/catch-renew-compact.ko.md) adds change messages, continuous gzip and a Node.js reader. [Compare displays and bytes](docs/renew-compact.ko.html) or [measure local store snapshots](pilot/renew-compact.ko.md).
- [Switchboard](research/catch-renew-switchboard.ko.md) shares verified public sales with connected agents after a store change. [Compare five readers](docs/renew-switchboard.ko.html) and [run the pilot](pilot/renew-switchboard.ko.md).
- [Bulletin](research/catch-renew-bulletin.ko.md) announces one store-wide time and serves current discounts. [Compare HTML and sale lists](docs/renew-bulletin.ko.html) or [use the local agent and MCP](pilot/renew-bulletin.ko.md).
- [Watchlist](research/catch-renew-watchlist.ko.md) pairs a public WooCommerce schedule with a persistent local agent. [Compare actual displays](docs/renew-watchlist.ko.html) or [try the pilot](pilot/renew-watchlist.ko.md).
- [CartLink](research/catch-renew-cartlink.ko.md) connects an opt-in WooCommerce schedule, an existing cart and an isolated Chromium extension. [Inspect OS display times](docs/renew-cartlink.ko.html) or [try the pilot](pilot/renew-cartlink.ko.md).
- [Connect](research/catch-renew-connect.ko.md) tests dated offers in 14 local browser contexts. [Prepare a KRW watch](docs/renew-connect.ko.html) or [connect a private MCP reader](pilot/renew-connect.ko.md).
- [FirstRecall](research/catch-renew-firstrecall.ko.md) corrects displayed grants after a stock change and rechecks when a stream falls silent. [Replay the timings](docs/renew-firstrecall.ko.html) or [run the reader](pilot/renew-firstrecall.ko.md).
- [FirstGrant](research/catch-renew-firstgrant.ko.md) compares how sellers handle simultaneous requests against a common budget and two item quotas. [Compare policies](docs/renew-firstgrant.ko.html) or [run the reader](pilot/renew-firstgrant.ko.md).
- [FirstCover](research/catch-renew-firstcover.ko.md) tests how long a shipping offer survives after the agent shows it. [Estimate merchant costs](docs/renew-firstcover.ko.html) or [run the reader](pilot/renew-firstcover.ko.md).
- [FirstBasket](research/catch-renew-firstbasket.ko.md) checks the delivered total of the items a person wants to buy together. [Test free shipping](docs/renew-firstbasket.ko.html) or [run the reader](pilot/renew-firstbasket.ko.md).
- [FirstRelay](research/catch-renew-firstrelay.ko.md) shares product changes while keeping watch rules on the device. [Recover a missed offer](docs/renew-firstrelay.ko.html) or [run the reader](pilot/renew-firstrelay.ko.md).
- [FirstDesk](research/catch-renew-firstdesk.ko.md) reads native WooCommerce products and rechecks the private cart before display. [Try a store file](docs/renew-firstdesk.ko.html) or [run the reader](pilot/renew-firstdesk.ko.md).
- [FirstStock](research/catch-renew-firststock.ko.md) separates restocks, new discounts and unconfirmed availability. [Compare alert reasons](docs/renew-firststock.ko.html) or [run the reader](pilot/renew-firststock.ko.md).
- [FirstFleet](research/catch-renew-firstfleet.ko.md) compares shared catalog changes with fresh private carts for each eligible watch. [Try a local price file](docs/renew-firstfleet.ko.html) or [run the reader](pilot/renew-firstfleet.ko.md).
- [FirstEcho](research/catch-renew-firstecho.ko.md) pairs public price history with local receipts and a bounded cart retry. [Simulate a missed signal](docs/renew-firstecho.ko.html) or [connect a local watch](pilot/renew-firstecho.ko.md).
- [FirstWindow](research/catch-renew-firstwindow.ko.md) tests a local price-drop filter and an optional cart query for missed offers. [Explore a missed drop](docs/renew-firstwindow.ko.html) or [try a CSV and MCP](pilot/renew-firstwindow.ko.md).
- [FirstAgain](research/catch-renew-firstagain.ko.md) tests whether shipping and price history on an existing cart can recover missed discounts. [Try a reconnect](docs/renew-firstagain.ko.html) or [inspect the adapters](pilot/renew-firstagain.ko.md).
- [FirstWake](research/catch-renew-firstwake.ko.md) compares independent clocks, change notifications and fresh WooCommerce carts. [Try an 8-second check](docs/renew-firstwake.ko.html) or [run the local adapters](pilot/renew-firstwake.ko.md).
- [FirstPlan](research/catch-renew-firstplan.ko.md) tests stale shipping announcements against live cart checks. [Make a calendar](docs/renew-firstplan.ko.html) or [read it locally](pilot/renew-firstplan.ko.md).
- [FirstInbox](research/catch-renew-firstinbox.ko.md) recovers unfinished checks in two local shop trials. [Reopen a saved item](docs/renew-firstinbox.ko.html) or [try the local agent tools](pilot/renew-firstinbox.ko.md).
- [FirstGrid](research/catch-renew-firstgrid.ko.md) tests a visible sale list with and without an equivalent JSON-LD graph. [Try different budgets](docs/renew-firstgrid.ko.html) or [build a local list](pilot/renew-firstgrid.ko.md).
- [FirstList](research/catch-renew-firstlist.ko.md) checks whether old changes can still be found after a burst of other saves. [Try a watchlist](docs/renew-firstlist.ko.html) or [run a local WooCommerce watch](pilot/renew-firstlist.ko.md).
- [FirstKnock](research/catch-renew-firstknock.ko.md) compares short-lived discounts across polling and public file updates. [Try a schedule](docs/renew-firstknock.ko.html) or [run a local WooCommerce watch](pilot/renew-firstknock.ko.md).
- [FirstBadge](research/catch-renew-firstbadge.ko.md) adds a [local WooCommerce trial and offline watch](pilot/renew-firstbadge.ko.md). [Generate a price history](docs/renew-firstbadge.ko.html) and compare its performance with a native offer across eight short sale windows.
- [FirstReturn](research/catch-renew-firstreturn.ko.md) compares six ways to recover a sale after a restart. [Replay the measurements](docs/renew-firstreturn.ko.html) or [test a read-only MCP resource and a local inbox](pilot/renew-firstreturn.ko.md).
- [FirstPage](research/catch-renew-firstpage.ko.md) compares the first visible alert for 101 simultaneous offers, checks WooCommerce time filters and tests recovery from bursts. [Explore the recordings](docs/renew-firstpage.ko.html) or [try local change times](pilot/renew-firstpage.ko.md).
- [Compare measured local traffic and CPU](docs/renew-firstwire.ko.html) for six price alert methods and [resume a local agent](pilot/renew-firstwire.ko.md). [FirstWire](research/catch-renew-firstwire.ko.md) replays 104,517 opportunities with the same clock and public prices.
- [Estimate the reach of a merchant signal](docs/renew-firstlook.ko.html) from a local CSV and [prepare a backup recheck](pilot/renew-firstlook.ko.md). [Compare real promotion schedules, cart histories and modeled workload](research/catch-renew-firstlook.ko.md).
- [Compare the first alert after a scheduled price drop](docs/renew-dropstart.ko.html) and [test the persistent watch](pilot/renew-dropstart.ko.md). [A controlled trial](research/catch-renew-dropstart.ko.md) checked 60 campaigns across two stores, including cancellations and added fees.
- [Replay a disconnected watch](docs/renew-droplease.ko.html) and [try the reader and seller timer](pilot/renew-droplease.ko.md). [Forty disconnects](research/catch-renew-droplease.ko.md) compare a seller promise with fixed expiry, including 20 agent restarts and changes outside the promise.
- [Replay price changes](docs/renew-dropgate.ko.html) or [run a persistent reader](pilot/renew-dropgate.ko.md). [Three WooCommerce experiments](research/catch-renew-dropgate.ko.md) measured how long correct and incorrect totals were visible across 576 edits, including lost and repeated signals.
- [Compare 100 agents requesting a guest price](docs/renew-dropwave.ko.html), [estimate cart calls from local timings](pilot/renew-dropwave-cost.ko.md) or [test a persistent reader](pilot/renew-dropwave.ko.md). [Research](research/catch-renew-dropwave.ko.md) covers 12,800 receipts, reconnects and a separate shopping history replay.
- [Compare timed price changes in a local shop](docs/renew-dropline.ko.html) or [connect two local processes](pilot/renew-dropline.ko.md). [Results](research/catch-renew-dropline.ko.md) cover 24 discounts, four 30-case stress runs and 140 days of public prices.
- [Export daily drops and three days of active discounts](docs/renew-dropboard.ko.html) or [test an opt-in local agent](pilot/renew-dropboard.ko.md). [The comparison](research/catch-renew-dropboard.ko.md) covers 240 store carts, 567 browser visits and shared price checks for 100 simulated agents.
- [Inspect 30 joint restarts](docs/renew-watchtray-results.ko.html) and [run the local inbox](pilot/renew-watchtray.ko.md). [The study](research/catch-renew-watchtray.ko.md) separates first card displays from new banners and tests how an apparent 12× gain changes over longer observation periods.
- [Explore interrupted agents](docs/renew-feedresume.ko.html) and [try the local recovery kit](pilot/renew-feedresume.ko.md). [The study](research/catch-renew-feedresume.ko.md) separates unfinished checks, repeated display attempts and genuinely new discounts.
- [Trace unannounced basket discounts](docs/renew-nowfeed.ko.html) and [compile an Atom feed](pilot/renew-nowfeed.ko.md) from confirmed totals. [Two isolated shops and a browser replay](research/catch-renew-nowfeed.ko.md) distinguish earlier price evidence, timely signals and connection loss.
- [Explore two local store trials](docs/renew-rulerelay.ko.html) and [compare seven recovery policies](pilot/renew-rulerelay.ko.md) after losing merchant updates. [The report](research/catch-renew-rulerelay.ko.md) separates cart reads, snapshot access and screen observations.
- [Preview a Flycart bulk discount CSV locally](docs/renew-rulefeed.ko.html) and [replay an approved schedule](pilot/renew-rulefeed.ko.md). The [lab report](research/catch-renew-rulefeed.ko.md) compares browser display timing, fixed polling, learned schedules and stale revisions.
- [Inspect the timing of 13 offers](docs/renew-feedbridge.ko.html) and [replay four local policies](pilot/renew-feedbridge.ko.md) with a merchant-approved schedule. [Tests and limitations](research/catch-renew-feedbridge.ko.md) include missing events and mid-sale revisions.
- [Estimate basket reuse](docs/renew-warmquote.ko.html) with private aggregate counts and [replay ten scheduled discounts](pilot/renew-warmquote.ko.md). [See the warm server comparison](research/catch-renew-warmquote.ko.md) before using the earlier process startup or shared basket ratios.
- [Replay a quantity discount](docs/renew-quotepulse.ko.html) and [check guest quotes against private budgets](pilot/renew-quotepulse.ko.md). [Compare the results](research/catch-renew-quotepulse.ko.md) with a public quantity table and a plain numerical total.
- [Compare promotion wording](docs/renew-offercheck.ko.html) and [send confirmed totals to the offline reviewer](pilot/renew-offercheck.ko.md). [Check what actually appeared](research/catch-renew-offercheck.ko.md) before the simulated expiry.
- [Check daily unit and bundle prices](docs/renew-dailywatch.ko.html) with a private budget. [Replay the same week with both formats](pilot/renew-dailywatch.ko.md) and [compare results on public retail records](research/catch-renew-dailywatch.ko.md).
- [Separate offer history from wake timing](docs/renew-lotwake.ko.html). [Score the same opportunity four ways](research/catch-renew-lotwake.ko.md) and [audit a private sample without sending alerts](pilot/renew-lotwake.ko.md).
- [Restore a private watch after a process restart](docs/renew-lotkeep.ko.html). [Compare 72 screen trials](research/catch-renew-lotkeep.ko.md) and [replay a local MCP resource and inbox](pilot/renew-lotkeep.ko.md).

- [Recover an offer after a lost update](docs/renew-lotsync.ko.html). [Compare 96 screen trials](research/catch-renew-lotsync.ko.md) and [serve a local MCP resource to multiple watches](pilot/renew-lotsync.ko.md).

- [Test minimum quantities and lot sizes](docs/renew-lotbell.ko.html). [Inspect 5,112 requests per shop](research/catch-renew-lotbell.ko.md) and [check merchant settings against cart results](pilot/renew-lotbell.ko.md).

- [Test a combined order limit](docs/renew-rulebell.ko.html). [Inspect 3,804 requests per shop](research/catch-renew-rulebell.ko.md) and [check a menu against fresh carts](pilot/renew-rulebell.ko.md).

- [Check two options in one cart](docs/renew-twinbell.ko.html). [Inspect 1,396 paired requests per shop](research/catch-renew-twinbell.ko.md) and [publish just the valid combinations](pilot/renew-twinbell.ko.md).

- [Test WooCommerce quantity hints](docs/renew-shelfbell.ko.html) when another shopper holds the last units. [Compare displays and verified carts](research/catch-renew-shelfbell.ko.md) or [run a local seller and agent](pilot/renew-shelfbell.ko.md).

- [Check which deals have enough units](docs/renew-unitbell.ko.html). [Replay a local inventory extract](pilot/renew-unitbell.ko.md) or [review the paired cart and display tests](research/catch-renew-unitbell.ko.md).

- [Compare restock alerts and gaps in coverage](docs/renew-stockbell.ko.html). [Check two inventory feeds](pilot/renew-stockbell.ko.md) or [review real cart and desktop trials in an isolated shop](research/catch-renew-stockbell.ko.md).

- [Compare the time an expired price stays visible](docs/renew-cartbell.ko.html). [Try your own observations](pilot/renew-cartbell.ko.md) or [review the paired store and display tests](research/catch-renew-cartbell.ko.md).

- [Compare wake policies](docs/renew-quietbell.ko.html) on the same price trace. [Run a local receiver](pilot/renew-quietbell.ko.md) and [check whether expiry times kept old prices off the screen](research/catch-renew-quietbell.ko.md).

- [Check discounts across several releases](docs/renew-livecross.ko.html) with a local price history and wake times. [Replay merchant prices and account decisions](pilot/renew-livecross.ko.md) and [inspect isolated OpenClaw measurements](research/catch-renew-livecross.ko.md).

- [Compare actual visibility and callback time](docs/renew-readycast.ko.html) with paired CSV records. [Run a local publisher and one worker per account](pilot/renew-readycast.ko.md) and [inspect isolated OpenClaw measurements](research/catch-renew-readycast.ko.md).

- [Compare streams and scheduled price checks](docs/renew-pricecast.ko.html) using [public price history](research/catch-renew-pricecast-data.ko.md) or [a local CSV](pilot/renew-pricecast.ko.md). [Replay concurrent WooCommerce checks and interrupted streams](research/catch-renew-pricecast.ko.md).

- [Share a fresh public read across agents](docs/renew-freshgroup.ko.html). [Compare timely displays and cost on both HTTP hops](research/catch-renew-freshgroup.ko.md) and [estimate overlap with local public logs](pilot/renew-freshgroup.ko.md).

- [Test seller change records for approved offers](docs/renew-changepass.ko.html). [See why a fresh batch beat cached replies](research/catch-renew-changepass.ko.md) and [compare your own price history offline](pilot/renew-changepass.ko.md).

- [Recover a queued alert after a worker exits](docs/renew-queueonce.ko.html). [Compare fresh carts with stale approvals and duplicate displays](research/catch-renew-queueonce.ko.md) and [try a local handoff](pilot/renew-queueonce.ko.md).

- [Share a check across agents](docs/renew-onecheck.ko.html) with a seller event code. [Compare existing verification counts](pilot/renew-onecheck.ko.md), [inspect trial results](research/catch-renew-onecheck.ko.md) and [recover pending approvals after a crash](research/catch-renew-onecheck-resume.ko.md).

- [Wake an agent for stock rechecks](docs/renew-duewatch.ko.html) for local watches using [a local timer and an OpenClaw adapter](pilot/renew-duewatch.ko.md). See [display measurements](research/catch-renew-duewatch.ko.md), [stale notifications](research/catch-renew-duewatch.ko.md#표시-중에-선점이-바뀌면) and [batching limits](research/catch-renew-duewatch-data.ko.md).

- [Schedule stock rechecks](docs/renew-rechecktime.ko.html) for local watches using [a quantity calculator and read-only MCP resource](pilot/renew-rechecktime.ko.md). See [display measurements](research/catch-renew-rechecktime.ko.md), [cart tests](research/catch-renew-rechecktime-woo.ko.md) and [order and cart simulations](research/catch-renew-rechecktime-data.ko.md).

- [Preserve returning discounts](docs/renew-keepsake.ko.html) for local watches using [checked backups and portable summaries](pilot/renew-keepsake.ko.md). See [display measurements](research/catch-renew-keepsake.ko.md), [restart tests](research/catch-renew-keepsake-crash.ko.md) and [long price histories](research/catch-renew-keepsake-data.ko.md).

- [Repair missing price and stock observations](docs/renew-tracegap.ko.html) and [replay local decisions](pilot/renew-tracegap.ko.md). Compare [on-screen results](research/catch-renew-tracegap.ko.md), [historical prices](research/catch-renew-tracegap-data.ko.md) and [silent reservation expiry](research/catch-renew-tracegap-woo.ko.md).

- [Compare restock preferences](docs/renew-resume.ko.html) and [replay a disconnected device](pilot/renew-resume.ko.md) with [WooCommerce CSV](pilot/renew-resume-woo.ko.md) and [local MCP](pilot/renew-resume-mcp.ko.md). See [restart measurements](research/catch-renew-resume.ko.md) and [public price data](research/catch-renew-resume-data.ko.md).

- [Replay staggered checks](docs/renew-gather.ko.html) and [apply local price updates](pilot/renew-gather.ko.md). Compare [actual screen outcomes](research/catch-renew-gather.ko.md), [simulated delays](research/catch-renew-gather-delay.ko.md), [cart arrivals](research/catch-renew-gather-data.ko.md) and [concurrent store updates](research/catch-renew-gather-race.ko.md).

- [Check a public catalogue against guest carts](docs/renew-wave.ko.html), [compare batch timing](pilot/renew-wave.ko.md) and [import saved WooCommerce responses](pilot/renew-wave-woo.ko.md). Measure [timely displays](research/catch-renew-wave.ko.md), [buyer overlap](research/catch-renew-wave-data.ko.md) and [isolated cart sessions](research/catch-renew-wave-fork.ko.md).

- [Compare fee notices against final cart checks](docs/renew-charge.ko.html) and [try local opt-in checks on revised totals](pilot/renew-charge.ko.md). Study [desktop displays](research/catch-renew-charge.ko.md) and [freight on past orders](research/catch-renew-charge-data.ko.md).

- [Check saved product deadlines in batches](pilot/renew-clock.ko.md). [Compare HTML and Offer data](docs/renew-clock.ko.html) and [see when a price history competes for scarce cart checks](research/catch-renew-clock.ko.md).

- [Choose between saving money and returning to budget](docs/renew-choice.ko.html). Convert WooCommerce exports, [retain consented local watches across sessions](pilot/renew-choice.ko.md) and [check first eligible cart times](research/catch-renew-choice.ko.md).

- [Measure a shared price feed through to a virtual desktop](docs/renew-mirror.ko.html). [Try a merchant journal](pilot/renew-mirror.ko.md), examine [initial display latency](research/catch-renew-mirror.ko.md) and [separate voluntary returns from background activity](pilot/renew-revisit.ko.md).

- [Compare seller traffic across 1,200 synthetic watches](docs/renew-pool.ko.html). [Replay private price conditions](pilot/renew-pool.ko.md) and review [the cost of public updates](research/catch-renew-pool.ko.md).

- [Compare public price updates and webhooks](docs/renew-bridge.ko.html) with conditional requests, the previous price and [paired virtual screens](research/catch-renew-bridge.ko.md). Run the [offline seller and agent example](pilot/renew-bridge.ko.md).

- [Compare extra webhook attempts against timely displays](docs/renew-handoff.ko.html) in five delivery policies. [Run a two-process recovery demo](pilot/renew-handoff.ko.md) and [review the observed failures](research/catch-renew-handoff.ko.md).

- [Compare two routes and their actual combined displays](docs/renew-backstop.ko.html) with [your own observations](pilot/renew-backstop.ko.md). Includes [native sale expiry and revision receipts](research/catch-renew-backstop.ko.md) and [the effects of delayed recovery and shared outages](research/catch-renew-backstop-data.ko.md).

- [Diagnose a late discount alert](docs/renew-postmark.ko.html) from [local CSVs](pilot/renew-postmark.ko.md). Compare [registered WooCommerce webhooks and timed virtual displays](research/catch-renew-postmark.ko.md), [merchant observation procedures](research/catch-renew-postmark-adoption.ko.md) and [price changes across four years in France](research/catch-renew-postmark-data.ko.md).

- [Check a discount after signup](docs/renew-intraday.ko.html), [compare price periods and compact records offline](pilot/renew-intraday.ko.md) and [replay delayed notices and virtual displays](research/catch-renew-intraday.ko.md). Includes separate studies on [message limits](research/catch-renew-intraday-capacity.ko.md), [hourly marketplace prices](research/catch-renew-intraday-market.ko.md) and [reported fuel prices](research/catch-renew-intraday-retail.ko.md).

- [Check daily prices](docs/renew-daybook.ko.html), [convert WooCommerce CSVs, apply regional surcharges and retain eight days locally](pilot/renew-daybook.ko.md). [Compare measured HTTP cost and on-screen alerts](research/catch-renew-daybook.ko.md) with simulations on archived [retail](research/catch-renew-daybook-retail.ko.md) and [marketplace](research/catch-renew-daybook-market.ko.md) prices.

- [Compare missing and conflicting prices across three sources](docs/renew-stitch.ko.html), [audit merchant notice times](research/catch-renew-stitch-calendar.ko.md) and [check how failures affect delivery](research/catch-renew-stitch.ko.md).

- [Check an offer on a new device](docs/renew-arrival.ko.html) with an independent price record, [replay consent and cart checks over local MCP](pilot/renew-arrival.ko.md), and inspect [misses and false alerts](research/catch-renew-arrival.ko.md).

- [Compare a shipping-inclusive offer with seven days of prices](docs/renew-usual.ko.html), [check independent receipts](pilot/renew-usual.ko.md) and inspect [which offers led to timely or unwanted notifications](research/catch-renew-usual.ko.md).

- [Find missed shipping price drops](docs/renew-reprice.ko.html) in an anonymous cart history, [try two observations with a local MCP client](pilot/renew-reprice.ko.md) and [compare notifications before expiry](research/catch-renew-reprice.ko.md).

- Fixed the [private watch example](examples/renew-roster/try.py) when an acknowledgement takes longer than the retry interval. It skips one queued copy of the previously acknowledged signal and still checks that the intentionally dropped signal is retried.

- [Try a lower free shipping threshold](docs/renew-rateshift.ko.html) across different items. Includes a [seller notice and private watch CSV](pilot/renew-rateshift.ko.md), [checkout and display trials](research/catch-renew-rateshift.ko.md), a [historical replay](research/catch-renew-rateshift-history.ko.md) and [WooCommerce change detection](research/catch-renew-rateshift-hooks.ko.md).

- [Check shared guest totals](docs/renew-relaycart.ko.html) in four successive waves. Includes [late fee changes](research/catch-renew-relaycart.ko.md), [shipping zone tests](research/catch-renew-relaycart-zone.ko.md), [historical demand](research/catch-renew-relaycart-history.ko.md) and a [local adoption calculator](pilot/renew-relaycart-demand.ko.md).

- [Try a discount that cancels free shipping](docs/renew-twins.ko.html). Compare a threshold and paid fallback with a free shipping flag. Includes [screen evidence](research/catch-renew-twins.ko.md), [WooCommerce export checks](research/catch-renew-twins-export.ko.md) and a [local decision tool](pilot/renew-twins-retry.ko.md) for choosing when to check a second store.

- [Compare two offers with one cart check](docs/renew-outbid.ko.html). Includes a [local MCP adapter](pilot/renew-outbid-mcp.ko.md), [screen tests](research/catch-renew-outbid.ko.md), KRW conversion and destination checks, and [historical replay of shared fee revisions](research/catch-renew-outbid-stamp.ko.md).

- [Compare prices across stores](docs/renew-rival.ko.html) with an [offline CSV kit](pilot/renew-rival.ko.md). Includes [three isolated store pairs](research/catch-renew-rival.ko.md), clock offsets, historical seller selection and a [shared summary for multiple budgets](research/catch-renew-rival-windows.ko.md).

- [Compare shipping and cart traffic](docs/renew-floor.ko.html) across [108 local trials](research/catch-renew-floor.ko.md). Includes an [offline CSV checker](pilot/renew-floor.ko.md), delayed and skipped requests, revised fees, sensitivity to position, and a separate [research-only Olist analysis](research/catch-renew-floor-history.ko.md).

- [Replay the first price check](docs/renew-phase.ko.html). Compare HTML and JSON-LD with and without explicit deadlines, check and display timing, and two device assignments across [five isolated runs](research/catch-renew-phase.ko.md). The [offline kit](pilot/renew-phase.ko.md) includes a separate timing model.

- [Check price alerts against independent screen records](docs/renew-evidence.ko.html). The [two-file kit](pilot/renew-evidence.ko.md) checks missing evidence, retries and withdrawal. [Isolated replay](research/catch-renew-evidence.ko.md) covers 540 opportunities and reports two excluded runs.

- [Check offer deadlines](docs/renew-dispatch.ko.html) in local WooCommerce product JSON, replay 33 measured scenarios and compare independent alert cohorts with unknown outcomes. The [offline package](pilot/renew-dispatch.ko.md) includes the queue, latency adjustment, feed reader and the measured inputs.

- [Replay the second discount](docs/renew-roundtrip.ko.html) or check a pair of receipt logs with the [offline kit](pilot/renew-roundtrip.ko.md). Two [isolated WooCommerce and OpenClaw runs](research/catch-renew-roundtrip.ko.md) tested whether the preceding total changed which alert appeared before the deadline. Missing observations remain unknown.

- [Compare four ways to spend a cart budget](docs/renew-bank.ko.html) on two public snapshots of a test store. A [local SQLite adapter](pilot/renew-bank.ko.md) remembers spent checks. [Nine quarters of prices](research/catch-renew-bank.ko.md), four isolated shops and an OpenClaw display experiment separate timing from file format.

- [Check what reached a private desktop after the tab closed](docs/renew-doorbell.ko.html) and [run a local extension](pilot/renew-doorbell.ko.md). [Measure delivery and expiry](research/catch-renew-doorbell.ko.md) alongside WooCommerce changes, OpenClaw rereads and missed signals in a second quarter of prices.

- [Replay a second discount](docs/renew-encore.ko.html), [reuse a private bookmark and separate new store items](pilot/renew-encore.ko.md). [Compare equivalent HTML and JSON records](research/catch-renew-encore.ko.md) against full histories, sparse observations and two runs of the same WooCommerce cart scenario.

- [Compare actual guest carts after a timed alert](docs/renew-honour.ko.html). [Audit a merchant’s paired trials locally](pilot/renew-honour.ko.md). [Screen and cart results](research/catch-renew-honour.ko.md) separate price evidence, cart support, stale displays and missed alerts.

- [Explore eight delivery paths and simulated seller demand](docs/renew-crossing.ko.html). [Use public price and cart exports](pilot/renew-crossing.ko.md) with a local device ledger. [Read the results](research/catch-renew-crossing.ko.md) including stale prices and a reversal in the HTML versus JSON comparison.

- [Compare real cart timing in two short windows](docs/renew-finishline.ko.html) and [try a local agent pane](pilot/renew-finishline.ko.md). [Measured cart-to-screen trials](research/catch-renew-finishline.ko.md) separate document format, prior evidence and verification timing. [Session-dependent fees](research/catch-renew-finishline-native-state.ko.md) limit which guest carts can be reused.

- [Start from one WooCommerce export](docs/renew-shelfstart.ko.html), [review an existing price drop report](pilot/renew-shelfstart-overlap.ko.md) and [collect regional observations](pilot/renew-shelfstart-batch.ko.md). [Paired browser trials](research/catch-renew-shelfstart-paired.ko.md) separate HTML versus JSON from the evidence of earlier purchasable totals. [Public price replay](research/catch-renew-shelfstart-peaks.ko.md) tests when a seller can skip checks.

- [Monitor several items](docs/renew-roster.ko.html) and [try the local MCP client workflow](pilot/renew-roster.ko.md). [OpenClaw sessions](research/catch-renew-roster-wake.ko.md) tested recovery after missing a wake signal. [Six disposable stores](research/catch-renew-reopen-retry.ko.md) tested current offers and price history on virtual screens.

- [Compare renewal timing](docs/renew-reopen.ko.html) and [run a local receiver](pilot/renew-reopen.ko.md). Check [store evidence and restart recovery](research/catch-renew-reopen.ko.md), [timing and subscriptions](research/catch-renew-reopen-watch.ko.md), [database costs](research/catch-renew-reopen-idle.ko.md), [scheduled sale capture](research/catch-renew-cron.ko.md), [real HTTP traffic](research/catch-renew-wire.ko.md) and [noncommercial promotion history](research/catch-renew-overtime.ko.md).

- [Inspect a stale price alert](docs/renew-sentry.ko.html), [run a local agent](pilot/renew-sentry.ko.md) and [subscribe to one public price](pilot/renew-sentry-mcp.ko.md). Compare [queued and visible alerts](research/catch-renew-sentry.ko.md), [expiry information](research/catch-renew-cutoff.ko.md), [restart behavior](research/catch-renew-retract.ko.md) and [the cost of rechecking prices](research/catch-renew-attrition.ko.md).

- [Run a persistent receiver](docs/renew-runner.ko.html) and compare [automatic WooCommerce capture](research/catch-renew-capture.ko.md), [missing evidence](research/catch-renew-coverage.ko.md), [price schedules](research/catch-renew-unseen.ko.md), and [shared cart checks](research/catch-renew-fanout.ko.md).

- [Check a store CSV and compare first and repeat discounts](docs/renew-show.ko.html). Reproduce [40 seller documents](research/catch-renew-paired.ko.md), [27 price snapshots](research/catch-renew-natural.ko.md), and [screen recovery](research/catch-renew-show.ko.md). Try the [WooCommerce collector](pilot/renew-clerk.ko.md) and [offline receiver](pilot/renew-show.ko.md).

- [Try the local Python inbox](docs/renew-pocket.ko.html) and its [read-only MCP connection](pilot/renew-pocket-mcp.ko.md). Recheck [missing prices](research/catch-renew-gaps.ko.md), [mid-edit totals](research/catch-renew-interleave.ko.md) and [scheduled local delivery](research/catch-renew-pocket.ko.md).

- [Try regional shipping histories](docs/renew-landed.ko.html) with a [local CSV and a private budget](pilot/renew-landed.ko.md). Test [a stalled assistant](docs/renew-lease.ko.html), [changing gaps in inventory events](docs/renew-blindspot.ko.html) and [private coupons](docs/renew-frontier.ko.html). These experiments use isolated carts and offline replays.

- [Compare inventory changes with observed screens](docs/renew-rebound.ko.html) or [check a local timeline](pilot/renew-rebound.ko.md). The lab also covers [missing release signals](docs/renew-vacancy.ko.html), [notification receipts](docs/renew-acknowledge.ko.html) and [relay traffic](docs/renew-partition.ko.html). Screen observations do not establish customer attention.

- [Compare shared stock and compact candidate lists](docs/renew-circulate.ko.html) or [use aggregate shop counters](pilot/renew-circulate.ko.md). Explore [released inventory](docs/renew-unhold.ko.html), [store-specific price lists](docs/renew-locality.ko.html), and [recovery after a sender stops](docs/renew-takeover.ko.html). The local trials do not measure customer engagement.

- [Compare personal shopping lists and final merchant quotes](docs/renew-shortlist.ko.html), [replay delayed receipts](pilot/renew-shortlist.ko.md), and inspect [concurrent holds](docs/renew-contend.ko.html) or [overlapping alerts](docs/renew-overlap.ko.html). The separate [transaction simulation](docs/renew-pressure.ko.html) includes noncommercial Olist-derived material under its stated terms.

- [Check a held item before sending a sale alert](docs/renew-headroom.ko.html). The [offline reviewer](pilot/renew-headroom.ko.md) compares one-unit candidates and cart totals. Explore [quantities](docs/renew-quantities.ko.html), [conflicting stock fields](docs/renew-stockflags.ko.html) and [corrections](docs/renew-revise.ko.html).

- [Replay reconnections and compare store-specific price histories](docs/renew-broadcast.ko.html). The offline reviewer also works as a [Node.js command](pilot/renew-broadcast.ko.md). [Check scheduled sale visibility](docs/renew-planned.ko.html), [vary read timing](docs/renew-week.ko.html) and [inspect alerts after a worker stops](docs/renew-guard-live.ko.html).

- [Compare one alert across sixteen products](docs/renew-bell.ko.html) using a shared reader and actual cart deadlines. [Check seller markup](docs/renew-markup.ko.html), [vary the visit interval](docs/renew-minimum.ko.html) and [inspect late reappearance](docs/renew-clear.ko.html). The revised isolated command checks permission before reading public documents. Build the offline examples with `python3 -B -m optional.catch_renew_bell_kit --write`.

- [Replay a gateway restart](docs/renew-command.ko.html), [check whether a store needs another field](docs/renew-hook.ko.html) and [recover a lost receipt](docs/renew-cursor.ko.html). Run `python3 -B -m optional.catch_renew_command_kit --write` to bundle all three with the CSV demo.
- [Test equal daily check budgets](research/catch-renew-adapt-priority.ko.md) and [measure the loss from ignoring a true change](research/catch-renew-adapt-stop.ko.md).

- [Review repeat discounts on local CSV files](docs/renew-inbox.ko.html) and [compare late updates across two stores](docs/renew-saves.ko.html). Rebuild the [local kit](pilot/renew-inbox.ko.md) with `python3 -B -m optional.catch_renew_inbox_kit --write`.
- Check [HTML and JSON-LD conflicts](research/catch-renew-reader.ko.md), [compressed price history](research/catch-renew-jump.ko.md) and [recovery when product history is missing](research/catch-renew-patchy.ko.md).

- [Compare four versions of the same offer page](research/catch-renew-card.ko.md) with one agent. See [what happens during the final second](research/catch-renew-rollover.ko.md) and [choose a five-minute exercise](pilot/renew-onboarding.ko.md).

- [Check what fits on screen](docs/renew-shelf.ko.html) and [try a local notification](pilot/renew-shelf.ko.md). Build the demonstration with `python3 -B -m optional.catch_renew_shelf_kit --write`. Compare [store costs](docs/renew-native.ko.html) and [visit timing](research/catch-renew-clockfit.ko.md).

- [Replay a stopped worker with two local stores](docs/renew-wake.ko.html), [compare four ways to check shipping and prices](docs/renew-quote.ko.html) and [try a private digest preview](pilot/renew-wake.ko.md). Read the [item coverage analysis](research/catch-renew-digest.ko.md) and [native WooCommerce comparison](research/catch-renew-fields.ko.md).

- [Review notification records after closing a tab](docs/renew-notice.ko.html) and [compare seller evidence with moving a check](docs/renew-factor.ko.html). Try a [Korean price page](examples/renew-relay/shop.ko.html) using the [offline exporter](pilot/renew-page.ko.md). The demo now also [screens for shipping fees](research/catch-renew-cart.ko.md).

- [Replay missing signals and scheduled checks](docs/renew-fallback.ko.html) for [two retailers](research/catch-renew-fallback.ko.md). Explore [limits on early checks](research/catch-renew-lead.ko.md) and try the offline `reserve` example in the seller kit.
- [Audit paired receipts locally](docs/renew-audit.ko.html) using the [24 lab comparisons](research/catch-renew-relay.ko.md) or a private CSV. Build the [seller and agent demo](pilot/renew-relay.ko.md) with `python3 -B -m optional.catch_renew_relay_kit --write`.
- [Compare shared transfers](docs/renew-cohort.ko.html) including [batched periodic checks](research/catch-renew-cohort.ko.md) and [compact notices](research/catch-renew-ids.ko.md). Test delayed signals on [two new grocery datasets](research/catch-renew-external.ko.md).

- [Compare event timing](docs/renew-prompt.ko.html), [estimate break-even watch counts](docs/renew-cost.ko.html) and [replay the first second after a timer fires](docs/renew-alarm.ko.html). Build a five-file offline kit with `python3 -B -m optional.catch_renew_alarm_kit --write`.
- [Check overdue jobs through expiry](research/catch-renew-overdue.ko.md) and [test durable seller updates after a process interruption](pilot/renew-atomic.ko.md).

- [Restore missing observations](docs/renew-repair.ko.html) from a trusted backup and [compare six notification strategies](research/catch-renew-repair.ko.md). [Source checks](research/catch-renew-ambiguity.ko.md) trace conflicting discounts in the earlier historical replay.
- [Read public prices in isolated OpenClaw sessions](research/catch-renew-openclaw.ko.md) and [measure the cost of durable seller updates](research/catch-renew-journal.ko.md).

- [Reconnect to a price list after a restart](docs/renew-reconnect.ko.html). The [local MCP demo](pilot/renew-reconnect.ko.md) detects revisions to previously accepted records. [Isolated displays](research/catch-renew-reconnect.ko.md) and [subscription gaps](research/catch-renew-reconnect-sdk.ko.md) were tested separately. [Interrupted reservations](pilot/renew-recover.ko.md) can be reviewed after the host stops the previous worker and revokes sending.
- [Compare retained observations across 84,000 windows](research/catch-renew-retention.ko.md) and [update a price list using the previous export](research/catch-renew-step.ko.md). Costs include a separate test of starting Python for every update.

- [Compare six approaches to selecting returning discounts](docs/renew-lookup.ko.html) and [read a seller-selected history over local MCP](pilot/renew-lookup.ko.md). Includes [eight markets](research/catch-renew-lookup.ko.md), [two additional chains](research/catch-renew-chain.ko.md) and [history preparation costs](research/catch-renew-cost.ko.md).

- [Compare five alert strategies by product](docs/renew-display.ko.html). A [restartable local demo](pilot/renew-delivery.ko.md) accepts two example price exports. [Isolated screens](research/catch-renew-delivery.ko.md) cover a changed shipping fee and a second cart. [Retail archives](research/catch-renew-budget.ko.md) test which products to check first.

- [Compare sparse checks with a store history](docs/renew-calendar.ko.html). Export a public price list from aligned CSV snapshots and [apply an agent's private cutoff](pilot/renew-calendar.ko.md). Includes two disjoint price samples, four Serbian retail archives and compressed payload measurements.

- [Check a local price history for renewed discounts](docs/catch-window.ko.html#renew). [CheckEnd](pilot/catch-renew.ko.md) and an optional WooCommerce callback compare a public regular price with a current sale. Includes [scheduled date edits, missed observations and four display policies](research/catch-renew.ko.md).

- [Compare first displays after a restart](docs/catch-window.ko.html#seen). [CheckEnd](pilot/catch-seen.ko.md) adds a private device ledger, an opt-in retry simulation and a separate planner for promotions that began after enrollment. [Screen results](research/catch-seen.ko.md) and [retail replay](research/catch-seen-start.ko.md) distinguish first displays from repeat checks.

- [Rebuild the watch queue after refreshing a cached response](docs/catch-window.ko.html#echo). The [host integration](pilot/catch-echo.ko.md) correlates anonymous Store API reads, checks only local interests and can prioritize unseen terms. Includes [controlled sale starts, actual cache traces and tradeoffs](research/catch-echo.ko.md).

- [Recheck shipping when the price stays the same](docs/catch-window.ko.html#fare). CheckEnd can compare independent guest quotes in small groups, flag expired or changed amounts and suggest two initial checks for interchangeable products under one flat and free shipping policy. Includes an opt-in WooCommerce helper, a [setup guide](pilot/catch-fare.ko.md) and [observed limits](research/catch-fare.ko.md).

- [Keep late arrivals out of an earlier price check](docs/catch-window.ko.html#pool). The offline CheckEnd kit now includes an asyncio reader for approved public WooCommerce groups, private per-agent quote checks and a local demand estimator. [3,184 isolated checks](research/catch-pool.ko.md) include 100 agents sharing ten expiry reads. Sparse groups can increase total requests.

- [Check multiple WooCommerce expiries together](docs/catch-window.ko.html#notice). CheckEnd reads a seller-approved public list, checks a fresh quote and can plan recovery after missed changes. [Two isolated runs](research/catch-notice.ko.md) matched native per-product JSON-LD. At 100 products the list used 2,201 compressed bytes against 75,596 for separate price and offer fragments. Actual customer delivery remains unmeasured.

- [Check an offer again just before display](docs/catch-window.ko.html#closing). Two isolated WooCommerce runs caught three eligible discounts and rejected all three stale totals or deadlines with either precise visible times or native JSON-LD. [CheckEnd](pilot/catch-batch.ko.md) reads saved WooCommerce product markup locally and can divide an approved list across visits. [100-product trials](research/catch-batch-shop.ko.md) report extra store requests separately.

- [Reuse one CheckPlan process per visit](pilot/catch-gap.ko.md). In a [local replay of 100 price checks](research/catch-gap-session.ko.md), the median time ratio was about 65× compared with starting Python for each check. With a shorter deadline 400 of 400 checks passed, up from 126. The replay excludes merchant response time and actual notification delivery.

- [Compare visit schedules when some sales go unannounced](docs/catch-window.ko.html#partial). In a [seven-day replay](research/catch-gap-history.ko.md), visiting each branch on days 2 and 5 caught 339 offers on their first recorded day and 503 overall. Days 2 and 6 caught 161 on the first recorded day and 524 overall. [Try the updated kit](pilot/catch-gap.ko.md).

- [Plan visits for several products](docs/catch-window.ko.html) using the [local scheduling kit](pilot/catch-window.ko.md) and [merchant-approved WooCommerce dates](pilot/catch-window-woo.ko.md). In [82,251 four-product calendars](research/catch-window.ko.md), picking the busiest time first matched the maximum number of products covered. In [public retail notices](research/catch-window-history.ko.md), the first announced start worked just as well because products at each branch shared a start date.

- [Test whether an outdated price list hides a sale](docs/catch-beacon.ko.html) with the [local merchant and agent kit](pilot/catch-beacon.ko.md). In a [replay of 30 measured WooCommerce revisions](research/catch-beacon.ko.md), checking a current revision before filtering matched direct reads. The gain disappeared when the revision number also lagged. Separate tests cover [historical prices](research/catch-beacon-trace.ko.md) and [service worker caching](research/catch-beacon-adoption.ko.md).

- [Check the value of a campaign code before integration](docs/catch-ledger.ko.html). The [merchant worksheet](pilot/catch-ledger.ko.md) prioritizes uncertain records that could change the decision. A [local watch](pilot/catch-ledger-watch.ko.md) records successful displays separately from pending attempts. [Matched experiments](research/catch-ledger.ko.md) include public promotion histories and three isolated notification desktops.

- [Compare HTML and JSON-LD with and without campaign IDs](docs/catch-field.ko.html). [Two local runs](research/catch-field.ko.md) recorded display outcomes under the same checkout limits. The [offline watcher](pilot/catch-field.ko.md) checks for a newer merchant copy before accepting a quote and handles a manual sync arriving before its signal.

- [Recover still-valid offers after missed updates](docs/catch-delta.ko.html). A [local MCP kit](pilot/catch-delta.ko.md) keeps the buyer's last verified copy and discards superseded checkout requests. [Measured requests and replies](research/catch-delta.ko.md), [desktop observations](research/catch-delta-screen.ko.md) and [public retail data](research/catch-delta-panel.ko.md) cover different costs and outcomes.

- [Check a campaign calendar for reused IDs](docs/catch-origin.ko.html) and [subscribe to a public product file over local MCP](research/catch-origin-mcp.ko.md). The [offline kit](pilot/catch-origin.ko.md) keeps merchant decisions separate from buyer state. [Coupon trials](research/catch-origin-woo.ko.md) and [102 retail lists](research/catch-origin-panel.ko.md) test how far one decision can be shared.

- [Replay repeat sales on isolated desktops](docs/catch-bridge.ko.html). A [portable Python ZIP](pilot/catch-bridge.ko.md) pairs a saved Cafe24 response converter with a local watch. [WooCommerce trials](research/catch-bridge-woo.ko.md) and [retail list estimates](research/catch-bridge-cost.ko.md) report incorrect campaign identifiers and lookup costs separately.

- [Compare what a shopping assistant checks first](docs/catch-clock.ko.html). Replay a store CSV offline, compare review limits across [102 retail lists](research/catch-clock.ko.md), and test whether [last-minute changes reach the screen](research/catch-clock-screen.ko.md). Separate [HTTPS](research/catch-clock-wire.ko.md) and [delay](research/catch-clock-wire-delay.ko.md) measurements use public fuel prices.

- [Check whether the same price warrants another alert](docs/catch-share.ko.html). The [offline example](pilot/catch-share.ko.md) restores review history on the device. [Repeated checks](research/catch-share-repeat.ko.md) and [shared HTTPS traffic](research/catch-share.ko.md) are measured separately.

- [Check a recent drop with a rolling high](docs/catch-cross.ko.html). The offline exercise accepts a price history CSV and exports paired HTML, JSON and a JavaScript reader. [Historical comparisons](research/catch-cross.ko.md) separate recovery time, reporting delays, scheduled prices and polling volume from actual delivery.

- [Replay two device-local price limits](docs/catch-span.ko.html) across 22 timed WooCommerce scenarios. [Matched HTML and JSON](research/catch-span.ko.md) expose the same evidence. The standalone exercise includes an offline reader, downloadable observations and a comparison of delayed cart checks.

- [Compare saved Shopify CSVs or Naver product list responses](docs/catch-proof.ko.html) locally. The exercise shows which limits would miss a repeat discount and which original files explain it. [Explore 16 historical comparisons](docs/catch-proof.ko.html#history) of observation time, effective time, previous price and complete changes. [Research and integration notes](research/catch-proof.ko.md) include the incomplete calendar coverage and the difference between review decisions and notifications.

- [Replay a two-second feed outage](docs/catch-detour.ko.html) and compare current and previous delivered prices in a product's HTML and WooCommerce Store API response. The [offline exercise](pilot/catch-detour.ko.md) includes readings from the [local display trials](research/catch-detour.ko.md). Compare [longer outages](research/catch-detour-history.ko.md) and [an alternative summary for private budgets](research/catch-detour-steps.ko.md).

- [Try a missed price signal](docs/catch-signal.ko.html) with an offline [merchant exporter](pilot/catch-signal.ko.md), a [Node.js reader](pilot/catch-signal-node.ko.md) and a [local MCP subscription](pilot/catch-signal-bridge.ko.md). Compare [two one-hour display studies](research/catch-signal.ko.md), [traffic peaks](research/catch-signal-history.ko.md) and [recovery for older clients](research/catch-signal-return.ko.md).

- [Connect independent devices to one merchant over HTTPS](pilot/catch-sync.ko.md) and [try a local replay](docs/catch-scout.ko.html#sync). [The pilot](research/catch-sync.ko.md) counts TLS bytes, interrupted reads, delivery deadlines and the cost of validating a long price history again.

- [Check your merchant export](docs/catch-scout.ko.html#source) and [transfer dated records to a private device](pilot/catch-source.ko.md). [Verify the active cart](pilot/catch-source-cart.ko.md) before deciding whether a delivered price is still valid. [Review the WooCommerce, transfer and historical evidence](research/catch-source.ko.md).

- [Replay a lost price update](docs/catch-scout.ko.html), [run the local guard](pilot/catch-scout.ko.md) and [test OpenClaw recovery](pilot/catch-scout-host.ko.md). [The study](research/catch-scout.ko.md) separates earlier notification, recoverable history and the cost of checking an unchanged file.

- [Subscribe to public price changes from one local device](pilot/catch-wake.ko.md). [Compare 21 store scenarios](docs/catch-wake.ko.html), [test both MCP protocols](pilot/catch-wake-mcp.ko.md) and [review the evidence for selective checks](research/catch-wake.ko.md).

- [Test a five-second display window and download one local app](docs/catch-finish.ko.html). [Publish a public price journal over read-only MCP](pilot/catch-finish-mcp.ko.md) and [verify a fresh cart privately](pilot/catch-finish.ko.md). The [study](research/catch-finish.ko.md) separates simulated delays, isolated screens and historical price records.

- [Compare the timing of a single recheck](docs/catch-ring.ko.html) and [connect a private agent](pilot/catch-ring.ko.md) to public price changes. [The evaluation](research/catch-ring.ko.md) covers short sales, real price histories, restarts, local tool calls and virtual screens.

- [Transfer a public price history](docs/catch-follow.ko.html) between a seller and a returning assistant. The [private watch](pilot/catch-follow.ko.md) can apply up to 168 pages in one transaction. [Matched store and HTTP experiments](research/catch-follow.ko.md) separate timely displays from import cost.

- [Recover changes across an interruption](docs/catch-pages.ko.html) with a local CSV calculator, hourly export and separate SQLite watch. [The experiments](research/catch-pages.ko.md) compare missed observations, real HTTP bodies and headers, compression across updates, and offline card displays.

- [Pending reviews and seller rechecks](docs/catch-carry.ko.html) now have an [offline exercise](pilot/catch-carry.ko.md) with a separate SQLite inbox. [Four monthly replays and two screen trials](research/catch-carry.ko.md) compare review retention, catalogue size and retries after a newer observation. Existing readers retain their original replacement policy.

- [Two private budgets](docs/catch-wire.ko.html) can now read one merchant CSV offline. The [compatibility kit](pilot/catch-wire.ko.md) compares merchant output from Python and JavaScript and agent replies from Python, JavaScript and Go. [Historical replay and timings](research/catch-wire.ko.md) distinguish additional review candidates from faster local processing.

- [An in-app card demo](docs/catch-card.ko.html) lets developers test interrupted builds, repeated requests, dismissal and withdrawal without connecting a store. [Three Chromium runs](research/catch-card.ko.md) check card counts and elapsed time against the same price observations. The [offline kit](pilot/catch.ko.md) includes both display handlers.

- [Catch Inbox](docs/catch-inbox.ko.html#review) compares current and historical prices in HTML and JSON. The [offline kit](pilot/catch.ko.md) can now preview a pending review without consuming it. [Eight screens](research/catch-preview.ko.md) show when a restart still loses the offer. [Historical replay](research/catch-cart.ko.md) separates extra checkout requests from delivery outcomes.

- [Catch Inbox](docs/catch-inbox.ko.html) saves a pending review with the observed price. A WooCommerce experiment tested receiver exits after commit on [eight virtual displays](research/catch-handoff.ko.md). The [store CSV comparison](docs/catch-store.ko.html#factor) shows where a short history can lose valid opportunities.

- [Catch](pilot/catch.ko.md) now compares two delivery paths to one private watch. The store CSV shows which items each path recovered and how soon. The offline `timing` command checks whether a schedule selected on earlier receipts exceeds its attempt budget later. [Retail replay](research/catch-paths.ko.md) and [measured mobile uploads](research/catch-budget.ko.md) use separate data.

- Added [a local reminder to refresh a missed product](pilot/lantern-latch-pulse-gap-window-resume.ko.md) and a private weekly audit to the Resume kit. [Compare four store responses](docs/lantern-latch-pulse-gap-window-recheck.ko.html) with two historical Marketplace panels and an [offline replay of 4,000 local watches](research/lantern-latch-pulse-gap-window-recheck.ko.md).

- Added [two authorized screens on a single watch](docs/lantern-latch-pulse-gap-window-pair.ko.html) and seller-side release grouping in the Resume kit. [Replayed current prices and price histories](research/lantern-latch-pulse-gap-window-pair.ko.md) across multiple outage schedules and measured isolated virtual displays. The [follow-up comparison](docs/lantern-latch-pulse-gap-window-pair.ko.html#refresh) counts hourly selective delivery and refreshing only missed items. Sharing the same outage or paying for screen-status traffic can erase the benefit.

- Added [restartable private watches](pilot/lantern-latch-pulse-gap-window-resume.ko.md), [an offline reconnection comparison](docs/lantern-latch-pulse-gap-window-topics.ko.html#resume) and [separate virtual display and public price experiments](research/lantern-latch-pulse-gap-window-resume.ko.md). A committed attempt survives process failure and may lose a card. The host still verifies consent and the latest shop response.

- Added the [offline group calculator](docs/lantern-latch-pulse-gap-window-topics.ko.html) with a [three-role ZIP lab](pilot/lantern-latch-pulse-gap-window-topics.ko.md). [Measured comparisons](research/lantern-latch-pulse-gap-window-topics.ko.md) include shared HTTP responses, conditional forwarding, price histories for two fuels, and observed retail interest.

- Added [a local merchant price timing lab](docs/lantern-latch-pulse-gap-window.ko.html) and [a standalone ZIP walkthrough](pilot/lantern-latch-pulse-gap-window.ko.md). Compare queued price edits with observed screen times and test when a public price needs a fresh read. [Trials and limits](research/lantern-latch-pulse-gap-window.ko.md) separate simulated operation counts from screen observations.

- Added [a local screen audit](docs/lantern-latch-pulse-gap-display.ko.html) and a downloadable [CSV comparison kit](pilot/lantern-latch-pulse-gap-display.ko.md). OfferWatch-Display counts confirmed displays, failures and incomplete evidence for the same price changes. [Controlled trials and timing limits](research/lantern-latch-pulse-gap-display.ko.md) cover missing history, duplicates, display duration and late rechecks.

- Added [a shared public discount range and local budget check](docs/lantern-latch-pulse-gap-band.ko.html). OfferWatch-Band can publish one file for multiple local budgets, flag incomplete coverage and replay the full ledger. [Read the comparison of publication costs, timing and missed offers](research/lantern-latch-pulse-gap-band.ko.md).

- Added [a private 35-day replay report](docs/lantern-latch-pulse-gap-fit.ko.html). The Gap kit's `fit` and `fit-demo` commands can emit an offline HTML report, detailed JSON or a brief result for a local agent. [Compare immediate delivery and different weekly limits](docs/lantern-latch-pulse-gap.ko.html#scope). [Retail observations, coverage gaps and measured HTTP traffic](research/lantern-latch-pulse-gap-fit.ko.md).

- Added [a local timing and seller batching comparison](docs/lantern-latch-pulse-gap.ko.html#signals). Run `OfferWatch-Gap.pyz compare-demo` or replay a private 35-day journal with `compare`. The `hours` command suggests a local clock. [Eight years of price evidence, retail observation gaps and matched WooCommerce screens](research/lantern-latch-pulse-gap-rhythm.ko.md).

- Added `OfferWatch-Gap.pyz sync-demo`, `seal`, `sync` and `cursor`. A single seller file supports late enrollment, resuming from a verified byte position and retrying after a restart. [Compare polling intervals](docs/lantern-latch-pulse-gap.ko.html#poll) and [inspect results on a separate year, HTTP traffic and isolated screens](research/lantern-latch-pulse-gap-board.ko.md).

- Added `OfferWatch-Gap.pyz events` for sellers with dated price changes between two exports. [Try missing rows](docs/lantern-latch-pulse-gap.ko.html#journal), [compare when a watch should check](docs/lantern-latch-pulse-gap.ko.html#early) and [inspect WooCommerce callbacks and screen results](research/lantern-latch-pulse-gap-events.ko.md).

- Added [a price return lab](docs/lantern-latch-pulse-gap.ko.html) and [a local watch that survives restarts](pilot/lantern-latch-pulse-gap.ko.md). Sellers can merge consecutive summaries without collecting budgets. [Observed prices, screen checks and limits](research/lantern-latch-pulse-gap.ko.md).

- Added [an offline second-path trial](docs/lantern-latch-pulse-spare.ko.html) and [a portable replay for 25 store exports](pilot/lantern-latch-pulse-spare.ko.md). [Compare HTML and structured prices on matched displays, missing updates, duplicate alerts and the cost of extra checks](research/lantern-latch-pulse-spare.ko.md).

- Added [missed-update replay for store files](docs/lantern-latch-pulse-tail.ko.html) and an [offline seller and agent handoff](pilot/lantern-latch-pulse-tail.ko.md). [Review the first and renewed deadlines, bounded history and irregular return results](research/lantern-latch-pulse-tail.ko.md).

- Added an [offline price signal comparison](docs/lantern-latch-pulse-pace.ko.html) and [a standalone replay tool](pilot/lantern-latch-pulse-pace.ko.md). [See how exact prices, timing and lost updates affected local WooCommerce displays and public price replays](research/lantern-latch-pulse-pace.ko.md).

- Added a [local history sizing tool](docs/lantern-latch-pulse-pool.ko.html) and [a standalone publisher and private reader](pilot/lantern-latch-pulse-pool.ko.md). [Review the matched WooCommerce screens, public price histories and limits of early estimates](research/lantern-latch-pulse-pool.ko.md).

- Added a [manual, single-use local check](pilot/lantern-latch-pulse-review.ko.md) with the same per-query approval as the assistant. [Compare the proposal filters and the cost of a delay](docs/lantern-latch-pulse-assistant.ko.html#intent) and [inspect 360 new synthetic requests](research/lantern-latch-pulse-intent.ko.md).

- Updated the [MCP server to 0.2.0](pilot/lantern-latch-pulse-assistant.ko.md). Replace the ZIP and restart the client. A single check now requires a fresh confirmation within 30 seconds. [Compare the effect of approval choices](docs/lantern-latch-pulse-assistant.ko.html#approval) and [inspect consent, interruption and timeout trials](research/lantern-latch-pulse-confirm.ko.md).

- Added a [read-only MCP adapter](pilot/lantern-latch-pulse-assistant.ko.md) and a direct local check for a single saved watch. [Compare tool selection](docs/lantern-latch-pulse-assistant.ko.html#results) and [review the isolated SDK, Codex and local model trials](research/lantern-latch-pulse-assistant.ko.md).

- Added private watch routing and one delayed retry for unread price crossings in the [Changes ZIP](pilot/lantern-latch-pulse.ko.md). [Compare outage patterns](docs/lantern-latch-pulse-wake.ko.html#relay) and [check the two screen measurements, retail replays and cost controls](research/lantern-latch-pulse-relay.ko.md).

- Added [per-product watches and local wake signals](pilot/lantern-latch-pulse.ko.md) to the Changes ZIP. [Compare on-time displays and missed opportunities](docs/lantern-latch-pulse-wake.ko.html) and [inspect separate recovery and timing trials](research/lantern-latch-pulse-wake.ko.md).

- Added a [local WooCommerce reader, persistent watch and historical file audit](pilot/lantern-latch-pulse.ko.md). [Compare bounded histories](docs/lantern-latch-pulse.ko.html#local) or [review the 40-read trial and historical price comparisons](research/lantern-latch-pulse-woo.ko.md).

- Added per-item sale deadlines, an offline `time-demo` and a seller `ends` command. [Compare 18 isolated WooCommerce scenarios](docs/lantern-latch-pulse.ko.html#timing) and [review the separate expiry study](research/lantern-latch-pulse-time.ko.md).

- Added [17 WooCommerce scenarios with measured virtual displays](docs/lantern-latch-pulse.ko.html#screen), per-item cart checks and on-demand pages in the local kit. [Compared current and historical prices](research/lantern-latch-pulse-screen.ko.md) and estimated how many candidates fit on one screen.

- Added a [downloadable multi-product kit](docs/lantern-latch-pulse.ko.html) for dated catalogs, local recovery and conditional snapshots. [Compared HTTP transfers](research/lantern-latch-pulse.ko.md) with grouped current prices and replayed outages on seller and registration-day cohorts.

- Added an [offline price and alert comparison](docs/lantern-latch-receipt.ko.html) and a local Python handoff experiment. [Measured separate caller and renderer exits](research/lantern-latch-receipt.ko.md) in an isolated WooCommerce lab and replayed publication schedules, dropped signals and duplicate requests on historical listings.

- Added a [durable single-product watch](research/lantern-latch-return.ko.md) to the existing ZIP and offline page. Tested four combinations of format and price history on separate restarted devices in a local WooCommerce lab and compared reconnection policies on historical fuel prices.

- Added a [single-file Korean feed comparison](docs/lantern-latch-feed.ko.html) with offline CSV and TSV import, an executable ZIP, per-product checks and private watch lists. [Recorded cart checks and scale trials](research/lantern-latch-feed.ko.md) cover missed observations, held prices and batch cost. The previous front pages remain in [English](RESEARCH.md) and [Korean](RESEARCH.ko.md).

- Extended the [offline price watch](pilot/lantern-latch.ko.md) with a shared regional history, a private check for missed discounts and [paired live store and HTTP recovery trials](research/lantern-latch-recovery.ko.md). Measured [shop-level batching](research/lantern-latch-batch.ko.md) and [correlated missing replies](research/lantern-latch-link.ko.md) using separate public datasets.

- Added a [queued price exercise](docs/lantern-latch.ko.html), [seller history check and one-time local release](pilot/lantern-latch.ko.md) and [on-screen cancellation trials](research/lantern-latch.ko.md). Compared current totals with interval maxima in [paired formats](research/lantern-latch-replay.ko.md) and [historical observations](research/lantern-latch-panel.ko.md).

- Added a [shipping zone calculator](docs/lantern-sprint.ko.html) and [offline log reader](pilot/lantern-sprint.ko.md). [Tested repeated address changes in one local guest cart](research/lantern-sprint.ko.md) against fresh WooCommerce quotes, including a concurrent price change. [Estimated when grouping different products could help](research/lantern-sprint-panel.ko.md).

- Added an [offline loss simulator](docs/lantern-flash.ko.html) and [persistent local inbox](pilot/lantern-flash.ko.md). Tested [regional price changes, delivery retries and OpenClaw tool lifetimes](research/lantern-flash.ko.md) and replayed [public PriceCatcher histories](research/lantern-flash-panel.ko.md).

- Added [local shipping rules for WooCommerce Tag 0.5.0](pilot/lantern-route.ko.md). A private watch can [compare delivery prices before and after an area change](docs/lantern-route.ko.html). Checked [25 shop states](research/lantern-route.ko.md) and [regional variation in historical freight](research/lantern-route-panel.ko.md).

- Added [automatic opt-in guest price checks](pilot/lantern-guest.ko.md) for a single synthetic domestic delivery profile. Timed [100 simultaneous watches](research/lantern-guest.ko.md), checked how much information to put in HTML or JSON and built a [historical cost calculator](docs/lantern-guest.ko.html).

- Added [Tag 0.4.0 for a single local WooCommerce item](pilot/lantern-tap.ko.md). Product and shipping changes wake a guest publisher. A separate opt-in SQLite watch processes price decreases. Compared [alert displays, costs and restart recovery](research/lantern-tap.ko.md), [whole-store subscriptions](research/lantern-tap-panel.ko.md), [short delays](research/lantern-tap-delay.ko.md) and [fixed discount choices](research/lantern-tap-filter.ko.md).

- Added an [opt-in WooCommerce price and shipping history and a persistent private watch](pilot/lantern-peak.ko.md). Tested [returning discounts](research/lantern-peak.ko.md), [missing seller updates](research/lantern-peak-controls.ko.md), [WooCommerce triggers](research/lantern-peak-hooks.ko.md) and [history size](research/lantern-peak-limits.ko.md). Tag 0.3.1 keeps WooCommerce link previews off eligible compact cards and preserves them on normal pages.

- Added [Tag 0.2 for local WooCommerce shops and an offline SQLite watch](pilot/lantern-bell.ko.md). Compared [repeated offers with native Store API cart checks](research/lantern-bell.ko.md) in two timed lab runs. Added [origin query counts](research/lantern-bell-origin.ko.md), [tracker cache behavior](research/lantern-bell-cache.ko.md), [transport measurements](research/lantern-bell-wire.ko.md), [historical request models](research/lantern-bell-panel.ko.md) and [recovery experiments](research/lantern-bell-witness.ko.md).

- Added a [local WooCommerce shipping display and compact HTML view](pilot/lantern-tag.ko.md). Paired them with an [offline reader and six alert methods](research/lantern-tag.ko.md), [cache trials](research/lantern-tag-cache.ko.md) and [historical shipping and price comparisons](research/lantern-tag-panel.ko.md).

- Added a [shipping display and PriceBuddy settings exercise](docs/lantern-terms.ko.html). Measured [six ways to check delivery costs](research/lantern-terms.ko.md) in a disposable shop. [Rechecked 1,044 changes](research/lantern-terms-panel.ko.md) at the item level and added 13 public snapshots. None of these 1,044 observations established a change to the selected item’s eligibility fields or dates.

- Added an [offline recovery comparison](docs/lantern-catchup.ko.html) and [local CSV and SQLite exercise](pilot/lantern-catchup.ko.md). Tested missed updates, incomplete seller records and process exits during two [WooCommerce and PriceBuddy runs](research/lantern-catchup.ko.md). Added 18 public snapshots and 252 local cache observations.

- Added a [page transition simulator](docs/lantern-folio.ko.html) and a [local seller export and agent reader](pilot/lantern-folio.ko.md). Compared six ways to read 180 concurrent discounts on [WooCommerce and PriceBuddy](research/lantern-folio.ko.md) and checked 65 public snapshots across four retail chains.

- Added an [offline comparison of 312 watches](docs/lantern-rollcall.ko.html), a [WooCommerce sale list reader and merchant CSV exercise](pilot/lantern-rollcall.ko.md), and [timed verification of 191 desktop displays](research/lantern-rollcall.ko.md). Replayed five additional promotion snapshots and compared the cost of shared and individual subscriptions.

- Added an [offline CSV to iCalendar and HTML converter](docs/lantern-chime.ko.html), a [persistent revision example](pilot/lantern-chime.ko.md), and [27 paired store and price tracker trials](research/lantern-chime.ko.md). Checked out-of-order updates, cancellations and gaps in 17 public promotion snapshots.

- Compared sale edits, actual start signals and scheduled checks across [168 local watch windows](research/lantern-knock.ko.md). Added an [offline inspection tool](docs/lantern-knock.ko.html), a [SQLite example and paired alert audit](pilot/lantern-knock.ko.md), merchant history replays and burst tests.

- Added an [offline seller and agent exercise](pilot/lantern-forecast.ko.md) for publishing a check time separately from the current price. Compared [timely displays before and after schedule changes](research/lantern-forecast.ko.md), [premature PriceBuddy alerts](research/lantern-forecast-alarm.ko.md) and [real merchant notices](research/lantern-forecast-history.ko.md).

- Added [PriceBuddy recurrence experiments](research/lantern-bridge.ko.md), [variant matching tests](research/lantern-bridge-variant.ko.md) and a [paired price history replay](research/lantern-bridge-history.ko.md). The [offline workbook](docs/lantern-bridge.ko.html) and [starter kit](pilot/lantern-bridge.ko.md) cover merchant options, a saved product response and repeat checks.

- Added a [local price watch adapter](pilot/lantern-circle.ko.md) and a [paired display audit](pilot/lantern-circle-audit.ko.md). Compare [private checks and on-time displays](research/lantern-circle.ko.md), [peak demand](research/lantern-circle-history.ko.md) and [candidate lookup times](research/lantern-circle-scale.ko.md).

- Added a [merchant export check](pilot/lantern-sparse.ko.md) and [offline comparison](docs/lantern-sparse.ko.html) for public change lists. Tested [coupon omissions](research/lantern-sparse.ko.md), [traffic on both sides of a cache](research/lantern-sparse-wire.ko.md) and [recovery on delayed price histories](research/lantern-sparse-history.ko.md).

- Added an [offline recovery exercise](docs/lantern-persist.ko.html) and [local seller and agent kit](pilot/lantern-persist.ko.md). Compared [process exits and cart checks](research/lantern-persist.ko.md), [queue limits](research/lantern-persist-broker.ko.md), [single-campaign traffic](research/lantern-persist-burst.ko.md) and [missed withdrawals](research/lantern-persist-seller.ko.md).

- Added an [offline merchant and agent workbook](docs/lantern-rescue.ko.html), [approved coupon schedule checks](pilot/lantern-rescue-merchant.ko.md) and [timed recovery experiments](research/lantern-rescue.ko.md). Tested [quantity notices](research/lantern-rescue-history.ko.md), [later months](research/lantern-rescue-transfer.ko.md) and [timing error](research/lantern-rescue-scale.ko.md).

- Added an [offline coupon timing exercise](docs/lantern-flare.ko.html), a [small agent replay](pilot/lantern-flare.ko.md) and a [native WooCommerce webhook comparison](research/lantern-flare.ko.md). Tested [signal loss](research/lantern-flare-history.ko.md) and [batched price checks](research/lantern-flare-scale.ko.md) on six historical files.
- Added a [guest cart handoff exercise](docs/lantern-porch.ko.html) and a [local agent check](pilot/lantern-porch.ko.md). [Compared two offer formats on a WooCommerce checkout block](research/lantern-porch.ko.md) and [measured unit price changes](research/lantern-porch-history.ko.md) in six historical files.
- Added an [offline checkout exercise](docs/lantern-desk.ko.html) and [tested how a store can refresh a guest estimate](research/lantern-desk.ko.md). Checked [one set across 100 carts](research/lantern-desk-crowd.ko.md) and [estimated how often prior interest coincides](research/lantern-desk-history.ko.md).
- Added a [cart-specific discount exercise](docs/lantern-pledge.ko.html) and [measured the effect of keeping the third unit discounted](research/lantern-pledge.ko.md) in a private store. Compared [when people returned](research/lantern-pledge-history.ko.md) and [the cost of commitments](research/lantern-pledge-budget.ko.md).
- Added an [offline cost calculator](docs/lantern-wave.ko.html) and [a local example](pilot/lantern-wave.ko.md) that combines pending reads of an approved public page. [Measured 100 independent grants](research/lantern-wave.ko.md) with private carts and tested changes within one second.
- Added a [saved coupon notice checker](docs/lantern-limit.ko.html), [seller readback and agent examples](pilot/lantern-limit.ko.md). [Compared current and outdated quantity limits](research/lantern-limit.ko.md) with six methods on a local store.
- Added [local ranking and replay for mixed baskets](pilot/lantern-blend.ko.md). [Tested discount limits](research/lantern-blend.ko.md) in 19 store scenarios and [measured requests](research/lantern-blend-scale.ko.md) for 380 combinations.
- Added [two scheduled returns](pilot/lantern-turn.ko.md) for a previously approved coupon. [Compared](research/lantern-turn.ko.md) automatic and manual updates, an unchanged notice and a reader that only detects newly eligible products.

- Added a [mixed basket demo](docs/lantern-duet.ko.html) and [agent exercise](pilot/lantern-duet.ko.md). [Measured](research/lantern-duet.ko.md) which combinations receive a timely alert when a merchant publishes mixing rules and limits on discounted units.

- Added a [shipping threshold demo](docs/lantern-tide.ko.html) and [one-cart comparison](pilot/lantern-tide.ko.md). [Measured](research/lantern-tide.ko.md) how the free shipping rule changes the first qualifying offer and when the agent must hold an alert.

- Added [one alert per ranked request](pilot/lantern-flock.ko.md) with a durable cart allowance. [Compare](docs/lantern-flock.ko.html) when merchant price guarantees can help. [Measured](research/lantern-flock.ko.md) simultaneous eligibility, separate guest carts and pre-expiry displays on three isolated stores.

- Added a [coupon overlap demo](docs/lantern-islands.ko.html), a [local WooCommerce plugin and agent reader](pilot/lantern-islands.ko.md) that keep unrelated watches running. [Measured](research/lantern-islands.ko.md) which alerts reached the screen before expiry and how long it took to verify a new discount among 100 watches.

- Added a [returning agent demo](docs/lantern-return.ko.html), a local-only WooCommerce Pages API renderer and [one guest lookup per group of due watches](pilot/lantern-return.ko.md). Measured [cart verification and pre-expiry displays](research/lantern-return.ko.md) and [simulated index updates](research/lantern-return-wire.ko.md).

- Added [WordPress coupon authoring](docs/lantern-board.ko.html), [multi-offer checks](docs/lantern-board-digest.ko.html) and [an offline SQLite watch](pilot/lantern-board.ko.md). Compared [publishing a list against editing individual products](research/lantern-board.ko.md) and replayed [promotion changes from two chains](research/lantern-board-history.ko.md).

- Added a [store and agent exercise](docs/lantern-window.ko.html), [browser reader](tools/lantern_window.js) and [measurements of bulk updates and moving page boundaries](research/lantern-window.ko.md). Reconstructed public promotion updates from two chains for noncommercial research.

- Measured [WooCommerce publication through display](research/lantern-channel.ko.md) with new Korean copy, three shop time zones and a stronger plain HTML baseline. Added a [saved watch example](pilot/lantern-channel.ko.md) and [interactive timing exercise](docs/coupon.ko.html#channel).

- Compared [newly issued coupon discovery](research/lantern-bulletin.ko.md) from matching visible copy under two time limits and tested WordPress storage. Added a [merchant exercise](docs/coupon.ko.html) and [offline host check](pilot/lantern-bulletin.ko.md).

- Added a [WooCommerce coupon exercise](docs/cart.ko.html), [local reader](pilot/lantern-cart.ko.md) and [isolated trials of cart reuse](research/lantern-cart-data.ko.md) with separate checks for shipping, discount validity and stored sessions.

- Measured [WooCommerce coupon edits, usage changes and timed holds](research/lantern-check.ko.md) across two isolated stores. Added a [one-shot public check](pilot/lantern-check.ko.md) and an [offline replay](docs/refresh.ko.html#check).

- Compared [ordinary product notices, structured coupon signals and a second look](research/lantern-refresh.ko.md) in disposable WooCommerce stores. Added an [interactive delivery replay](docs/refresh.ko.html) and [offline decision example](pilot/lantern-refresh.ko.md).

- Tested [tool discovery in three languages](research/lantern-discovery.ko.md), added an [offline MCP exercise](pilot/lantern-discovery.ko.md) and compared simultaneous public reads after a restart across [three group sizes](docs/lantern.ko.html#binding).

- Added [optional coupon timing signals](pilot/lantern-timing.ko.md), a [restart exercise](pilot/lantern-clock.ko.md) and [interactive comparison](docs/lantern.ko.html). Compared [short promotions, temporary holds and early alerts](research/lantern-timing.ko.md) with an analysis of [historical price changes](research/lantern-wait.ko.md).

- Added a [local WooCommerce coupon plugin and agent example](pilot/lantern.ko.md). Compared [customer checks, shared reads and two verification schedules](research/lantern.ko.md) and reviewed [quantity conditions](research/lantern-history.ko.md).

- Compared [HTML and JSON with and without eligible products](research/roster.ko.md). Added an [offline merchant and agent example](pilot/roster.ko.md), a second reader in Python and a [mapper audit](research/roster-native.ko.md).

- Added [coupon eligibility and final selection](research/recheck-rank.ko.md) to Bookmark with an opt-in local WooCommerce plugin. Compared [historical switches](research/recheck-history.ko.md), [promotion changes](research/recheck-coupon.ko.md) and [request counts](research/recheck-scale.ko.md).

- Extended [Bookmark](pilot/bookmark-start.ko.md) with two local WooCommerce plugins and a one-cart coupon example. Compared [timed lowest-total selection](research/allowance.ko.md), [shipping exceptions](research/allowance-edge.ko.md), and [price histories](research/allowance-history.ko.md).

- Added [Bookmark](pilot/bookmark-start.ko.md), an offline active-tab extension and Store API reader. Tested [saved identities](research/bookmark.ko.md), [popup downloads](research/bookmark-popup.ko.md), [option changes](research/bookmark-variants.ko.md) and [archived offers](research/bookmark-history.ko.md).

- Added [Doorway](pilot/doorway-start.ko.md), a persistent local watch experiment with an optional WooCommerce capability link. Measured [post-visit display](research/doorway.ko.md), replayed [electronics](research/doorway-transfer.ko.md) and [cosmetics](research/doorway-demand.ko.md), and compared [private quote budgets](research/doorway-burst.ko.md).

- Added [Signpost](pilot/signpost-start.ko.md), an offline first-visit exercise and local WooCommerce companion. Compared [ordinary product pages, UCP and two grouped reads](research/signpost.ko.md), [placement dates](research/signpost-demand.ko.md) and [first-visit costs](research/signpost-transfer.ko.md).

- Added a [campaign cost calculator and cart comparison guide](pilot/booth-start.ko.md), a local SQLite receipt example and [timed WooCommerce callback trials](research/booth.ko.md). Compared [callbacks that time out](research/booth-timeout.ko.md) with [alternative change feeds](research/booth-demand.ko.md).

- Added [Sieve](pilot/sieve-start.ko.md), an offline merchant calculator for selective single-item quotes. Replayed [two timed stores](research/sieve.ko.md), [cosmetics](research/sieve-demand.ko.md) and [electronics](research/sieve-transfer.ko.md), and checked the [limits of fee reuse](research/sieve-fault.ko.md).

- Added a [single-item watch workshop](pilot/stow-start.ko.md), [offline UCP lookup example](pilot/stow-lookup.ko.md) and [WooCommerce trials](research/stow.ko.md) covering grouped requests, quote validity, receipt loss and the cost of merchant preparation.

- Added an [offline exercise for interrupted watches](pilot/rebound-start.ko.md), [timed SQLite restart experiments](research/rebound.ko.md), and price history replays covering [extended outages](research/rebound-history.ko.md) and [late registration](research/rebound-late.ko.md). Tested [discount-only publication](research/rebound-anchor.ko.md) against [a one-cent drop](research/rebound-cent.ko.md) and [fixed discount choices](research/rebound-menu.ko.md).

- Added a [merchant exception audit](pilot/basis-audit.ko.md), [local measurements including seller preparation](research/basis.ko.md) and an [interactive model for delivery loss and acknowledgements](docs/gauge.ko.html#delivery).

- Added a [merchant cart audit](pilot/gauge-start.ko.md), an offline CSV replay and [paired tests of total-price notices](research/gauge.ko.md) at neighboring budgets.

- Added [independent single-product cart checks in one request](pilot/tray.ko.md), a smaller first batch and an [offline replay of two local Chromium runs](docs/tray-display.ko.html).

- Added [grouped cart checks](pilot/refill.ko.md) with per-product budgets, an offline comparison and a [study of delivery after a failed check](research/refill.ko.md).

- Added an opt-in [loopback event stream and agent](pilot/rejoin.ko.md) for merchant observations, a Korean reconnection demo and [experiments with extended absences](research/rejoin.ko.md).

- Added a [local WooCommerce shipping reader](pilot/meter.ko.md), SQLite resume and an exact-total reader for personal agents. [Measurements](research/meter.ko.md) include an equal-information HTML control and one missed opportunity.

- Added a [WooCommerce setup screen](docs/aisle.ko.html#bounds) and a local seller reader with a persistent price history. [Experiments](research/bounds.ko.md) compare unknown shipping, threshold ranges, private cart budgets and price-only alerts.

- Added an [offline shipping and price demo](docs/aisle.ko.html#frontier), an agent with local spending limits, and seller feeds for different enrollment dates. [Evidence and reproducible controls](research/frontier.ko.md) cover missed notifications, delayed enrollment and matched HTML.

- Added a [mixed feed review](docs/aisle.ko.html#mixed), a portable Python timer with cross-runtime recovery, and two optional policies for delayed sales. [Evidence](research/mixed.ko.md) includes an HTML control with the same dates and cases where the scheduled check lost.

- Added an [appointment comparison](docs/aisle.ko.html#meet), a portable sale and shipping calendar, a locally budgeted timer, a first-drop publishing option and a preflight check for group size. [Measurements and limitations](research/meet.ko.md) include two isolated campaigns.

- Added an [offline price change exercise](docs/aisle.ko.html#carry) for missed messages, changes to delivery charges, time-limited prices and a checkpointed agent. [Trials](research/carry.ko.md) compare first displays, recovery and cost.

- Added a [shared lookup planner](docs/aisle.ko.html#when), schedule export from merchant files, a resumable local timer and [equal-budget comparisons](research/when.ko.md) with real guest carts, historical data and delayed promotions. [Schedule corrections](research/mend.ko.md) now support explicit withdrawals, capped updates and restoring the remaining allowance after restart.

- Added [an offline, single-CSV Shopify exporter](docs/aisle.ko.html), a local reader, and [two cart and screen runs](research/aisle.ko.md) comparing complete and partial price lists. Agents retire pending quotes when a verified replacement edition changes the meaning of a SKU.

- Added [a shipping-only retry exercise](docs/twin.ko.html#since), durable comparison state for unresolved carts and a single gzip file suitable for partial requests. [Paired display tests and measured transfer costs](research/since.ko.md) cover missing responses, stock returns and servers that ignore ranges.

- Added a [three-file Shopify exercise](docs/twin.ko.html#pricewindow) and a local watch that checks a still-valid lower price after a missed update. [Matched displays and price histories](research/pricewindow.ko.md) separate a missed check from an expired opportunity.

- Added a [wake-time comparison](docs/twin.ko.html#clearwin), a merchant file-size audit and [a restart trial](research/clearwin.ko.md). The agent can check a proven winner while an approved full list is delayed.

- Added [local shipping and coupon selection](docs/twin.ko.html#splitfare), an optional approved full list for missing offers and [matched cart and display checks](research/splitfare.ko.md). A seller can also group public product files for shared caches.

- Added an [interactive coupon timeline](docs/twin.ko.html#relaytime), a public schedule with an optional second choice, and [expiry tests](research/relaytime.ko.md). A local agent can restore its request, ignore one unusable offer, and verify a pair of totals before closing the request.

- Added an [offline fixed coupon audit](docs/twin.ko.html#voucher), a separate opt-in agent for unchanged prices and paired quotes, and [cart, screen and catalog tests](research/voucher.ko.md). The seller can check for new shipping losses on other products before changing a threshold.

- Added a [shop-side delivery worksheet](docs/twin.ko.html#seller) and a local agent that rechecks a watch when shipping rules change. [Experiments](research/postage.ko.md) separate the effect of new information from its format and cost.

- Added [local total limits](docs/twin.ko.html#personal) for specific requested options and fresh cart checks in the [agent demo](pilot/twin.ko.md). [Shipping experiments](research/patience.ko.md) cover fee changes, lost opportunities and the cost of checking sooner. The demo never sends an alert or places an order.

- Linked [sale deadlines](docs/twin.ko.html#deadlines) to exact price changes and added restartable first-drop and deadline policies. [Screen experiments](research/windowcap-display.ko.md) test accurate and misleading dates against checkout responses. [Other months](research/windowcap-transfer.ko.md) test ordering without schedules.

- Added a [Shopify CSV comparison](docs/twin.ko.html) and [checkpointed local watch exercise](pilot/twin.ko.md). [Replays](research/twin.ko.md) separate first-day price detection, recovery before a rebound, data transfer and final cart checks.

- Added [post-cart checks](docs/swift.ko.html#beacon) to the Swift comparison. [Three display trials](research/beacon.ko.md) cover missed price changes, stale counters, shipping and withdrawal. [Historical replays](research/beacon-history.ko.md) count the overhead of detecting a lost update.

- Linked a disposable WooCommerce store to an isolated OpenClaw scheduler and six desktop sessions. Added a [timing comparison](docs/wire.ko.html), a [staging-only observer](pilot/wire.ko.md) and a [replay of missed price updates](research/wirehistory.ko.md). Added a [cart request comparison](docs/swift.ko.html) and [offline Swift exercise](pilot/swift.ko.md) covering [14 local cases](research/swift.ko.md), including 12 eligible sales and two controls.

- Added a [native WooCommerce webhook exercise](docs/nativewatch.ko.html), [queue and failed delivery trials](research/nativewatch.ko.md) and [an OpenClaw restart exercise](research/nativehost.ko.md). Merchant webhook bodies stay inside the local trial.

- Added a [replay of automatic schedule updates](docs/shift.ko.html) and an [offline agent and local WooCommerce trial](pilot/shift.ko.md). [Paired timing tests](research/shift.ko.md) cover new listings, edits, restarts and a delayed start signal.

- Added [four first-use paths](docs/launch.ko.html), local merchant file checks, an [offline agent kit](pilot/launch.ko.md) and a one-time opt-in for a corrected schedule. [Controlled measurements](research/launch.ko.md) compare HTML and JSON, including missed updates. The price-history replay separates HTTP savings from early detection and actual displays.

- Added the [Settle comparison](docs/settle.ko.html), a [local WooCommerce and device exercise](pilot/settle.ko.md) and [separate deadline and startup checks](pilot/settle-device.ko.md). The paired display study includes an HTML control, a fixed wait and new device deadlines.
- Added [Notice](pilot/notice.ko.md), a local fee edit example and a [paired display and subscription calculator](docs/notice.ko.html). Includes delayed, missing, reordered and withdrawn notifications with separate [evidence from a merchant](research/notice-woo.ko.md).
- Added a [local notification handshake](pilot/handoff.ko.md), [measured display comparisons](docs/handoff.ko.html), a stand-alone demo and [evidence checks](research/handoff.ko.md). A price change after the last read can still invalidate an alert.
- Added a [finite-stock exercise](docs/scarcity.ko.html), an offline SQLite rehearsal and [independent guest cart checks](research/scarcity-woo.ko.md). The alert limit requires a separate opt-in and does not reserve inventory.
- Added an opt-in packing panel and a [request and response comparison](research/select.ko.md). Bundled the missing Sprint PHP dependency in Bouquet and Packing. An unknown fee for an active public offer now withholds the comparison. [Sharing analysis](research/select-scale.ko.md) includes stronger baselines and a period split.
- Added [Packing](pilot/packing.ko.md) for single-item guest fees and an optional second cart when a higher choice becomes eligible. Compare [117 displays](docs/next.ko.html#packing) and [the cost to existing clients](research/packing.ko.md).
- Added [Bouquet](pilot/bouquet.ko.md) for a ranked set of substitutes, a shared product read and separately authorized guest carts. [Build a watch offline](docs/next.ko.html#bouquet) and [compare 99 local displays](research/bouquet.ko.md).
- Added [Evening](pilot/evening.ko.md), explicit permission to move a check earlier, signed deadline changes and a [single optional product read](pilot/evening-refresh.ko.md). Compare [screen outcomes](docs/next.ko.html#evening) and [timing tradeoffs](research/evening.ko.md).
- Added [Retime](pilot/retime.ko.md), an opt-in correction to the next scheduled check using native WooCommerce Action webhook signatures. [Compare twelve schedules](docs/next.ko.html#retime) and [review the evidence and limitations](research/retime.ko.md).

- Added [Agenda](pilot/agenda.ko.md), an opt-in trial for scheduled discounts. [Compare seven agents](docs/next.ko.html#agenda) and [review the seller, price history and browser measurements](research/agenda.ko.md).

- Added [Ledger](pilot/ledger.ko.md) for opt-in first-sale watches after an offline interval. [Compare three requests](docs/next.ko.html#ledger) and [review the price, cart and messaging experiments](research/ledger.ko.md).

- Added [Next](pilot/next.ko.md) to defer guest requests for a newly opened sale. The [interactive trial](docs/next.ko.html) covers missed regular prices, date corrections, first-check budgets and withdrawal times. See the [scope and evidence](research/next.ko.md).
- Added [Cutoff](pilot/cutoff.ko.md), an opt-in local trial for end times, distinct sales and cancellation. [Compare exact displays and withdrawal delays](docs/stream.ko.html#cutoff) and [review the findings](research/cutoff.ko.md).
- Added [Sprint](pilot/sprint.ko.md) for short guest watches, an opt-in local WooCommerce plugin and an [interactive comparison](docs/stream.ko.html#sprint) of shipping recalculation, display timing and preparation cost. See the [screen trials](research/sprint.ko.md) and [delivery rate controls](research/sprint-drift.ko.md).

- Added [Stream](pilot/stream.ko.md) for independent private checks of a shared public update, with [two HTML comparisons](research/stream.ko.md), [cost controls](docs/stream.ko.html#cost), [MQTT reconnect trials](research/stream-bridge.ko.md) and [cart load results](research/stream-woo.ko.md).

- Added [Ack](pilot/ack.ko.md) for bounded retries of public notices, [offline comparisons](docs/bell.ko.html#ack), [store and desktop tests](research/ack.ko.md), [Node-RED crash trials](research/ack-bridge.ko.md) and a [comparison of retry schedules](research/ack-backoff.ko.md).

- Added [Bell](pilot/bell.ko.md) for local merchant notices and private cart confirmation. [Compare results](docs/bell.ko.html) across price changes, missed delivery and repeat publication, with [screen measurements](research/bell.ko.md) and [historical costs](research/bell-recover.ko.md).

- Added an [experimental WooCommerce guest total publisher](pilot/counter.ko.md), a [merchant cost comparison](docs/lead.ko.html#counter) and [two timed fee waiver experiments](research/counter.ko.md) with page extraction tests and a historical cost replay.

- Added a [local comparison for public and cart totals](docs/lead.ko.html#audit), two optional guest cart checks and [two paired display experiments](research/mismatch.ko.md) with publication delay and cost controls.

- Added a [last-check planner](docs/mobile.ko.html), a read-only agent command, an [offline Android lab](research/mobile.ko.md) and [price timing replays](research/mobile-timing.ko.md).

- Added [browser exit and unannounced shipping changes](research/closed.ko.md), a [screen comparison](docs/closed.ko.html), [offline verification](pilot/closed.ko.md) and two independent historical analyses of [store activity](research/closed-history.ko.md) and [recorded push opens](research/closed-messages.ko.md).

- Added a [local Chromium extension](pilot/browser.ko.md), [two browser trials](docs/browser.ko.html) and experiments with [seller eligibility guarantees](research/floor-seller.ko.md) and [daily quote limits](research/floor-history.ko.md).

- Added [private quote measurements](research/quote-wire.ko.md), [native checkout controls](research/quote-ucp.ko.md), [session rechecks](research/quote-reuse.ko.md) and [coverage sensitivity](research/quote-filter.ko.md). The [calculator](docs/mqtt.ko.html#private) includes an offline exercise for detecting stale shipping terms.

- Added [an MQTT cost calculator](docs/mqtt.ko.html), [an offline exercise](pilot/mqtt.ko.md), [a WooCommerce to Node-RED rehearsal and 272 screen traces](research/mqtt.ko.md) and [replay across a price archive](research/mqtt-size.ko.md).

- Added [subscription discovery and a local demo](docs/subscribe.ko.html), [two timing experiments](research/subscription.ko.md), [public feed samples](research/sub-sources.ko.md), [WordPress publication checks](research/sub-native.ko.md) and [a historical traffic replay](research/sub-cost.ko.md).

- Added an [offline promotion importer](pilot/promotions.ko.md), [interactive replay](docs/promotions.ko.html), [240 local desktop traces](research/promotions.ko.md) and checks for [mapping loss](research/promo-adapter.ko.md), [expiration times](research/promo-times.ko.md), [source coverage](research/promo-sources.ko.md) and [quote budgets](research/promo-budget.ko.md).

- Added [seller corrections and local resumption](pilot/resend.ko.md), [344 virtual screen traces](research/resend.ko.md), a [coupon timeline](docs/perks.ko.html#resume), and checks of [repeat publication](research/resend-source.ko.md), [client recall](research/resend-client.ko.md), [offer history](research/resend-history.ko.md) and [OpenClaw](research/resend-openclaw.ko.md).

- Measured [coupon changes at a constant item price](research/perk.ko.md) across 352 local screen traces, checked [store events](research/perk-native.ko.md), [regional quotes](research/perk-sharing.ko.md) and [public archives](research/perk-catalog.ko.md), and added an [offline comparison](docs/perks.ko.html) and [publisher](pilot/perks.ko.md).

- Added [catch-up after missed public updates](research/fresh.ko.md), a [native variant importer](pilot/option-updates.ko.md), 256 timed screen traces and checks on [cached reads](research/fresh-reader.ko.md) and [price histories](research/fresh-history.ko.md).

- Tested [one alert across approved sizes](research/variant.ko.md) with 40 WooCommerce campaigns, 320 virtual screen records, [public catalogs](research/variant-supply.ko.md) and [concurrent receipts](research/variant-race.ko.md). Added a [delivered-price comparison](docs/variants.ko.html) and an [offline walkthrough](pilot/variants.ko.md).

- Traced [limited email bodies](research/digest.ko.md) through 320 virtual screens, checked [agent input](research/digest-reader.ko.md) and [five months of shopping activity](research/digest-demand.ko.md), and added a [price list checker](docs/digest.ko.html) and [local filter](pilot/digest.ko.md).

- Compared [eight shipping notices](docs/rules.ko.html) on 48 and 192 products, kept [both runs and the missing screen observations](research/rule-mail.ko.md), and added [offline publication](pilot/rule-notice.ko.md), [local watch checks](pilot/rule-watch.ko.md) and a restoration cost calculator.

- Followed [shipping rule updates](research/change.ko.md) through two mailboxes, private checkouts and [352 virtual displays](docs/inbox.ko.html#guard). Added a [seller and agent pilot](pilot/shipping-update.ko.md), [adaptive two-check experiments](research/adaptive-review.ko.md) and [correlated outage replays](research/reconnect-history.ko.md).

- Tested [unannounced sales](research/surprise.ko.md) on 320 private display traces. Added [shipping review times and seller preflight](pilot/holdout.ko.md), [timing plans](pilot/surprise-plan.ko.md), [advance notice controls](docs/compare.ko.html) and [common price channel coverage](pilot/price-bands.ko.md). Replayed [four months of price history](research/surprise-bands.ko.md) and tested [84 email variants](research/surprise-reader.ko.md).

- Followed 44 local WooCommerce messages through [SMTP, IMAP and 192 screen traces](research/inbox.ko.md). Added an [offline delay comparison](docs/inbox.ko.html), [reconnect tests](research/inbox-lab.ko.md) and [mail reader tests](research/inbox-reader.ko.md). Grouped the home page experiments by task.

- Tested [existing WooCommerce price emails](research/mail.ko.md) in two public plugins, added a [two-campaign comparison](docs/compare.ko.html) and [price band calculator](pilot/price-bands.ko.md), and replayed [price histories](research/mail-history.ko.md) under [uncertain shipping terms](research/mail-bands.ko.md).

- Added a [repeated sale audit](docs/turns.ko.html), a [local queue planner](pilot/turns-queue.ko.md), [768 virtual display traces](research/turns.ko.md), [four months of demand replay](research/turns-interest.ko.md) and [682 loopback HTTP measurements](research/turns-batch.ko.md).

- Added [allocation across 100,000 synthetic watches and 280 local display traces](research/pool.ko.md), [aggregate demand across two stores](research/pool-interest.ko.md), [NGINX measurements](research/pool-cache.ko.md), a [shared cost calculator](docs/pool.ko.html) and a [merchant exercise](pilot/pool.ko.md).

- Added [coupon and shipping comparisons](research/basket.ko.md), two local display trials, a [cart state check](research/basket-drift.ko.md), [OpenClaw extractions](research/basket-clients.ko.md), [two months of price observations](research/basket-history.ko.md), an [offline calculator](docs/basket.ko.html) and [four checkout examples](pilot/basket.ko.md).

- Added [change subscriptions under an access limit](research/relay.ko.md), a [local cost comparison](docs/relay.ko.html), [checkout rehearsal](pilot/relay.ko.md), [WooCommerce events](research/relay-hooks.ko.md), [browser reconnection trials](research/relay-browser.ko.md) and [price history replay](research/relay-cost.ko.md).

- Added an [offline recheck calculator](docs/wake.ko.html), [a local merchant and agent exercise](pilot/wake.ko.md), [160 virtual display traces](research/wake.ko.md), [browser price corrections](research/boundary-chromium.ko.md), [agent tool checks](research/boundary-reader.ko.md) and [an archived price replay](research/boundary-history.ko.md).

- Added an [offline sitemap checker](docs/sitemap.ko.html), [local price shortlist](pilot/directory.ko.md), [288 display observations](research/sitemap.ko.md), [two additional monthly price panels](research/directory-transfer.ko.md) and [HTTP/2 measurements](research/directory-wire.ko.md). A page edit can prioritize a fresh read. Price, consent and delivery still require separate confirmation.

- Added a standalone [seller notice and receipt checker](docs/offer-line.ko.html), [224 new virtual display traces](docs/holdout.ko.html), [independent template replication](research/holdout.ko.md), [visual comparisons](research/holdout-visual.ko.md) and a [small-model trial](research/holdout-model.ko.md).

- Added a [post-insert interruption demo](pilot/resume.ko.md), [128 paired display traces](research/resume.ko.md), [an offline comparison](docs/resume.ko.html), [desktop history controls](research/resume-history.ko.md), [browser crash recovery](research/resume-browser.ko.md), [a page and worker comparison](research/resume-owner.ko.md) and a [field protocol](research/resume-field.ko.md).

- Added opt-in [receiver handoff and recovery](pilot/offerwatch/references/inputs.md#optional-receiver-handoff), a [paired viewer](docs/agent.ko.html#recovery), [128 isolated WooCommerce screen traces](research/receipts.ko.md), [desktop expiration trials](research/receipt-deadline.ko.md) and [Chromium notification checks](research/receipt-browser.ko.md).

- Added a [standalone local agent skill](pilot/offerwatch/SKILL.md), [offline installer and trace viewer](docs/agent.ko.html), [48 store watches](research/skill.ko.md), [multilingual selection tests](research/skill-selection.ko.md) and [36 historical replay conditions](research/skill-history.ko.md).

- Tested [100 simultaneous watches and shipping-only corrections](research/sweep.ko.md) on a local store. Added an [offline page planner](docs/sweep-report.ko.html), [HTTP/2 transfers](research/h2-prices.ko.md), [100 additional planning cases](research/h2-choice.ko.md), [historical page grouping](research/churn-groups.ko.md) and [revalidation checks](research/meaningful-etag.ko.md).

- Compared [personal checkouts](research/personal.ko.md) across 18 isolated sales. Added a [display and transfer viewer](docs/personal-report.ko.html), [aggregate request calculator](pilot/read-cost.ko.md) and tests for [scope](research/public-scope.ko.md), [coupon bounds](research/bounded-shortlist.ko.md) and [transfer size](research/page-cost.ko.md).

- Tested [rescheduling during a live watch](research/recheck.ko.md) on isolated displays. Added [a local exercise](pilot/recheck.ko.md) for corrections, cancellation and restart, plus experiments on [shared reads](research/recheck-load.ko.md), [OpenClaw](research/revision-fetch.ko.md), [feeds](research/amend-feed.ko.md) and [calendar revisions](research/calendar-changes.ko.md).

- Compared [real reader outputs](research/announcements.ko.md), tested 128 local model calls and examined delayed jobs after two scheduler restarts. Added an [offline viewer](docs/announcement-report.ko.html), a [two-file notice](tools/public_time.py) and a check for the exact text a reader returned.

- Tested [advance sale timing](research/start.ko.md) and corrected schedules on 192 private displays. Added an [offline comparison](docs/start-report.ko.html), [announcement preview](docs/start-card.ko.html) and [merchant file adapter](tools/sale_times.py) to the pilot materials.

- Added an [independent pilot kit](pilot/START.ko.md) with an [offline PNG classifier](docs/frames.ko.html), two-campaign assignments, [a local UTC comparison](pilot/merchant-join.ko.md) and [reuse scoring](pilot/merchant-scoring.ko.md). Checked [1,500 planned entries](research/merchant-rehearsal.ko.md) and [replayed lookup budgets](research/watch-budget.ko.md) on the retained draft schedules.

- Added [an offline RSS and Atom comparison](docs/updates-report.ko.html), [a public test archive builder](tools/update_pack.py) and [176 isolated display observations](research/updates.ko.md). Tested [native product feeds](research/native-feed.ko.md), [reader identity](research/feed-identity.ko.md), [sample interoperability](research/feed-pack-check.ko.md) and [historical change retention](research/feed-retention.ko.md).

- Added [concurrent store measurements](research/cohort.ko.md), a [merchant cost worksheet](docs/cohort-report.ko.html), [local HTTP trials](research/public-burst.ko.md), a [deadline replay](research/checkout-surge.ko.md) and an [order history analysis](research/catalog-overlap.ko.md). Queue experiments run in disposable stores only.

- Added an [offline shipping worksheet](docs/zone-report.ko.html), paired HTML and OpenClaw screen trials, public terms checks and [coupon controls](research/zone-delivery.ko.md). Clarified the mandatory coupon assumption in earlier work.

- Added a [local price update tool](tools/woo_delta.py) and [interactive refresh report](docs/refresh-report.ko.html). Compared native product batches, cold and warm transfer costs, shipping-only changes and lost signals in [offline experiments](research/price-refresh.ko.md). The installers are unchanged.

- Measured [browser and OpenClaw caching](research/freshness.md) and [two-cache timing](research/cache-phases.md). Added an [offline Korean report](docs/fresh-report.ko.html), [public price list experiment](research/woo-list.ko.md) and tests for missing pages, stale observations and changed candidate identities.

- Compared [sale announcements after extraction](research/slots.md) with two local models, a template control and private display observations. Added a [Korean offline comparison](docs/slot-report.ko.html), a [seller note generator and text check](docs/sale-note.ko.html), and a [WooCommerce description reader](tools/sale_note.py).

- Added a [WooCommerce staging plugin](research/woo-preflight.md) and [100-row UTC batches](docs/woo.ko.html). A [replay](results/woo-overlap.json) identifies 21 disjoint schedule pairs in 500 synthetic imports.

- Observed [discounts scheduled after enrollment](research/discovery.md), including a late product action, stale filters and a higher total on a cheaper item. Added an [offline WooCommerce batch planner](tools/woo_watch.py), [server benchmarks](research/woo-batch.md) and [Korean guide](research/discovery.ko.md).

- Tested [WooCommerce sale times and cart totals](research/woo.md) in disposable stores, then observed a real-time synthetic sale with a local agent. Added an [offline Korean CSV tool](docs/woo.ko.html) and [Python equivalent](tools/woo_dates.py) with explicit store time zones.

- Added [fixed relative limits](pao/savings.py), a [Korean calculator](docs/discount.ko.html) and a [private catalog replay](research/drop.ko.md). Analyzed [public price changes](research/store-prices.md), [publisher announcements](research/publisher.md) and [coupon eligibility and use](research/coupons.md).

- Measured [native notification appearance](research/native.md) on private Linux displays after closing Chromium and restarting a worker. Added [offline A/B grading](research/native-evidence.md), expiration, price-change and withdrawal controls, a recall timing experiment and a [Korean viewer](docs/native.ko.html).

- Added a bilingual [timing lab](docs/timing.html), a [reader for future intervals](research/window.md), [durable one-time scheduled checks](research/schedule.md) and [a local MCP example](research/opening-bridge.md). Compared the [same visible page](research/opening.md) with and without dates in JSON-LD. Tested clock errors, stale prices and withdrawals at [one-second resolution](research/opening-stress.md).
- Analyzed archived [appliance and grocery price changes](research/grocery.md), [diesel prices and interruptions](research/station-history.md) and [imperfect event streams](research/station-stress.md).

- Measured [shipping and expiry together](research/market-sample.md) and [date handling](research/market-dates.md) in historical markup. Added [catalog diagnostics](research/catalog-audit.md), [explicit seller policies](research/prepare-catalog.md) and [USD support](research/us-transfer.md) with exact cents.
- Added a [local MCP catalog tool](research/catalog-stdio.md), [Python inbox reproduction](research/catalog-bridge.md) and [application payload comparison](research/catalog-context.md). A no-recheck control retained a withdrawn amount.

- Added a [local Product inspector](research/offer.md), a Korean standalone file, private checkout comparison and a proposal download. Tested [published examples](research/offer-corpus.md), [linked shipping terms](research/variant-transfer.md) and [80 Chromium trials](research/markup-browser.md) that observe the inbox after the store tab closes.
- Built [OfferWatch Replay](research/replay.md) for offline comparison of five examples and private inputs. Added a standalone packer, a [scheduled sale importer](research/catalog.md), a CLI gate and a secondary [field comparison of HTML and JSON-LD](pilot/paired.md).
- Tested [paired pages](research/markup.md), [two local models](research/markup-model.md), [144,000 further synthetic histories](research/scale.md) and [115,200 more on display timing](research/delivery.md). Documented reader regressions, price corrections and the cost of final verification.
- Tested [shared public offers](research/fanout.md), [historical order overlap](research/retail.md) and [single-use recovery checks](research/recovery-batch.md). Recheck state before a queued callback reads a price and roll back an inbox write that crosses a deadline.

## 0.4.1 · SDK delivery and pilot reconciliation · 2026-12-25

- Connected the official MCP Events subscriber and A2A SDK over loopback HTTP. Added a [linked cancellation failure test](research/webhook-a2a.md) and fifteen [peer scenarios](research/a2a.md).
- Added modern extension discovery and accepted a URL-only target for scoped unsubscribe. Kept legacy discovery and the pinned callback.
- Added an interactive recorded trace, one SDK reproduction command and an assignment-to-observation check that catches a completely missing pair.

## 0.4.0 · Merchant audit and browser handoff · 2026-12-25

- Added an offline bilingual store audit, a Node command, a strict regression gate and independent checkout comparison.
- Exercised WebMCP proposals followed by a closed merchant tab, a separate approval step, signed HTTP changes and a final check in an isolated Chromium inbox.
- Added a seat availability experiment and kept the highest scoped authenticated change across failed reads and restarts.
- Aligned regional GET and MCP responses, limited leases across verification and renewal, and corrected Python, Node and Go boundary cases. The existing Offer Watch test profile remains at 0.2.

## 0.3.0 · Local agents and shopping alerts · 2026-12-25

- Fixed cancellation during verified registration and bounded retries after incomplete price responses. Added restart, fault and optional one-time recovery studies.
- Added 259,200 synthetic histories with reproducible generators, a separate comparison of merchant changes and a bilingual scenario viewer.
- Exercised 136 distinct synthetic messages with two local Qwen models. Compared advisory classification rules, checked price rendering in disposable OpenClaw sessions and added an offline decision viewer.
- The reference protocol stays at Offer Watch 0.2. Policy variants are experiments. Public release, commercial integrations and verified device delivery remain open.

## 0.2.1 · Interoperability checks · 2026-12-25

- Added an authenticated MCP quote tool and 2026-07-28 discovery alongside the earlier handshake.
- Fixed webhook success handling for non-JSON responses, challenge failure classification, late cancellation within a queued batch and the exact whole-second CloudEvents SDK timestamp variant.
- Preserved the 18 original decision cases. Added a 21-case input without answers, an optional Go consumer and receipt revision comparisons.
- Exercised the official MCP HTTP client and a connected SDK event stream. Fixed modern tool-list cache hints and the unsupported GET response.
- Added an isolated OpenClaw agent-hook run, an official SDK exercise and checks for withdrawal immediately before handoff. Provider inference and consumer notifications remain outside this evidence.

## 0.2.0 · Local research preview · 2026-12-25

- Added the Offer Watch profile, two loopback services with a durable outbox and inbox, a signed change reference and a revocable one-shot grant.
- Added 18 decision fixtures, a second implementation in JavaScript, WebMCP tools, a Poppy discovery example, A2A data messages and a CloudEvents mapping.
- Added a two-read study, a synthetic capability matrix, fault injection, a local HTTP storefront comparison and an interactive strategy comparison.
- Added prospective experiment assignments, an observation importer, paired outcome bounds, tests and read-only CI. Public deployment, vendor verification and independent reproduction remain open.

## 0.1 · Initial benchmark

- Introduced the [OfferWatch baseline](BENCHMARK.md), synthetic price reader, timing study, matched reads, browser receipt evaluator, shop fixtures and observation template. The archived price CSV now uses LF line endings. Numerical outcomes are unchanged.
