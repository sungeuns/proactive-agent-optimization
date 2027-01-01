# Will an agent still catch the discount after a restart?

* Author — OfferWatch research, drafted by Codex
* Status — Local experiment design
* Date — 2027-01-01 UTC

## Overview

A buyer asks once to hear when one unit is available for at most KRW 100,000 delivered. A shop can publish a price, a shipping quote or an opaque label that changes with costs. A persistent assistant may skip a check because yesterday's cart was too expensive. A seller needs to know which changes let the agent reconsider in time and how often that choice triggers a fresh cart check.

## The problem

A [historical replay](../../research/markup-versions.ko.md) assigned labels after the fact. Its strongest assumption was that equal shipping and unit price implied an equal total. The [browser trial](../../research/markup-shipping.ko.md) used previously collected carts. Neither tests a fresh cart request after a browser process exits. Shipping alone can be unchanged when a packing fee disappears.

## Goals and limits

Keep an enrolled watch through a clean process restart between two reads. Read the current product in a real browser. Check an independent one-item guest cart only when the decision calls for it. Display the actual eligible cart total once before the local offer expires. Compare seller disclosures and a second chance to check. Distinguish a verified on-time display at the first opportunity from a later recovery.

No personal data, purchases, messages to real people, live external shops or remote calls. The rule-based reader, test clock, single product, one region and two observations limit generalization. This measures a visible element in a controlled Chromium window. It cannot establish human attention or performance of any commercial assistant.

## Critical user journeys

The experiment operator starts a fresh disposable WooCommerce shop. Each variant sees the same in-stock offer for the same interval. The operator can audit actual cart costs, independent eligibility, arrival and screen timing, the cost of registration, missed offers and unwanted alerts. A merchant can see why a version covering only shipping misses the end of a packing fee. A developer can reproduce each decision from a small event ledger without the browser profile or store.

## Technical plan

At registration every lane opens its own cart and remembers the cost above unit price. Probe an extra anonymous cart at each state to establish ground truth. No decision gets the probe. Build disclosures from the merchant configuration before observing carts. Read the flat rate and packing fee flag. Key the shipping version by rate and the complete version by the pair. A delayed version always uses the preceding observation's complete label. No seller cart lookup is needed. Test removal of the packing fee alone. Keep rate and price fixed in this case.

Serve matched local pages with no active store scripts. Allow one later cart check on each of plain HTML, native Product, Product with a shipping rate and HTML with a visible shipping line. Allow two independent cart checks on plain HTML, the same page remembering failed unit prices, and three pages with shipping, complete and delayed labels respectively. These last three skip a failed unit and label pair and reuse the initial gap only when the observed label still matches the initial label. All variants require a final fresh cart. Keep the input price, stock and delivery scope fixed across lanes. Rotate lane order across runs. Include enrollment in a second cost total.

Store a watch's registration gap and label, failed check, remaining attempts, consent and completion in a temporary persistent browser profile. Close and reopen the browser between reads. Compare the saved and reopened states. A revocation before the second read stops activity. A delivered watch stays silent. A local inbox rejects expired attempts. Record receipt and inspect the text, visibility and occlusion after two animation frames. Record attempts including late ones. Recheck budget and expiry before insertion. Treat a display verified after the cutoff as late even if it was inserted in time.

The local gateway opens a common half-open test interval after preparing the native page and probe. Bind every request to a unique observation path and watch. Time the gate, requests, replies and acknowledgments on the seller clock. Closing the route ends the test offer. Drain all requests before changing the shop configuration. Reject a stale request after the restart. Any insertion consumes the watch even if verification comes late. Log every lane including skips. Count each fresh customer cart separately from measurement probes. Keep no raw pages, addresses, credentials or profiles. Incomplete runs cannot replace published evidence.

## Risks and alternatives

A single shared cart would make costs and queue delays misleading. Use fresh carts even for identical inputs and expose any batching. The slowest member can affect other requests. Report order effects and timing separately from selection decisions. A service worker can survive page navigation but complicates clock attribution and shutdown. A fresh browser process exercises a stronger restart boundary than a tab refresh. Clean restarts do not test power loss or delivery interrupted between sending and saving. Deduplication in that interval would require a different experiment.

An exact shipping amount is simpler if the seller can supply it. Test that option too. If prices are personalized or terms may change outside a label's scope, an agent should fall back to independent confirmation. Restrict the runner to loopback with unguessable per-run routes, offline store processes and synthetic data. Avoid relying on a label for the final amount. A small balanced trial is a mechanism test and has no population effect estimate.
