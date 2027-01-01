# Recover a price watch when a discount returns at the same price

* Author — sungeuns (repository owner), draft prepared by Codex
* Status — Implemented for offline trials
* Date — 2026-12-28

## Overview

A seller publishes one summary of consecutive observations for agents sharing the same saved observation. A private agent can tell whether the current total came back within its limit while it was away. A seller can combine summaries in order without needing the original files or knowing anyone's limit.

## The Problem

A book was 99,000 won when a user registered a 100,000 won limit. The book costs 99,000 won again. An agent that only sees the two endpoints cannot distinguish a steady discount from a return after a 110,000 won quote. A later end date might be an extension. The existing Tail tool asks the seller for up to 33 original observations and returns evidence of the exact start. An offline agent with a longer gap needs a cheaper way to decide whether to ask for a new cart check. An observed price is only evidence for a review.

## Goals

* For each watched item, identify every currently active new entry in the supplied observations since the saved observation. Keep ended and already handled opportunities silent. Test all paths of 2 through 6 prices below, at or above a limit against an independent scan. Test prior pending work and each internal split.
* Make a summary of a contiguous range identical whether the seller builds it in one pass or combines adjacent pieces. Keep the number of price values per product independent of range length.
* Keep limits on the private device. Recover work across process restarts. Reject missing links and stale acknowledgments without advancing. Keep withdrawal permanent for that device file.

## Non-Goals

Real notifications, background installation, checkout, online transport, publisher authentication and proof of exact discount start are outside this local tool. A seller who skips a change cannot reconstruct it from a schedule. Historical observations cannot certify today's availability. A separate host needs consent and fresh cart, stock, fees and time checks before any display.

## Open Questions

How often do stores record the intervening total, and how many would run the publisher twice? Simulated users cannot answer either question.

## Critical User Journeys

### A missed sale returns

Given a registered book already under budget, when a later summary contains a higher total above budget and ends within budget, the device records one private recheck candidate. A deadline extension or a drop within the same uninterrupted episode creates none.

### Agent failure

Given a committed update, when the agent exits before reading its output, status still returns pending work. A repeated identical input creates no new entry. Explicit acknowledgment clears the current batch only if the saved revision matches. A more recent return replaces older work for that product.

### Interrupted delivery

Given two adjacent pieces, when the first piece is lost the second cannot advance the watch. A trusted host keeps adjacent public pieces and merges the suffix starting at each device's saved observation. Without a compatible suffix it must stop. A withdrawn device will reject further work. A seller cannot authorize a display through this interface.

## Technical Plan

```text
ordered full CSVs -> public ranges -> merge -> one public range
                                                |
private limits + enrolled observation -> local SQLite watch -> recheck only
```

Each range shares its last observation with the next. For each product carry the highest total from the first observation up to but excluding the last, and the final total. Concatenation takes the larger maximum and the later final total. With current total at most the private limit, a maximum strictly above the limit proves a new crossing. This proof also covers the case where only the saved price was above budget. When the entire range is within budget a prior candidate stays pending, with its amount refreshed. When the final price exceeds budget clear it. If several entries occurred, only the currently active one matters. The range cannot generally locate the last high.

All participants use a trusted, single history per series. A series denotes a fixed SKU set with stable variant and market metadata as accepted by the existing CSV importer. Unit prices, shipping fees and active discount deadlines may change. An independent host provides the latest expected revision and complete, ordered seller observations. Require whole-second timestamps in strictly increasing order, no future readings, stable product identities and a stock-qualified shipping-inclusive total on each input. Match the shared observation using the series, ordinal, timestamp, catalog identity, current price map and terms (unit, fee and active end). Bind the complete public summary to a checksum for accidental mix-ups. Same-user trusted files and directories are required. A hostile producer can forge evidence or withhold a row. No code or external URL from a seller is executed.

The seller assigns a positive first ordinal through the build option and supplies files in consecutive order. The builder adds one per sheet. It rejects one sheet alone. The seller guarantees complete inputs inside a piece. The agent detects skipped or overlapping pieces by exact boundary matching. The host supplies the expected latest seller ordinal outside the message. The watch atomically stores it, the checksum and pending work. A replay at that ordinal only succeeds with that checksum and leaves the entire state unchanged, even after acknowledgment. Each batch uses a device-specific receipt tied to the latest ordinal. Acknowledgment requires that ordinal and receipt, clears the entire batch and is idempotent until a later update invalidates it.

## Alternatives Considered

* Start and end dates alone are cheap, but a sale can be extended or an expired cart can retain its discount. The agent needs actual amounts.
* A full event log or the existing Tail recovery supplies stronger start evidence. Retain those paths when exact starts matter. The new path favors small composable ranges and a bounded device record.
* A maximum since enrollment never forgets an old high, so repeated updates can re-alert a continuous discount. Scope every maximum to its named interval.

## Non-Functional Requirements

