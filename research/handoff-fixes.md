# What a second run found after the original suite passed

A separate coding agent unpacked the 0.3.0 archive and reran the original checks. The published 18 decision cases and 21 cases without answers passed. New inputs exposed additional differences. This was internal project work. An independent external developer reproduction remains open.

## Current price and invalidation history

The public GET operation had returned HTTP 200 for an expired or USD offer while the regional MCP tool rejected it. Both paths now use one check. An unknown, expired or unsupported quote is unavailable. The GET returns 404 without an amount. The tool returns an error without structured offer data. An out-of-stock KRW quote is still useful evidence and can be returned with stock false.

The agent still has to learn that the old eligible price is gone. An authenticated, lab-only revision read carries that evidence. It is excluded from the public OpenAPI descriptor. It can advance the local cursor through expired or out-of-region state without alerting. The [contract tests](../tests/test_quote_contract.py) check both RPC versions and compare GET at one second before expiry and exactly on the boundary.

## One permission, two clocks

In the original, completing a challenge one second late moved a 60-second publisher lease to second 61. A callback could be dispatched at the exact end of the shopper's grant. The receiving agent rejected it. The publisher now measures the requested TTL before the challenge and rechecks inside the database write. The PAO client includes an absolute Unix second using the experimental metadata key `pao.example/leaseExpiresAt`. The publisher persists the earliest explicit cap per subscription. An older refresh without metadata can no longer extend a previously capped permission. A fresh grant uses a fresh identity.

If the entire legacy conversation lacks an absolute cap, a remote publisher can only enforce the relative lease it sees. The user agent must still enforce its own hard deadline. Do not assume a provider recognizes the local metadata. The [OpenAI event lifecycle](https://developers.openai.com/plugins/build/mcp-events) documents relative TTL and subscription renewal.

## A newer hint followed by an older price

A synthetic [seat-opening test](seats.md) suggested a question for price watches. The merchant committed a discount at revision 2 and withdrew it at revision 4. The reader was still serving revision 2. The signed revision 4 notification arrived first, followed by revision 2. The old receiver requested a retry for 4, then recorded the withdrawn 2. The [reproduction](../tests/test_version_order.py) now returns a retry for both while the read trails 4. After catch-up, 4 produces silence. Revision 5 can legitimately produce the first alert.

Store the largest authenticated in-scope hint separately from the last resolved revision. Check it again inside the receipt transaction. It survives a failed read and restart. This assumes monotone versions from a trusted publisher. A permanently missing revision can block alerts. The bounded retry policy can still miss a sale.

The [reconnect replay](reconnect.md) reclassified 24 reads in each fixed-return panel and two in the varied panel from duplicate to behind. No receipt, cost, timing or control outcome changed. The [language comparison](conformance-delta.md) describes separate numeric and approval fixes.
