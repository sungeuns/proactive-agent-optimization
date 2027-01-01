# A temporary WooCommerce price list for agent trials

**Design draft** · PAO contributors · 2026-12-26 KST

## Overview

A shop manager selects up to 100 public products by SKU in an isolated WooCommerce store. For 30 minutes, anonymous readers can get a compact list of their current prices and availability at one fixed address. Only test products are in scope.

## The Problem

The existing price exporter asks merchants to save Store API responses, run Python and provide timestamps each time a price changes. A saved copy can miss a new discount. A private agent also needs to check a group of products without sending a shopper's watch list to the merchant.

## Goals

* Support an initial test and repeat price checks without shell access or another seller export.
* Match a fresh anonymous Store API query on the selected products. Compare the full candidate sets before and after price and inventory changes, raw and compressed bytes, calls and server work against the same native batch.
* Prevent output before explicit selection, after withdrawal or expiry, and when any selected identity or visibility check fails.

## Non-Goals

No live deployment, indexing, account data, checkout promises, seller push, analytics, rate control or notifications from list prices. No custom visibility, currency, tax, pricing or membership plugins. No claim of 10× more sales, merchant adoption or timely delivery from smaller messages.

## Open Questions

Do test merchants prefer pasting SKUs or selecting products in the existing product table? Does the added work per request justify a smaller payload? How many agents tolerate a short freshness limit?

## Critical User Journeys (CUJs)

1. On a local WordPress installation with a public guest catalog, a manager opens WooCommerce → OfferWatch Prices and pastes one SKU per line. The screen explains that anyone with network access can read the selected identifiers, SKUs, prices and availability. A publish action confirms that choice. A submitted list must be valid as a whole. The screen reports the active address, count and expiry, with a stop button.
2. A reader using no credentials fetches the list. A local agent keeps watches private, checks store and age and selects candidates for an independently authorized cart verification. Each new request recomputes all selected rows, even at the same address.
3. The manager stops the test, the timer expires, or a selected product becomes hidden. Subsequent requests return no price list. Copies already delivered can survive. The agent independently enforces an exclusive freshness deadline.

## Technical Plan (Architecture)

```text
manager → permission + form token → bind public ID/SKU pairs → site option
anonymous GET → check lease → guest Store API batch → validate every pair → ow-lab/1
private agent → age and market check → exact watch match → separate cart decision
```

Only enable the menu and route when WordPress reports a local environment, single site and active WooCommerce. This flag does not isolate the network. Require a private sandbox containing synthetic products, a public guest catalog, basic KRW configuration with zero decimals, no taxes and no third-party pricing or access rules. Limit the lease to one list, market lab-kr. Reject changes during an active lease. A new list requires a stop or expiry. Deactivation clears the option.

Accept 1–100 ASCII SKUs, one per line, up to 64 characters, with letters or digits first and letters, digits, dots, hyphens and underscores after. Require unique case-insensitive SKUs. Verify manage_woocommerce, an action-specific nonce and edit access per item. Require exact simple, published, catalog-visible, password-free ID and SKU at publication and on each read. Never accept parameters selecting products on the public route. Return a generic failure if any record is missing or unsupported. Use no-store responses.

Emit one JSON document with format ow-lab/1, market lab-kr, currency KRW, observed at the start of the batch, until the earlier of 30 seconds later or lease expiry, and items sorted by ID. Each item has ID, exact SKU, positive integer KRW price and 1 for in stock, purchasable and off backorder, otherwise 0. Time values are Unix seconds. A list can go stale during its lifetime. Use only one trusted store origin per test.

## Alternatives Considered

* Native batched reads avoid installation and fit small watch lists. Give the control reader the same complete merchant cohort separately. Request that whole set, regardless of private interest. Never automatically fall back to requesting a shopper's subset. The full response can exceed a reader's output limit.
* A private download still needs another manual export every time prices change. A persistent background publisher adds scheduler and stale-data risks. Use a short experiment with reads on demand.

## Non-Functional Requirements

No catalog writes, plugin telemetry, external calls, cart operations, customer storage or background jobs. Bound input to 8 KiB. Escape all admin output. Recheck the lease before returning data. A stop does not cancel an in-flight response. Require no public traffic and leave production environments inert.

## Detailed Implementation Plan

1. Create `woocommerce/offerwatch-prices/offerwatch-prices.php` and `woocommerce/offerwatch-prices/readme.txt`. Register the Korean and English admin form and GET /offerwatch/v1/prices. Activation initializes one non-autoloaded inactive option. Use a fresh random revision for each transition. Read straight from the database. Bind the nonce to the current revision and action, then update only where the entire old value still matches. Competing changes fail. Stop clears the selection, expired selections stay in the database until cleared, replaced or deactivated. Check exact SKU uniqueness in the product lookup table at selection.
2. Reject authenticated, cookie, session, authorization, cart token, parameterized or body-bearing reads. Allow only WordPress's own route selector for plain permalinks. Create an internal Store API request with fixed fields and the complete list of bound IDs. Confirm exact identity and visibility, no password and simple status for all. Validate one row per ID using the same price contract as `tools/woo_list.py`. Require the identical active record at completion and a clock within the document window. Return a generic 404 with no item data on any rejected read. Never send credentials to a reader.
3. Extend `tools/pack_woo.py`, `optional/woo/runtime.py` and `optional/woo/bootstrap.php` for an independent ZIP and disposable store. In `optional/woo/prices.php` and `optional/woo/prices.py`, exercise competing posts, stale forms, stop and replacement mid-read, equality at both deadlines, authorization, guest context, invalid input, removed rows, renamed SKUs, disabled environments and deactivation. For each cohort size compare all prices, availability and all watch classifications against a fresh native batch before and after controlled edits. Count REST calls, SQL queries during dispatch and serialization, raw JSON and gzip level 6 bytes. Exclude HTTP headers and startup. Keep timing out of correctness criteria. Add a separate guest cart control.
4. Build with `python3 -B -m tools.pack_woo`. Run `python3 -B -m optional.woo.prices --save` in the isolated lab. Add `tests/test_woo_prices.py`, `results/woo-prices.json`, `research/woo-prices.ko.md`, and links from `README.md` and `README.ko.md`. Include reproduction, measurement limits and ZIP hash. Run `python3 -B verify.py` and inspect the preview archive.

## Trial extension

The first bounded reader trial expanded JSON and returned just 62 compact items at 4,096 characters. Add a second representation at `/offerwatch/v1/prices.txt` with the same JSON serializer and access checks, plain text content type and nosniff. Verify against a plain-text native control in `optional/fetch_prices.cjs`. Vary ID and SKU widths in `optional/woo/price_width.py`. Use `optional/woo/price_trial.py` with the existing isolated screens and a pluggable parser in `optional/woo/fresh_buyer.py` to distinguish capacity from checkout and display. Record and regrade each trial. No new selection or access mechanism.

*Drafted with EGM*
