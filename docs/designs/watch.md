# Proactive Agent Optimization for time-limited offers

**Status** Proposed, December 25, 2026. **Design draft** PAO contributors.

## Overview

A shopper leaves a store. A merchant wants to signal a price change without learning the shopper's budget or making their assistant scan a site all day. The assistant should interrupt the shopper only if today's delivered price and stock satisfy an active request.

## The problem

A price tracker sees a page. A personal assistant needs a reliable way to learn that the page changed, verify the right variant, and respect a cancelled request. A webhook response tells us only that a service accepted a message. A vendor could send stale or misleading messages. Polling misses short windows and consumes requests during idle time.

## Goals

Measure authoritative reads, unique useful receipts, late and missing alerts, duplicates and unauthorized alerts separately. Demonstrate zero periodic product reads during idle time. Reproduce a change over real local HTTP without a browser tab staying open. Support one-shot price watches and back-in-stock watches, cancellation, expiry, duplicates, out-of-order updates and restart. Publish a compact profile and test fixtures usable by different agents.

## Non-goals

This first reference implementation is a controlled local interoperability lab. It does not process payments, handle production credentials, authorize arbitrary URLs or certify any commercial service. A separate pilot requires a permitted account, tenant authentication, protected storage, TLS and actual recipient observations.

## Critical journeys

1. A visitor compares a mattress. A page tool returns the current offer and a proposed watch. A trusted user action grants a new, time-limited watch for queen-size variant Q at or below KRW 700000 delivered. Browsing alone creates no watch.
2. The store commits a changed product and an outbound hint atomically. An agent verifies the signed hint and consults current merchant state. A matching watch receives one local inbox item, even on retries. Shopper criteria stay local.
3. The user revokes the watch. New deliveries stop at the agent as soon as the local cancellation transaction commits. An earlier queued hint grants no right to notify. Expiry uses the same exclusive upper boundary.

## Technical plan

Merchant state → transactional outbox → authenticated webhook → agent-owned SQLite inbox and policy → separate evidence report.

The lab binds two HTTP servers to ephemeral IPv4 loopback ports. The receiver is fixed by the harness. An authenticated MCP Events subset exposes catalog, subscription and cancellation, with a signed random challenge on registration. The merchant publishes only a product-scoped version hint. The receiver verifies its signature, timestamp, event ID, known subscription, scope and version. Every successful signal is checked against an authoritative snapshot. Unknowns, stale data and malformed prices cannot trigger alerts. RPC and publisher administration have separate random credentials. No host supplied by a client is contacted. The private local HTTP exception never extends to a remote callback.

The agent stores an immutable watch ID, merchant, variant, currency, price ceiling or restock condition, expiry and grant state. A receiver transaction rechecks permission, validity, stock, sequence and total at the decision boundary, inserts at most one durable inbox receipt per watch and completes it. If verification fails transiently the sender retries with the same event ID within bounded attempts and lifetime. There is no speculative alert. An obsolete delivery cannot activate a new grant. A deployment must suppress queued notifications again at actual send time.

WebMCP exposes read and proposal operations only. Poppy discovery points to an OpenAPI surface, without assuming native push. An A2A data exchange can forward an opaque event reference while leaving consent and verification with the receiving agent. Missing transport support must be reported. A bounded polling baseline is measured separately. No event content is executed as instructions.

## Evidence and transport boundaries

Run node experiments/replay.js for the OfferWatch Bench baseline. Replay the same 45-minute authorized opportunities and the same start offsets for all policies. Count exact variant and delivered total, in stock and before both deadlines. A receipt at minute 15 is late for the 15-minute target. After expiry it is invalid. A confirmed empty inbox is a miss on a positive window. An inaccessible inbox is unknown. A local inbox proves a durable decision only. The pilot separately records any human-visible receipt.

The receiver generates a unique opaque grant token per watch. Each subscription covers one grant, variant, callback and authenticated principal. The receiver first snapshots the variant version and stock. Subscribe then establishes delivery for future changes. Reconcile the snapshot once immediately after registration to close the setup gap. Regrant always starts from a fresh snapshot and a fresh key. A delivery cannot cross grants or authorize itself. Restock requires a known out-of-stock baseline followed by an in-stock observation. A change wholly contained within the setup gap can still be missed.

The MCP Events lab subset uses JSON-RPC initialize, events/list, events/subscribe and events/unsubscribe, signed verification challenges and offer.changed data with merchant, sku and version. See the [OpenAI MCP Events guide](https://developers.openai.com/plugins/build/mcp-events) for the upstream wire contract. The lab runs this exchange over fixed local HTTP. It does not implement cloud onboarding. WebMCP tool registration and A2A data handling run in a separate JavaScript example. Poppy and OpenAPI are illustrative discovery fixtures. Record an unsupported capability separately from failed delivery.

## Alternatives considered

A new universal delivery protocol would duplicate existing transports. Use a domain profile with replaceable bindings. Browser-only delivery stops after navigation. Use independent receivers. Per-user price filters can expose private budgets. Publish only scoped changes at the cost of additional verification reads. A production broker could handle fan-out, but it is unnecessary for a reproducible two-party test.

## Open questions

Which providers permit a live watch test, and which expose a receipt that can be distinguished from a scheduled run? How often do merchants provide a trustworthy delivered total for a specific region? A failed preflight remains unknown until verified.

## Detailed Implementation Plan

Create pao/core.py for durable merchant, watch and evidence transitions. Implement the signed transport in pao/http.py and a local walkthrough in pao/demo.py. Add tests for lifecycle and delivery failures. Add WebMCP controls and a documented mapping for Poppy, A2A and OpenAPI. Keep the original OfferWatch Bench as a baseline. Generate expanded observations with paired scenarios and disclose all simulation assumptions. Document product evidence, conformance levels, local setup and release gates. Re-run from a clean Git tree and compare deterministic files. Keep personal work and identifiers outside version control.
