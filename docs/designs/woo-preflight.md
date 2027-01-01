# OfferWatch for WooCommerce · Sale schedule check

**Design draft** · PAO contributors · 2026-12-26 KST · Staging only

## Overview

A shop manager checks a planned campaign after importing it. A private admin screen compares intended UTC sale dates with the dates WooCommerce has saved. The operator can repeat the check after a manual repair and for the next campaign.

## The Problem

A duration check misses a two-hour sale that runs nine hours early. Checking only products returned by an import misses skipped SKUs. Even a matching schedule can belong to a draft or a product whose saved price has yet to change.

## Goals

* Account for every submitted SKU in order. Show both intended and saved UTC boundaries and signed shifts in seconds. Count equal schedules, different or missing dates and unavailable items separately.
* Expose independent warnings about publication, inventory, sale pricing and current price during the stored window. Demonstrate repeat checks with the same input and with a different campaign.
* On five disposable stores, detect every known shift and record zero false schedule mismatches among unchanged bounded pairs. A missing saved start or end counts as a date problem. Unauthorized viewers see no catalog details.

## Non-Goals

No import, repair, storefront badge, external service, shopper tracking, alert, offer feed or checkout quote. A date match never certifies a working promotion. No claim about real-world lift, adoption or compatibility beyond the pinned setup.

## Open Questions

Will a merchant paste the plan again next month? How often do shifted dates occur outside the lab? Would a convenience export be worth exposing campaign data to downloads?

## Critical User Journeys (CUJs)

1. A manager converts the original campaign plan to UTC in the offline tool, imports through WooCommerce separately and pastes the same three columns into WooCommerce → OfferWatch. One submission returns an accounting of all rows, including unknown items. The manager checks changed boundaries and other warnings independently.
2. After resolving issues in WooCommerce the manager runs the same comparison again. Invalid batches give an actionable line or format error and produce zero product results. Reopening the page starts a new campaign with an empty form. The operator keeps the plan outside the plugin.
3. Someone lacking shop permissions cannot open or submit the page. A manager cannot see data for items they lack permission to edit. A stale form requires refreshing the page.

## Technical Plan (Architecture)

```text
original intended times → offline UTC CSV → manager's admin form
                                              ↓
                               permission + POST nonce + parse
                                              ↓
                    check SKU uniqueness and read eligible products
                                              ↓
                             escaped response in this request
```

The ZIP adds a submenu in the WordPress admin. Access requires manage_woocommerce and an edit_post check per product. Use the standard WooCommerce SKU lookup table and the store's database collation to select up to two matching IDs per submitted SKU, including variations. Require one result, edit permission, an exact case-sensitive SKU and a simple product. Custom stores or stale indexes are outside scope. Collapse missing, denied, ambiguous or unsupported results into a single unavailable outcome. Read fresh WooCommerce product fields in edit context, including UTC timestamps, status, inventory, regular price, sale price and effective saved price. Evaluate all rows against one server clock. Report current-price drift only inside a bounded stored window, inclusive of its last second. A successful response retains the validated plan for a manual recheck. No extra endpoint, login, cookies or plugin persistence.

### Input and outcomes

Use the offline tool's unquoted three-column output. Require a header, distinct SKUs ignoring case, two valid UTC seconds per row and a later end. Reject the whole batch on the first invalid line. A missing start or end in the store counts as different. A positive shift means the saved boundary is later. Display each available difference as saved minus planned, in seconds.

```csv
SKU,Date sale price starts,Date sale price ends
OWL-1,2030-01-02T01:00:00Z,2030-01-02T03:00:00Z
```

### Independent warnings

The time replay found cases where the entire saved sale falls outside the plan. Show an additional priority list of these SKUs when both saved boundaries form a bounded window. Treat a shared final second as overlap. Keep all SKUs in the main table in submission order.

* Flag non-published status, stock status other than in stock, managed quantity below one or missing, and backorders enabled. Unmanaged inventory uses stock status alone.
* Compare nonnegative decimal strings without floating-point conversion, ignoring insignificant zeros. A zero sale price is valid below a positive regular price. Flag missing or invalid prices or a sale at or above regular price.
* Compare saved current price with a valid sale price from the first through the last saved second, only if both dates form a valid interval. Test both endpoints and adjacent seconds. Storefront, checkout, taxes, filters, passwords, catalog visibility and customer eligibility require separate verification.

## Alternatives Considered

* An export-only comparison would avoid installation but adds another per-campaign export. Keep the existing portable tool as a fallback. Test direct readback for operators already using the importer.
* Automatically updating products expands the consequences of a mistaken plan and makes it harder to distinguish diagnosis from repair. Keep editing in WooCommerce.
* A public feed could improve discovery but could also expose drafts. Check seller data first. Measure buyer outcomes separately.

## Non-Functional Requirements

Before using staging, verify who can access browser history, admin scripts, request logs and response caches. Only an authenticated admin POST with a valid form token may resolve products. Limit work to 100 rows and 16 KiB of plan text. Use WordPress escaping, avoid reflecting rejected input and never include submitted fields in URLs. No plugin telemetry, persistent settings, cron jobs, catalog writes or remote requests. No customer records. Support keyboard submission and use text labels for every outcome. Limit claims to a disposable WordPress 7.2 and WooCommerce 11.4.1 installation.

## Detailed Implementation Plan

1. Create `woocommerce/offerwatch/offerwatch.php` and `readme.txt`. Register the menu and render a Korean or English form. Validate the exact header `SKU,Date sale price starts,Date sale price ends`, ASCII SKU with alphanumeric first and up to 63 more alphanumerics, dots, underscores or hyphens, unique ignoring ASCII case. Use plain comma-separated rows, optional UTF-8 BOM, LF or CRLF. Require two real UTC timestamps in years 2000–2099 with seconds and trailing Z, with end after start. Fail before lookups for any invalid row.
2. Create `tools/pack_woo.py` to build a reproducible ZIP from two named files under one plugin directory. Add tests for manifest and validation. Never package the research runtime or fixtures in this installer.
3. Extend `optional/woo/runtime.py` and `bootstrap.php` to load these exact bytes in temporary stores on request. Add `optional/woo/preflight.php` and `preflight.py` to exercise real WP hooks and compare rendered results with independent fixture expectations. Keep synthetic data out of production. Test access rules, invalid input, boundary cases, product flags, batch limits and repeat checks. Compare catalog fields across checks.
4. Save aggregate evidence to `results/woo-preflight.json` and document usage, observed limits and the adoption test in `research/woo-preflight.md`. Link from project and merchant guides. Gate distribution on passing tests against the extracted package. No upload to external stores.
