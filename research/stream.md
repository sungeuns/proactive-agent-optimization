# Push over an open MCP connection

A developer with a running client can test a merchant change without publishing a webhook endpoint. The [stream example](../optional/stream/check.cjs) uses the official [TypeScript SDK](https://github.com/modelcontextprotocol/typescript-sdk) on both sides. It tests the experimental [MCP Events extension](https://modelcontextprotocol.org/extensions/events/overview) with push explicitly selected and polling disabled.

This is a separate path from the Python lab's signed webhooks. A stream needs a live connection. It cannot wake a stopped process. For offline agents use a host that can accept and retain a webhook, manage expiry and resume work. Neither example guarantees a consumer saw an alert.

## Reproduce

Use Node.js 24 from the repository root. The optional manifests pin the client and server at 2.6.0 and Zod at 4.6.7. Installation fetches npm packages. The test itself uses a linked pair of in-memory transports with the SDK's serveStdio protocol entry point, so it needs no server account or external endpoint.

~~~sh
mkdir -p artifacts/stream
cp optional/stream/package*.json artifacts/stream/
npm ci --prefix artifacts/stream --cache=artifacts/stream/cache --ignore-scripts --no-audit --no-fund
node optional/stream/check.cjs
~~~

The SDK client pins protocol 2026-07-28. Its events extension confirms support, discovers offer.changed and subscribes to Q. A direct legacy server connection did not advertise this extension. The SDK's modern serving entry enabled it. The script counts the client's actual MCP method names and fails on a poll, an unexpected number of streams, a missed control or a ten-second timeout.

| Change | Agent observation |
| --- | --- |
| A different size goes on sale | The merchant filters it before delivery. |
| Q falls to ₩650,000 at v2 and rises to ₩900,000 at v3 before the first read | The current quote is v3. No receipt. The v3 hint needs no second read. |
| Q falls to ₩680,000 at v4 | A second tool call verifies the new total, stock and expiry. One local receipt. |
| Q falls again at v5 | The one-shot grant is complete. No further read. |
| Cancel the stream and publish v6 | The iterator has ended. No further read. |

On 25 December 2026, the experiment observed **one stream, zero event polls, two current-offer tool calls and one receipt for version 4**. The initial state is supplied by the fixture. The two reads exclude onboarding. The decision check uses the same structured A2A conversion as the [browser example](bindings.md) with a host-selected test peer. The peer is synthetic. No separate A2A transport, remote authentication, public TLS, reconnection or replay was measured.

## Choose a connection

- **Active process with an MCP Events client.** Use push while connected. Track the last observed revision, handle gaps and reconcile once after reconnecting.
- **Cloud task with an available HTTPS receiver.** A scoped, expiring [signed webhook](../PROFILE.md) can deliver while the merchant's page is closed. Confirm the host's exact protocol and user permissions first.
- **A page only.** Use WebMCP to read or prepare a proposal. A long-lived host must take responsibility for the watch.
- **No compatible update mechanism.** State the limitation. If the user permits an extra check, set a bounded calendar check and disclose its blind spots.
