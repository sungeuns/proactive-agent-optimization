# Keep unrelated public offers available after a coupon change

**Local experiment design** · OfferWatch contributors · 2026-12-28 KST

## Overview

A seller in a disposable WooCommerce shop explicitly authorizes public test coupons and public test products. A guest reads one approved WordPress page. When a coupon becomes restricted, preserve the offers of unrelated products for existing watches. Test whether validating stable fields once and rechecking their current values in batches can reduce the cost of fresh reads.

## The Problem

Checking each coupon and product with separate getters took 724 ms for 151 offers in our previous trial. An email restriction on one coupon withheld the other 149 in a second test. Silently dropping a failed coupon can make an ambiguous product look eligible under a single code. Treating an incomplete page as a full enrollment baseline can also invent a new discount after recovery.

## Goals

* Keep the same one-page request and visible HTML for complete results. Use the actual current list of included product IDs without requiring another page edit or snapshot build after a membership edit.
* Allow a previously registered agent to check unrelated products during a local failure. Preserve its original baseline. Never publish a changed private code or a hidden product.
* Measure correct pre-expiry displays, preparation cost, normal read latency and outcomes for overlapping products. Compare live rendering and an up-to-date static control with and without a machine-readable code label.

## Non-Goals

No live deployment, remote shop, direct SQL writes, public configuration, real personal information, simultaneous edits, third-party filters, customer sessions, background job or cache of public responses. No multi-device delivery guarantees. Only an isolated single-site WordPress 7.2 and WooCommerce 11.4.1 with default product and coupon storage, one synthetic KRW catalog and no external caches.

## Open Questions

Will bulk validation be faster than the existing getters? What fraction of healthy offers share a product with a failed coupon? Does a correctly maintained static page remain faster after including its update cost?

## Critical User Journeys (CUJs)

1. An operator supplies a private policy naming page, slug, site, publication interval, codes, fixed-cart amounts, coupon expiries and product ID and SKU pairs. All combinations must be authorized. A trusted local CLI validates every coupon and every permitted product through WooCommerce before preparing a private index. An unprepared or mismatched policy cannot release anything.
2. A guest registers on a complete list. The seller adds the guest’s watched product to an existing coupon. A later anonymous request reads the change directly, even within the same second. The agent requires a fresh separate cart within consent before any display.
3. A different coupon becomes restricted. The agent can use the unaffected part of the page only when checking an existing watch with a complete baseline. A hidden product, changed rule or conflicting title with readable membership withholds every coupon connected to that issue through shared products. Unreadable scope disables the whole response. A repaired shop can recover on the next read.
4. A known unchanged coupon passes its approved expiry. That coupon can retire without affecting its neighbours. A changed expiry must never silently extend availability. A withdrawn policy or no remaining usable offers leaves only an inert page.

## Technical Plan (Architecture)

~~~text
private policy + CLI WooCommerce validation → private field fingerprints
anonymous page GET + same policy → read all bounded current dependencies
    → compare stable fields and read current membership
    → retire known expiries, withhold entire affected components
    → complete digest, explicit partial digest or no digest
    → local watch checks its own enrollment, permission and fresh cart
~~~

Reuse the local anonymous GET guard and eligibility checks from the earlier renderer in a separate plugin without its old page filter. Require the exact authorized site, marker, root page path, no credentials, no other query options and no-store. At preparation pin the complete configuration and algorithm version. Store only field fingerprints in a non-autoloaded private option. The operator saves changes outside all reads and preparations. Neither timestamps nor invalidation hooks prove a record is unchanged.

Read approved dependencies with bounded queries. For each approved title count all published shop coupons with a case-insensitive matching title, including unapproved IDs. Limit the result to at most 151 counts and fail closed if any count is missing. Compare post identity, type, title, parent, publication status, password, stable post metadata and taxonomy membership to the private index. Exclude only write timestamps, editor bookkeeping and the coupon's explicit product list from the stable fields. Check title ambiguity against published coupons under the cart's case-insensitive matching rule. Revalidate environment, policy and time on every GET. No private record data appears in the output. Raw membership must be a single comma-separated list of positive canonical decimal IDs. Unknown IDs, malformed lists, missing rows, query errors or exceeded limits suppress everything.

For live coupons, form a bipartite graph with product ID edges. Mark coupons whose stable fields changed or whose code is ambiguous and products whose stable fields changed. Withhold their entire connected components. Retire only unchanged expired coupons. Use the usual complete digest for a clean response. For a partial response prepend a fixed visible warning. Verify that the earlier Python digest reader rejects that form. The new reader can consume such a response only on return, when it has an intact complete baseline. Preserve the single-candidate and exact ID and SKU rules and ignore missing, empty or malformed pages.

## Alternatives Considered

* Rebuild the public page on every edit. Fast reads are plausible, but a missed edit can publish a withdrawn code. A fixture that republishes the exact list is the reference.
* Recheck everything through individual WooCommerce getters. This avoids coupling to table storage and remains the safety reference. The previous renderer withheld the entire page on an email restriction. The same component policy can also run with getters. Compare this slower path in the fixture.
* Skip only the failing coupon. This can turn an ambiguous match into an apparently unique one. Compare the exposure in a synthetic overlap without sending it.

## Non-Functional Requirements

Limit to 151 coupons, 442 approved products, 450 associations and a 32,768-character response. Stop on read or configuration failure. Bound metadata query size and reject unsupported data. Require the synthetic database schema and read consistency provided by the isolated operator. No hostile administrator protection. Measure whether the index preparation cost is recovered after repeated reads.

## Detailed Implementation Plan

Build a deterministic separate trial archive, anonymous reader, fixture and evidence replay. Keep all prior implementations and measurements pinned. Exercise membership-only changes, expiry, overlapping and disjoint restrictions, collisions, malformed records, repair, withdrawal and compatibility. Check consent and verified guest totals with real isolated desktop observations. Document assumptions, initialization and measured costs.

*Drafted with EGM*
