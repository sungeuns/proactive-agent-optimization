# Read one current offer over local MCP

The [server](../optional/stream/catalog-server.cjs) provides one read-only tool, `offerwatch_get`. A trusted operator selects a single local catalog when starting the server. The caller supplies an exact SKU and currency. A successful lookup returns one published payable amount. The price ceiling, authorization, schedule, decision to alert and delivery stay with the caller.

## Run an offline check

Use Node.js 24 on a host that supports the [snapshot reader](../tools/snapshot.cjs) file checks, including `O_NOFOLLOW` and `O_NONBLOCK`. The [stream setup](stream.md#reproduce) installs the locked optional dependencies under `artifacts/stream`. Only initial installation needs packages. From the repository root, run the following with those dependencies already present.

~~~sh
node optional/stream/catalog-check.cjs
~~~

The [check](../optional/stream/catalog-check.cjs) starts actual Node child processes and exchanges MCP messages over standard input and output. It atomically replaces synthetic snapshots in a disposable directory. No HTTP connection, credentials or client configuration changes are involved.

On Linux with Node.js 24.19.0, MCP client and server 2.6.0 and Zod 4.6.7, both protocol versions **2026-07-28** and **2025-11-25** discovered one tool, advertised closed input and output schemas and passed the following checks.

| Test | Observed result |
| --- | --- |
| Two SKUs in the same snapshot | Q returned 700,000 won and S returned 143,456 won. Missing K had no total. |
| Snapshot at least 60 seconds old or dated in the future | Both returned `stale` with a null total. |
| Older version or changed bytes at the same version | Both returned `invalid`. Restoring the previous bytes after a same-version conflict stayed invalid. A higher revision recovered. |
| Replaced stock, price deadline and product set | `sold_out`, `expired` and `unknown` each withheld the total. A subsequent in-stock Q returned 670,000 won on the same connection. |
| Missing file, missing scope, wrong currency or changed scope | All returned `invalid` without disclosing an amount. |
| Eleven malformed calls and an unknown tool name | Fixed rejection text, no catalog path, product description, extra field name or stack trace in the response. No stderr output during either session. |

A separate USD catalog on a new modern connection returned **4,298 cents** for USD 39.99 plus 2.99 shipping. Its price expired after 45 seconds, so the server returned the earlier price deadline. The KRW example reached the 60-second snapshot limit first.

## Connect a local host

The [Python client exercise](catalog-bridge.md) compares a withdrawn quote with and without a second call. The [payload study](catalog-context.md) shows when a cached catalog or a directly selected Product is smaller.

Launch the server with exactly one operator-configured argument pair. Standard output carries MCP frames. A host keeps the process open across calls.

~~~sh
node optional/stream/catalog-server.cjs --catalog /absolute/path/to/catalog.json
~~~

Alternatively, the [client helper](../optional/stream/catalog-client.cjs) launches that process and returns the connected SDK Client. It pins the modern protocol. Pass `{ legacy: true }` as a second argument for the older handshake. Here is a CommonJS example for a host running from the repository root.

~~~js
const { connect } = require("./optional/stream/catalog-client.cjs");

async function readQ(operatorFile) {
  const client = await connect(operatorFile);
  try {
    await client.listTools();
    const reply = await client.callTool({
      name: "offerwatch_get",
      arguments: { sku: "Q", currency: "KRW" }
    });
    const q = reply.structuredContent;
    if (reply.isError || q?.status !== "ready" ||
        q.sku !== "Q" || q.currency !== "KRW" ||
        Math.floor(Date.now() / 1000) >= q.valid_until) return null;
    return q;
  } finally {
    await client.close();
  }
}
~~~

Choose the file and its trusted parent directory outside any model input. Use a directory controlled by the publisher. Configure the host to withhold a decision on transport errors. Keep the same client alive across successive reads to retain revision checks. The example closes after a single call.

## Publisher and caller contract

The UTF-8 JSON file contains exactly four properties. The publisher provides a positive integer `version`, an ISO timestamp `observedAt` with explicit timezone and whole-second precision, a `scope`, and `blocks` containing the supported [Product JSON-LD](../docs/offer.js) objects. The snapshot is limited to 1 MiB and 32 blocks. Use an atomic rename in the same directory, increment the revision on every content change and keep the observation time nondecreasing.

The operator selects **KRW-KR-all-in** or **USD-US-all-in** for one fixed market. This asserts that tax and all mandatory fees are already resolved within item price plus shipping. If the payable total depends on an unresolved destination, membership, tax or coupon, withhold the offer. The adapter cannot independently verify the operator's assertion.

The only arguments are `sku` and `currency`. A SKU is 1–64 ASCII letters, digits, periods, underscores or hyphens, excluding `.` and `..`. The same seven fields appear in `structuredContent` and its JSON text copy. They are `sku`, `currency`, `status`, `version`, `observed_at`, `valid_until` and `total`. Times are Unix seconds. Only `ready` returns a positive total in won or cents. Treat every other status and any error as insufficient evidence for an alert. Recheck permission and the exclusive deadline immediately before display.

The host can query any known SKU in this public catalog. This transport provides no per-SKU authorization, durable revision history, independent checkout confirmation or subscription. Restarting the server resets its in-memory revision checks. The reader remembers a well-formed envelope even if its observation lies in the future. An earlier replacement time is then rejected. Correct the publishing clock and publish a higher revision with a time at least as recent as the last accepted envelope. Wait until that time before expecting a quote.

A recently observed file can still contain a wrong price, and a merchant can withdraw an offer between lookup and display. See the [browser withdrawal controls](markup-browser.md).
