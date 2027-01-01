# A shared file that a returning watch can resume

* Author — sungeuns (repository owner), prepared by Codex
* Status — Proposed for local evaluation
* Date — 2026-12-28

## Overview

Publish one file of consecutive price summaries. A watch checks only the part it missed and commits one result for the latest prices. A shop can cache the same file for customers with different budgets. An independent host decides when to fetch it.

## The Problem

A lost push can hide a discount. Polling current prices can also miss a return to yesterday's price. Today a seller or host must assemble a separate [Gap summary](lantern-latch-pulse-gap.md) for each starting point. Sending every missed observation as a fresh alert can surface an expired offer.

## Goals

* Reuse existing summaries, private enrollment, pending checks, receipts and withdrawal.
* Accept the whole file or an exact continuation. Detect a stale tip or changed committed prefix before changing a watch.
* Match a single review of all unseen summaries, including silence for a rise and fall that ends above budget.

## Non-Goals

The offline tool does no fetching, scheduling, notification or checkout. It cannot guarantee seller completeness, consent, availability, delivery before expiry or an authentic latest revision. The host must establish those separately and check the current cart. A public file reveals product prices. A request can reveal interest in a catalog and a byte position.

## Open Questions

What fraction of all observed entries into budget remain live at the first successful hourly check, including a mandatory weekly close, when push and pull both fail for one day in five? Measure on observed price histories and count requests, transferred bytes and actual displays separately.

## Critical User Journeys

1. A seller appends one summary when a comparable offer changes. Two watches with different budgets use the same file. Only an active new crossing produces a pending cart check.
2. A watch resumes from a saved byte position after a missed delivery. A truncated response changes nothing. A retry with the complete file shows pending work without creating another check.
3. A watch enrolls at a later known boundary. It can start from the full file without replaying earlier deals. A withdrawn watch stays closed.

## Technical Plan

Seller exports → existing build or events → canonical summary lines → seal at source → trusted latest token and cacheable file → sync on device → pending checks → host validation and durable handling → existing ack.

Each record is one canonical ASCII Gap v1 envelope followed by LF. The seller concatenates lines with shared end and start observations. The identity, time and sequence must match at every boundary. The summary retains the highest total before the final observation and the final prices. Combining maxima and keeping only the newest final price avoids reviving deals that already ended. The [merchant journal](lantern-latch-pulse-gap-events.md) retains the source assumptions.

Use seal to validate a complete source file. It emits a single text token with the last ordinal, exact byte count, record count and a rolling digest of the ordered summary stamps. The host obtains that current token from a trusted route independent of the received body. A digest identifies content. Anyone able to replace both inputs can forge the pair.

The watch keeps the latest token with the pending checks in the same local SQLite transaction. Its byte count is the next zero-based offset. A full read verifies the stored prefix. A continuation extends only the exact stored token and must start at the saved offset. Both must reach the trusted latest token. The first sync needs a complete file and an enrollment boundary. On restart the host reads the cursor before requesting a suffix. If a server sends the whole file, use the full read path. If a race invalidates an offset, read the cursor again. Never treat an unchanged response as permission to display.

After taking the write lock, recheck withdrawal, the current cursor and enrollment. A saved prefix must match by token at its exact byte boundary. Reject a shorter file, equal-size divergence and any stale continuation. Only the host can detect that a matching file and token are both outdated on a first read. Once sync commits a token, reject single-range review and listen on that watch before mutation, including on retries. Switching requires a separate enrollment.

An active new crossing means a high strictly above the local limit followed by a final total at or below the limit. Hold the current total for each unacknowledged check, remove it on a rise above the limit, and replace its observation ordinal on a new crossing.

## Non-Functional Requirements

Cap each file at 16 MiB, 4,096 records and each summary at 2 MiB excluding LF. Reject overflows and noncanonical lines. Read bounded input before the transaction, validate before mutation and fold one record at a time. Publish files atomically outside the tool. Keep prior files for recovery. If a series reaches the cap, stop publication and retain the last trusted version. Rotation needs a separate explicit enrollment. Keep device files private and avoid mixing single-range updates with file sync on one watch.

## Alternatives Considered

A custom server can assemble an exact response per watch but needs to serve individual start points. Replaying every missed summary can issue checks for already ended crossings. A compact event log may use fewer bytes but requires separate validation of active terms at every boundary. This trial keeps the established Gap format to test reuse.

## Detailed Implementation Plan

1. Add tools/lantern_latch_pulse_gap_board.py. Parse decimal fields without leading zeros and a lowercase 64-digit hex digest joined with dots in the order above. Start with 64 zero digits and fold each stamp using p.digest of the pair [previous, stamp]. Require gap._unpack, exact re-encoding and gap._joinable across records. Accept only LF. Bound reads even if there is no newline. Create this module. Call gap._joinable with the saved state and first unseen document before any folding, even on suffix reads.
2. Add seal FILE, cursor DEVICE and sync DEVICE TOKEN [OFFSET] to [the CLI](../../tools/lantern_latch_pulse_gap_cli.py). Sync reads stdin. Omit offset for a complete file. A positive offset requires an existing cursor. A zero-length suffix is legal only at the same verified tip. An old suffix fails on a moved cursor. Cursor returns the saved token and offset, with null and zero before first use or on withdrawal. Modify main to dispatch seal before device lookup, and handle sync and cursor before the withdrawal branch. Cursor returns status (saved or withdrawn), through, token, offset, sent and may_display. Both permission flags stay false. At enrollment on the last boundary, return saved with null receipt. Duplicate reads including an empty continuation return duplicate with the current pending list and receipt.
3. In the new module reuse [p.locked](../../tools/lantern_latch_pulse.py) with the [Gap role](../../tools/lantern_latch_pulse_gap.py). In the Gap review function, reject state containing a board token after the withdrawal check. Add a board token to live state on sync. If absent require an unused enrollment (null stamp, null receipt and empty pending set) with matching series, catalog and exact initial or intermediate edge including hashes and totals. At the last edge save the token with no new work. Otherwise compare the saved full prefix token or start at the exact saved offset. Reject an ordinary review that moved the ordinal beyond the stored token when resuming. Reuse _advance and _reply once, update last, prices, through, stamp and receipt like review. Stamp the combined unseen summary with p.digest. Create a fresh 16-byte random hex receipt if any pending work remains, otherwise clear it. Duplicate full reads preserve receipts. An acknowledgment clears pending work. Withdrawal erases the token with the state.
4. Include the module in [the builder](../../optional/lantern_latch_pulse_gap_kit.py) and document in [the pilot](../../pilot/lantern-latch-pulse-gap.ko.md). Add tests/test_lantern_latch_pulse_gap_board.py covering byte parity, restart, repeated deliveries, late enrollment, mutation, invalid offsets, rollback and limits. Rebuild the offline page, run CLI examples in a new folder and check Python and browser regressions. Evaluate cadence and transfer separately in research/lantern-latch-pulse-gap-board.ko.md. Modify the CLI, builder, pilot and Gap core. Recreate docs/lantern-latch-pulse-gap.ko.html and create the board test and report. Assert rejected review and listen leave token, pending work and receipt intact, including on retry. Verify a later valid sync succeeds. Reject a wrong series, bad first high or edge even if a later maximum covers it. Reject cumulative overflow across suffixes. Compare pending records and new IDs with a merged review. Run python3 -B -m unittest tests.test_lantern_latch_pulse_gap_board and node tests/lantern-latch-pulse-gap.test.cjs.

*Drafted with EGM*
