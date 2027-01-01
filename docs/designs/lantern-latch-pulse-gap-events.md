# Record intraday returns without exporting a whole catalog on every change

* Author — sungeuns (repository owner), prepared by Codex
* Status — Implemented for local evaluation
* Date — 2026-12-28

## Overview

Let a merchant with a trustworthy price journal publish the same reviewable range as a sequence of full price lists. Existing private watches receive the same summary and keep their budgets locally.

## The Problem

A merchant exports prices at midnight. A book goes from 99,000 won to 110,000 and back before midnight. A weekly review at 100,000 misses the return even though the seller saw both changes. Our [weekly baseline with daily exports](../../research/lantern-latch-pulse-gap-transfer-plan.ko.md) missed 113 such in-budget entries across 5,831 reachable cases in two years of French diesel notices. Each visit is seven days after the previous visit. A reachable entry is the latest observed transition from above the cap to at or below it since the last visit, still active at this visit. These are proxy price observations. They do not measure user alerts.

The existing Gap publisher can preserve every change by ingesting a full dated export for every changing second. Stores with many products would repeat unchanged rows. The private device can already recover pending checks after a restart and requires an acknowledgment for each handled batch.

## Goals

* Match the existing publisher byte for byte given the same opening, one complete observation per distinct interior change second and the same closing observation.
* Require two full exports and one row per changed product and second. Compare seller bytes and rows ingested, published bytes and agent checks with daily snapshots and full exports at changes on identical visits.
* Stop on a broken sequence, missing seller rows relative to an independent count, a contradictory prior total or a mismatch with the closing file. Preserve the saved device position on failure.

## Non-Goals

No new network protocol, subscriber database, background installation, direct notification or inference of a discount start. No arbitrary product imports. The fixed catalog, shipping destination, fees policy and stock qualifications must remain comparable. A product leaving stock, changing identity or returning from unavailable conditions requires a new controlled enrollment.

## Open Questions

Will a merchant keep a complete journal and provide an independent count? Which changes can be observed before the customer sees them? An independent cart observation in a controlled test can distinguish a lost row from a complete excursion that was never recorded. Production watches lack that independent observation.

## Critical User Journeys

### A brief rise

A seller with the same opening and closing price records an intervening rise and fall. A returning watch whose cap was crossed queues one cart check. A higher-cap watch stays quiet. Repeating the same review after restarting the watch creates no new work.

### A broken handoff

The merchant obtains the count from the original journal before transfer. If the first or last row disappears or the prices do not connect, publishing fails before it writes a summary. The agent stays at its previous position. The seller can correct the input and retry. A truncated journal whose own source never saw an entire excursion remains indistinguishable from a quiet period.

## Technical Plan

Keep the Gap range format. The seller provides full opening and closing observations plus a trusted journal of every change to the shipping-inclusive one-item total. The journal covers times strictly after opening through closing, inclusive. Each changed product appears at most once in a given whole second. Changes to separate products within the same second form a single observation. Where ordering within one second matters the seller must stop. Empty seconds are skipped except for the required close.

A running price table starts at opening. Each change must give its actual previous price. Keep each product's maximum from opening up to but excluding closing. A change exactly at closing affects the final price only. Verify the final table against the closing file. Advance by the number of distinct change seconds strictly inside the interval plus one. The merchant records the ending revision in its original journal index before transfer, separately from the row count. The private watch host reads that trusted latest revision independently and supplies it to Gap review. It must stop if the expected revision is unavailable. To merge adjacent pieces use the exact shared observation and its assigned revision. Retain every scheduled checkpoint, even one without a change. Splitting at a quiet second adds one revision, so compare against a full build retaining that checkpoint. Splitting at a change second preserves the ordinal and the bytes. The host and publisher must share one checkpoint schedule.

The seller guarantees that variant, market, guest eligibility, single-item quantity and shipping conditions remain comparable between snapshots. Record price or shipping changes whenever the total changes. Recheck stock, fees, deadlines, consent and the latest seller state before any display. The summary is a recheck suggestion. Access to trusted local files, complete logs and authoritative counts are prerequisites. Use the number of changed product rows, including closing changes. Number rows from one without gaps in each journal, in nondecreasing time order. Reject unchanged rows. Two products changing in one interior second and one at closing give three rows and two increments. A count cannot authenticate a journal or rule out offsetting replacements.

## Alternatives Considered

