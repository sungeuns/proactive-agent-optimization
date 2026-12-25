# An A2A peer can relay a change while the watch stays private

A store-side agent sent **15 messages** through the [official JavaScript SDK 1.3.0](https://github.com/a2aproject/a2a-js/releases/tag/v1.3.0) to a second local agent. The receiver ran its executor 11 times, fetched five current quotes and wrote one local inbox entry for a restock at KRW 685,000. The other ten accepted messages produced the same acknowledgment without an inbox entry. See the [per-message results](../results/a2a.json) and [experiment](../optional/a2a/check.cjs).

## What crossed the wire

The client fetched a card at `/.well-known/agent-card.json`. The test takes the [sample card](../examples/agent-card.json), pins its single interface to a temporary loopback server and declares bearer authentication. The credential is generated for the run. It maps to one relay identity on the receiver. The quote service runs on a second port and never needs the relay credential.

The SDK selected [A2A protocol 1.0](https://a2a-protocol.org/latest/specification/) over JSON-RPC with the `A2A-Version` header. A separate request declaring 0.3 failed the host's version check before reaching the executor. The test covers one-way change references carried by `SendMessage` and a direct message reply. It uses no A2A task, push notification configuration, polling, long-running subscription or transport fallback.

The [PAO binding](../docs/bindings.js) creates a single JSON data part. Valid messages carry only the event name, ID, UTC time, merchant, variant and revision in that part. The source replay cursor is stripped. The receiver alone holds the synthetic user ceiling. The test checks for the exact ceiling digits and cursor sentinel in SDK message and reply bodies. The agent answers every accepted reference with a generic receipt acknowledgment. Message timing, sender identity and the selected product may still reveal information.

### Two envelope differences

The standalone PAO example uses the message ID as its JSON-RPC ID and has no configuration. The [SDK client](https://github.com/a2aproject/a2a-js/tree/v1.3.0/src/client) supplies a positive numeric transport ID and an empty configuration in this setup. The host verifies both, creates a separate view for the PAO predicate and leaves the SDK's request and response IDs unchanged. All other fields must pass the strict binding. The executor checks that the SDK preserved the message after accounting for the server-assigned task and context IDs. A peer using another valid A2A configuration would need an explicit mapping.

## Where the messages went

| Observation | Outcome |
| --- | --- |
| Anonymous peer, wrong variant, invented approval or 300-second-old reference | Four HTTP refusals. The executor never ran. |
| No grant or revocation before delivery | Acknowledged without a quote read. |
| Revocation during the read | One read. The final permission check blocked delivery. |
| Version 2 had been withdrawn by version 3 | The higher price prevented an alert. The version 3 reference needed no further read. |
| Version 5 announced while the quote still showed version 4 | The agent retained the newer hint, ignored a late version 4 and retried on another version 5 reference. Stock was unavailable. |
| Version 6 restock, replay with a different message ID and a later price cut | One quote read and one inbox entry. The grant was spent. |

The 400, 401 and 422 responses are local HTTP admission checks. They do not exercise the complete A2A error model. The ID and configuration checks describe this specific SDK exchange.

## Reproduce

Use Node.js 24 and npm from the repository root. The installation fetches the locked SDK and its single dependency. With a populated project cache, add `--offline` to the install command. Runtime checks only use local sockets.

~~~sh
mkdir -p artifacts/a2a
cp optional/a2a/package*.json artifacts/a2a/
npm ci --prefix artifacts/a2a --cache="$PWD/artifacts/a2a/cache" --ignore-scripts --no-audit --no-fund
node optional/a2a/check.cjs > artifacts/a2a/replay.json
cmp results/a2a.json artifacts/a2a/replay.json
~~~

The two deterministic agent roles share a Node process. The HTTP exchanges, SDK codecs, handler dispatch and current-offer reads are real. Offers, grants, times and revocation hooks are synthetic. One-shot state is in memory and the inbox is local. This experiment cannot establish durable delivery, TLS or cross-organization identity, third-party adoption, commercial assistant support or notification on a device. A catalog publisher still needs a separate way to wake a relay, such as the [connected MCP stream](stream.md). The [linked experiment](webhook-a2a.md) uses this same relay with actual signed MCP webhook events.
