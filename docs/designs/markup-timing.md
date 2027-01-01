# Did two agents check the same price at the same time?

* Author — sungeuns project, pilot drafted by Codex
* Status — Local research design
* Date — 2027-01-01 UTC

## Overview

A shop adds a JSON-LD offer to an otherwise unchanged HTML page. Its agent appears to deliver more of the requested alerts before expiry. The shop wants to know whether one arm simply checked later. This pilot lets an operator inspect the assignment and acquisition conditions beside actual receipts.

## The problem

The [field calculator](../renew-audit.ko.html) accepts receipt logs. Its markup comparison requires the eligibility window to last a whole number of minutes. The [command](../../pilot/paired.md) compares realized read counts. One request before a sale and one during the sale can have the same read count and different outcomes. A three-second sale cannot be represented by rounding to minutes.

## Goals and limits

Keep every enrolled pair in the submitted ledger visible, including incomplete evidence, wrong alerts, controls and unsupported interfaces. Show both success before expiry and exactly one receipt in the full observation period, valid before expiry. Separate request start imbalance, unequal limits, changed source state and missing evidence. Exact means equal UTC instants to the supplied microsecond precision on a shared clock. Completion latency is an outcome, so it must not be matched away.

This is a local diagnostic. Operators must independently fix assignments, reader policy, budget, clocks, consent, price, stock and variant rotation. Compare a plain page with the same page plus markup, without disclosing customer identifiers. The tool cannot authenticate logs, prove randomization, detect pairs omitted from both inputs, verify rendered pages or claim a causal effect. It sends no alerts, makes no network requests and does not persist inputs. Success requires known eligibility and the right SKU and delivered amount during the half-open window, independent of completion time. Outcome labels come from receipt records, never from reads.

## Critical user journeys

A merchant opens a local browser page with a three-second example, inspects the overall and aligned comparisons, replaces the example with a receipt CSV alone, then supplies request evidence for that same trial. A developer runs the same engine on both files with Node. A valid ledger without a trace yields only descriptive results. Unknown receipts stay unknown even with aligned requests. A failing control must be visible even when both positive arms perform well.

## Technical plan

Receipt CSV and optional request CSV → bounded parsing → pair and run checks → independent receipt grading and timing classification → aggregate report. The new entry point reuses the existing browser grader's exact UTC parser and receipt rules. Old tools and existing minute restrictions stay unchanged. A generated local script works in a browser and as a Node command. No installation, remote dependencies or exposure of raw values in errors or reports.

Use the [receipt header](../../pilot/observations.csv), optionally with total bytes. From a common watch registration through the sale's exclusive end, record attempts by run including pre-sale starts, ordinal from one, total attempts, declared limit, start and finish, seller revision, visible content key and page variant. Include failed attempts with an empty finish. The trace must have all ordinals through the declared total. Check the receipt ledger's read count against starts during the sale. Missing, zero or unequal counts cannot qualify. Evidence keys describe a snapshot before parsing. They do not depend on parser success.

Count identical start clocks by ordinal separately. Alignment also requires matching source state, positive counts, read limits, publication clocks, offer context, confirmed responses, plausible order and declared plain HTML versus the same visible HTML with JSON-LD. Report completion skew as a diagnostic. Requiring equal finishes could hide transport overhead.

For sends at or after sale start, require an in-window request to have completed by send time. With no send timestamp, use receipt time as the upper bound. Where a request is identified, check that specific start. Count expired receipts in each group even if a later display check suppresses the alert. Any hypothetical display rule belongs to a separate simulation with an independently supplied deadline.

Report all eligible pairs and a diagnostic aligned subset. Use pairs with both outcomes known for point estimates and all eligible pairs in each group for bounds. Check sends and receipts independently across all runs. A reported send or receipt without permission or after revocation blocks interpretation even with a missing receipt or unsupported partner. Keep the safety counts. Invalid files clear earlier output and prevent export. Reject half pairs, more than one run per pair and arm, unknown joins and impossible timestamps. A run can have multiple distinct receipts. Bound memory with 2 MiB per file and 10,000 records per file. Keep amounts, identifiers, free text, exact times and file names out of reports.

## Alternatives considered

- Rejected by author: inferring a schedule from a single read timestamp on a receipt. It would miss all earlier attempts and silent runs.
- Rejected by author: changing the old minute-based pilot in place. Its prospective endpoints and historical results need to remain reproducible.
- Rejected by author: a network collector. Raw merchant and receipt data should stay inside the operator's existing trust boundary.

## Detailed Implementation Plan

Use the existing parser and grade functions as an explicit build input. Add a timing module in tools, build the downloadable browser and Node file deterministically and check equality in verify.py. Add the browser form, bilingual labels and local example downloads under docs, with a path from the home page. Validate publication paths in tools/publish_pages.py and its tests. Document the data contract and control limitations in pilot, the measured runs in research and the entry points in the two README and RESEARCH files.

Verify exact boundaries and paired bounds against existing sample receipts and the original scorer on whole-minute trials. Include subminute windows, lost requests, disallowed alerts, missing outcomes, delayed responses, changes in snapshot and unequal starts. Independently run an experiment on paired local pages with identical visible text, record a controlled timing imbalance, and compare the full cohort with aligned checks. Test local and project-path browser loading, strict file validation, stale state removal and consistency between the browser and CLI.

*Drafted with EGM*