* Full exports at every observation work for a small catalog. They preserve more audit detail but repeat every unchanged product on each change.
* Frequent timed exports are straightforward when there is no journal. A full rise and fall can fit between any two checks.
* Webhooks can signal changes. A dropped signal needs an authoritative history to distinguish silence from a gap.

## Non-Functional Requirements

Use the current offline Linux Python kit. Keep the existing review, merge and acknowledgment formats. Never place budgets in seller files. Limit the journal to 500,000 changes and 64 MiB. Read one bounded line at a time from the supplied bytes. Keep only catalog state and the IDs changed during the current second. A failed command returns a generic message and nonzero status without emitting an envelope. No external code or URLs from inputs are run.

## Detailed Implementation Plan

1. Create tools/lantern_latch_pulse_gap_events.py. Define build(series, first, count, opening, events, closing) returning bytes. Validate the series and positive first number. Each snapshot is raw bytes accepted by the Gap importer and at most 4 MiB. The count is an integer from 0 through 500000, supplied separately. Use a simple bounded ASCII CSV journal of at most 64 MiB, header row,observed_at,id,before_total,after_total. Allow plain LF or CRLF records with no quotes, blanks or extra columns. Allow a final newline. Limit a journal row to 127 ASCII bytes before the line ending and read at most 130 bytes to detect overflow. Require consecutive decimal row numbers starting at 1 in this file, no leading zeros. Timestamps follow the existing importer. Amounts are canonical positive whole won with a space and KRW, at most 12 digits. Check nondecreasing UTC seconds, one edit per product per second, changed amount, known SKU, prior price and closing reconciliation. A header alone is valid for zero changes.
2. Bind both endpoints with the same Gap observation helper. Use [Gap](../../tools/lantern_latch_pulse_gap.py) _observation and _pack, [Pulse](../../tools/lantern_latch_pulse.py) series_id and [CSV](../../tools/lantern_latch_pulse_csv.py) timestamp. Require a series starting with an ASCII letter followed by up to 47 ASCII letters, digits, dots, underscores or hyphens. Positive ordinals go through 999999999999. Require strict opening before closing. Accept seconds with an explicit zone using the same importer precision. Use the exact closing terms, the stable catalog identity and the existing document packer. Reject revision overflow and nonconsecutive joins. Never create a second journal format for the watch.
3. Modify tools/lantern_latch_pulse_gap_cli.py to expose events SERIES FIRST COUNT OPENING JOURNAL CLOSING. Parse COUNT separately as 0 or a canonical decimal through 500000 and dispatch before the device path. Modify optional/lantern_latch_pulse_gap_kit.py to include the module and example/changes.csv for the same five demo sheets. Update pilot/lantern-latch-pulse-gap.ko.md and the offline lab template and regenerate the page. Preserve previous CLI commands and enrollment format.
4. Add tests/test_lantern_latch_pulse_gap_journal.py for equivalence, time ties, exact boundaries, malformed rows, missing rows, fees and overflow. Modify tests/test_lantern_latch_pulse_gap_kit.py to compare the six changes at revision 5 with a full build and require exit 2 and empty stdout after a missing row. Use separate optional experiments for station prices and isolated WooCommerce displays. Register result checks in verify.py. Update navigation and publish a reproducible project bundle locally.
5. Modify tools/lantern_latch_pulse_gap_template.html, optional/lantern_latch_pulse_gap_page.py and tests/lantern-latch-pulse-gap.test.cjs. Regenerate artifacts/OfferWatch-Gap.pyz with `python3 -B -m optional.lantern_latch_pulse_gap_kit --build` and docs/lantern-latch-pulse-gap.ko.html with `python3 -B -m optional.lantern_latch_pulse_gap_page --write`. Modify README.md, README.ko.md, CHANGELOG.md and ROADMAP.md. Refresh artifacts/OfferWatch-preview.zip, compare every included file with its source and test the extracted kit.
6. Create optional/lantern_latch_pulse_gap_events.py, optional/lantern_latch_pulse_gap_live_run.py, optional/lantern_latch_pulse_gap_live.py, tests/test_lantern_latch_pulse_gap_events.py, tests/test_lantern_latch_pulse_gap_live.py and results/measured/lantern-latch-pulse-gap-{events,live}.json. Follow the [price panel](../../research/lantern-latch-pulse-gap-events-plan.ko.md) and [screen](../../research/lantern-latch-pulse-gap-live-plan.ko.md) plans. Reconcile all reachable entries, compare published summaries byte for byte on controlled examples, grade single timely displays and report failures separately. Create research/lantern-latch-pulse-gap-events.ko.md.

*Drafted with EGM*
