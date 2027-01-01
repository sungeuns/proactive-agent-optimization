# Read current public coupon membership on a WordPress page

**Local experiment design** · OfferWatch contributors · 2026-12-28 KST

## Overview

A seller in an isolated WooCommerce test shop approves a set of public test codes and products once. When the seller later changes a coupon's included products within that set, an anonymous WordPress Pages API reader should see the next complete list without another page edit. A persistent agent compares it with the products eligible when the user subscribed.

## The Problem

A manually prepared page can omit a product, keep a removed one or lag behind the coupon. Our previous trial lost an otherwise valid alert on an omitted line. Even rebuilding a list on every save can miss a change made by a different editor or importer. A dynamic page adds validation work on each read and could expose private codes through a mistaken configuration.

## Goals

* Reuse the exact HTML accepted by the existing digest reader. Avoid all page edits after initial setup for changes inside the approved product and coupon sets.
* In a disposable local store compare a stale copy, a freshly republished copy and a page generated on demand after additions and removals. Measure actual public requests, time and bytes, extra cart attempts, and accurate displays before expiry.
* Refuse the whole dynamic page when a binding fails. Never enumerate all shop coupons. Never include any internal note, personal identifier, usage history or code obtained solely from a lookup.

## Non-Goals

No deployment to live shops, writes on a reader request, subscription service, user tracking, new REST endpoint, caching layer, arbitrary promotion types or access to existing customer accounts. No inference of purchase eligibility from the page. No simultaneous-edit consistency guarantee. A shop that cannot publish every combination of the named codes and public products must use a separately reviewed static list.

## Open Questions

How much additional work does each page read cost at 151 offers? Does a single broken campaign suppress too many valid alerts to justify a shared page? Does a smaller independent page per merchant department warrant a separate trial?

## Critical User Journeys (CUJs)

1. Given a private, synthetic shop without other extensions, the operator creates a public page containing only a fixed marker, installs a local-only plugin and provides a private server-side policy. When an anonymous agent reads the approved page, it receives a visible list of the current assignments. Disabled policy or an unsupported shop produces no usable list.
2. Given a watch registered before a target is included, the merchant edits the coupon's product list once. The next fresh read includes that exact ID and SKU. The agent verifies its own permission, a separate guest cart with shipping and the remaining time. One successful handoff consumes that local watch.
3. Given a hidden listed product, private coupon, changed discount amount, changed expiry, unapproved association, invalid member, disabled setting or expired grant, the reader gets no list. It must keep its baseline and avoid guessing from partial data. Disabling the policy stops new renders. Public copies already delivered cannot be recalled.

## Technical Plan (Architecture)

```text
trusted local policy + published page with one marker
    → anonymous render in WordPress
    → validate every named coupon and its explicit product IDs
    → match each product to the approved ID and SKU
    → render one complete OfferWatch digest or nothing
    → agent compares locally and independently checks a fresh cart
```

The private policy is supplied by a local administrator outside the page. It pins the site home, page ID and slug, an explicit public release flag for all coupon–product pairs, an absolute short expiry and unique product ID and SKU pairs. Each coupon has a post ID, public code, fixed amount and exact UTC expiry. Only the explicit public code in that policy can be emitted. Use rest_prepare_page only for an anonymous GET of that individual page with the five expected fields. A copied marker cannot activate a shortcode. Validate local, single-site WordPress 7.2, WooCommerce 11.4.1, KRW and whole won. Reject credentialed requests and unapproved pages. Require a published, unprotected page with the exact marker as the entire stored body. Disable page and object caches in this isolated environment and request no-store. Do not rely on the environment flag for network isolation.

Read the approved IDs with core and WooCommerce getters. For each code require exactly one published matching title using a parameterized case-insensitive comparison limited to two IDs and agreement with the WooCommerce code resolver. Validate the single stored product_ids string as comma-separated positive canonical decimals without duplicates and require equality with the getter. Require published, unprotected, uniquely named fixed-cart coupons with individual_use true (no stacking), finite expiry and explicit nonempty included products. Reject restrictions by email, minimum or maximum, exclusions, categories, brands, quantity and usage, free shipping, and other unsupported rules. Product identities must be published, unprotected, simple, publicly visible and matched to the exact approved SKU. Only applicable products need to be read. Reject duplicates and invalid input types. Recheck time after rendering. A merchant edit racing a read can yield mixed states. The operator must exclude edits throughout each read and cart check for this trial. The agent must recheck the coupon in a new cart immediately before display.

The entire output is bounded to 151 coupons, 442 distinct permitted products, 450 coupon–product pairs, 442 products per coupon and 32,768 characters. The digest has a visible count and one section per code, end and sorted list of product IDs and SKUs. Output must pass the existing parser on the guest response. On any error return no usable digest. The agent ignores missing or malformed responses. Enrollment on an empty digest fails.

## Alternatives Considered

* A reviewed static export handles deliberate per-assignment release and might be cheaper to read. It requires another publication whenever membership changes. Keep it as the reference and fallback for other merchants.
* A write hook can prepare a static page once per edit, but depends on catching every relevant import, status change, deletion and expiration. It can overwrite an editor's work. Avoid these writes until a measured read cost justifies that complexity.

## Non-Functional Requirements

Use only synthetic data, individual opt-in and no third-party filters. There is no protection against a malicious administrator or other plugin. Never store shopper data in the shop policy. Fail closed on oversized output and stale permission. Compare latency under small and large lists and quantify lost opportunities if any campaign blocks the entire page.

## Detailed Implementation Plan

Add an isolated trial plugin under woocommerce/offerwatch-return, a deterministic package builder, merchant setup instructions, fixture-only shop code and synthetic measurement and replay tests. Keep the earlier digest and agent untouched. Include only the plugin and instructions in the seller kit. Exercise actual anonymous Pages API renders, coupon edits and fresh carts. Test defaults, wrong identities and private restrictions, multiple affected campaigns, repeat reads and withdrawal. Keep existing examples operational.

*Drafted with EGM*
