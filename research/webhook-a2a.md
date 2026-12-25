# One verified offer across MCP Events and A2A

A Python merchant sent four signed revisions. A Node client received them with the official MCP Events SDK. It relayed each one with the A2A SDK to a local receiver that checked the shopper's permission and read the current price over MCP. Only revision 4 entered the personal inbox, at KRW 680,000. No event polling or persistent event stream was used.

[Inspect the price changes](../docs/bindings.html#sdk) · [Two recorded runs](../results/webhook-a2a.jsonl) · [Publisher and fixture](../optional/mcp/webhook.py) · [Subscriber](../optional/mcp/subscriber.cjs) · [A2A relay](../optional/a2a/relay.cjs)

## Reproduce

From a trusted checkout, use a POSIX shell, Python 3.10+, Node.js 24, npm and local sockets. The first command fetches pinned dependencies into four disposable directories under artifacts. It replaces the local node_modules inside those directories and disables package lifecycle scripts. Use the second command for later runs with the installed packages. To reinstall using the populated npm caches only, use the third command.

~~~sh
sh tools/check-sdks.sh --install
sh tools/check-sdks.sh
sh tools/check-sdks.sh --offline
~~~

The [runner](../tools/check-sdks.sh) also checks [both MCP handshakes](mcp-client.md), [Standard Webhooks and CloudEvents](interop.md), [connected streaming](stream.md), and [15 separate A2A sends](a2a.md). It compares both A2A reports byte for byte. Keep the optional dependencies in the lab. The CloudEvents dependency warning is documented in its reproduction notes. To run only the linked test with the MCP and A2A dependencies installed, use `python3 -B -m optional.mcp.webhook -v`.

## Trace the normal route

1. The 2026-07-28 client discovers the webhook event and reads Q at KRW 1,000,000. The ledger belongs to the Python process. A private control pipe synchronizes the fixture. HTTP carries discovery, subscription, verification, events, A2A messages, price reads and cancellation.
2. Two grants on Q use separate SDK-generated secrets. Both signed endpoint challenges succeed. The second grant is cancelled. The first reconciles the price after registration. A change on S queues nothing. The merchant accepts only the pinned loopback callback. It never connects to a URL supplied by the RPC caller.
3. At revision 2 the merchant offers KRW 650,000. A changed copy of the signed bytes gets HTTP 401. An identical replay gets HTTP 200. The SDK yields the event once. Revision 3 withdraws the discount before the recipient verifies it. The live price is already KRW 900,000, so the agent stays silent. The queued revision 3 hint requires no additional read.
4. Revision 4 passes the inventory, delivered price, freshness and permission checks. A final drop to KRW 620,000 at revision 5 cannot spend permission again. The SDK delivered four references, the A2A executor ran four times, and the merchant observed four price reads including the two setup reads. One local receipt was recorded.
5. The first grant is cancelled. The merchant reports zero active subscriptions, zero stored signing keys and no outstanding sends. A further change queues nothing. All four outbox rows are accepted.

The PAO price decision is deterministic. The two agent roles share one Node process, an MCP connection and a controlled clock source. They exchange real A2A HTTP messages with a temporary credential. A synthetic price limit is checked for absence from transmitted data. The monitor and receiver share a process, so this is a message-content check. It cannot establish confidentiality between separate organizations.

## Cancellation failure

We made the merchant return HTTP 503 on the first unsubscribe. The local SDK loop ended, the cancellation promise resolved, and a client error was reported. The response observer detected the failure. The merchant still had one live subscription. A subsequent change reached the stopped listener and got 503. No A2A execution, new quote read or receipt followed.

The test explicitly repeats the idempotent stop through the official client, using the same event name, arguments and pinned callback URL. The merchant returns success. The test inspects all outbox rows, including retries that are not due. It finds one cancelled row, no pending row, no active subscription and no stored signing key. The next publication queues nothing. This covers one transient JSON 503. A durable recovery queue, extended outages, process crashes and cleanup after account disconnection need separate work.

## Why the old probe could read prices but missed subscriptions

The [OpenAI plugin integration](https://developers.openai.com/plugins/build/mcp-events) describes the events capability directly. The [MCP Events extension](https://modelcontextprotocol.io/extensions/events/overview) uses an extension identifier. The Python merchant now advertises both on modern discovery. The legacy handshake retains the original declaration. Clients that send an event name mirror must match the body, and the extension's named request needs this header. The [official SDK](https://github.com/modelcontextprotocol/typescript-sdk/releases) sends a callback URL alone for the unsubscribe target. We accept that shape alongside the existing webhook mode, retaining the scope and pinned URL checks. Creation still requires a mode and signing key.

## Limits

- MCP TypeScript packages 2.6.0 and A2A JS 1.3.0 ran against synthetic data on 25 December 2026. This is a version-specific interoperability test. The [Events extension](https://github.com/modelcontextprotocol/ext-events) is in beta.
- The 60-second test deadline belongs to the agent. This SDK path did not send the lab's optional deadline metadata or a requested lease duration. The publisher can grant up to seven days and the SDK can refresh. Both runs closed explicitly. An abandoned host needs a separate cleanup plan.
- The merchant outbox is durable. The SDK subscriber and relay store decision state in memory. A 2xx webhook acknowledgment can precede relay execution. A crash in that interval can lose the alert. This experiment does not certify crash recovery or exactly-once delivery.
- Only the local test uses HTTP on loopback. The lab has no hosted provider, real merchant, human observer, purchase, device push, production HTTPS or OAuth. Do not publish the test servers.