Use a separate device role and file. Serialize review, acknowledgment and withdrawal locally. Do not migrate existing watches. Deliver a standalone Linux Python 3.11+ zipapp, with no dependency installation. Budgets and output are private. The tool cannot erase external files, old outputs or backups.

## Detailed Implementation Plan

1. Create `tools/lantern_latch_pulse_gap.py`. Reuse the local importer, canonical JSON, strict totals and private device transactions. Validate series, version, fields and checksum. Each endpoint holds a positive observation number, UTC milliseconds and a digest of identity, the price map, terms, series, time and number. Include a separate digest for the price map. Include the stable catalog identity, bound both price maps to the same key set and require the next first endpoint to equal the previous last endpoint exactly. Reject repeated object keys, malformed data, noninteger totals, inconsistent clocks, inconsistent boundaries (including an opening total higher than the maximum), reversed and skipped pieces. Limit each sheet to 4 MiB, a direct build to 64 MiB, up to 2,000 products, each JSON input to 2 MiB and merged length to ordinals 1 through 999999999999. Stream inputs one at a time. A build takes at least two observations.
2. In the same module use a distinct SQLite role with series, identity, last endpoint, current prices, last applied checksum, caps and pending work. Enroll from one export without candidates. A review accepts a matching anchor and independent expected end number. Same revision with same checksum is idempotent. A conflicting replay fails. Acknowledgment requires the current end number and receipt. A device-specific random value distinguishes independent watches and is retained only locally. Withdrawal replaces the whole state with a closed marker and revision. Concurrent consumers may read the same pending work. Proven novelty, recovery and acknowledgment are separate from display deduplication.
3. Create `tools/lantern_latch_pulse_gap_cli.py` with demo, build, merge, enroll, review, status, ack, withdraw and listen. A trusted local host feeds listen one complete line per latest update, consisting of a decimal expected end number, a tab and one summary. Flush after each committed review. End cleanly on EOF. On malformed input stop with a generic error and preserve prior committed state. All private responses explicitly deny sending and display. No background installation or shell callbacks.
4. Package with `optional/lantern_latch_pulse_gap_kit.py`. Add synthetic examples, Korean instructions in `pilot/lantern-latch-pulse-gap.ko.md`, a local entry page and a link from the existing store experiments. Keep earlier kits unchanged.
5. Exercise split and merge invariance, crossing equality, partial chains, withdrawn and mismatched devices, competing updates, input limits, stream restart and crash recovery in `tests/test_lantern_latch_pulse_gap.py` and `tests/test_lantern_latch_pulse_gap_kit.py`. Add the checks to `verify.py`. Report recovery and limits separately from independent WooCommerce and historical price studies.

6. Wire contract. Use Pulse sorted compact ASCII JSON and SHA-256 over that encoding. Envelope fields are `doc` and its digest `stamp`. The document contains exactly `v` (1), `series`, `identity` (importer identity digest), `first`, `last`, `high` and `prices`. Endpoints are [number, milliseconds, digest([series, identity, number, milliseconds, prices, terms]), digest(prices)]. During build include opening amounts directly in the maxima. For one transition the digest of high must equal the opening price digest. For longer pieces compare opening amounts against high on review using saved prices and at each join using the previous final map. An isolated left piece has no opening amounts until supplied by its predecessor or watch.
7. Watch contract. Role `gap-1`. Responses contain status (enrolled, saved, updated, duplicate, acknowledged or withdrawn), through, new (sorted IDs for a just-committed review only), pending (by SKU with total and seen_at, the first revision where this current return was detected), receipt (random 128-bit hex per nonempty update, null when empty), sent and may_display (both false). Status and retry show the saved batch. Keep the last receipt privately for idempotent acknowledgment until the next update or withdrawal.
8. CLI contract. `demo`, `build SERIES FIRST CSV CSV ...`, `merge JSON JSON ...`, `enroll DEVICE SERIES SEQ BUDGETS CSV`, `review DEVICE THROUGH` with JSON on stdin, `status DEVICE`, `ack DEVICE THROUGH` with receipt on stdin, `withdraw DEVICE`, `listen DEVICE` with strict tab framing and LF termination. The publisher emits one envelope. Private replies use one JSON line each.
9. Create `tools/lantern_latch_pulse_gap_template.html`, `optional/lantern_latch_pulse_gap_page.py`, generated `docs/lantern-latch-pulse-gap.ko.html` and `tests/lantern-latch-pulse-gap.test.cjs`. Modify `docs/index.html`, `tests/site-browser.cjs` and navigation docs. Generate `artifacts/OfferWatch-Gap.pyz` with `example/day1.csv` through `day5.csv`, `example/budgets.json` and `START.ko.md` inside only. Verify core split equivalence and restamped contradictions, isolated executable enrollment through acknowledgment with both flags, then offline browser replay and download.

*Drafted with EGM*
