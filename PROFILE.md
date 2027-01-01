# PAO Offer Watch 0.2

**Proposed interoperability profile · 25 December 2026**

**Implement the [portable 0.2 contract](docs/spec/0.2/PROFILE.md)** · [Merchant](https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/?lang=en#merchant) · [Agent](https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/?lang=en#agent) · [Check your messages](https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/?lang=en#check) · [Machine-readable index](docs/offerwatch.json)

The versioned contract defines the portable change and quote messages, acceptance rules and single-observation decisions. This document describes the original reference lab, transport experiments and lifecycle suite. Its fixed merchant `demo` is one binding of the portable alias. Keep the lab's internal negative controls separate from the public KRW quote. The portable kit release is 0.2.0. [The versioned materials](docs/spec/0.2/README.md), their corresponding ZIP and the [installable SDKs](sdk/README.md) carry Apache-2.0.

A user may want a queen mattress only if it costs at most KRW 700,000 with delivery. A merchant knows when a specific offer changes. The assistant knows whether to interrupt the user. These roles can exchange a small change reference without exchanging the buyer’s budget, messages or personal history.

This document proposes a decision rule and evidence format. It does not have standards body endorsement. Version 0.2 targets single-merchant, one-time price and restock requests. The [transport crosswalk](research/standards.md) records upstream sources and maturity. The [example bindings](research/bindings.md) describe which parts run today.

The local [shared subscription](research/fanout.md) and [reconnect batch](research/recovery-batch.md) experiments are optional host behavior outside the 0.2 conformance suite. Neither grants permission to alert a shopper.

The [weekly recovery exercise](examples/resume/CONTRACT.md) uses a separate preview snapshot and Unix milliseconds. Its Go seller and Node.js reader test a private price check after an outage. The result is outside the 0.2 suite and cannot authorize delivery.

## 1. Interoperability contract

An implementation can adopt one role. Report each role separately with the protocol, revision, test date, scope and evidence. A missing interface is unsupported. An inaccessible app or unobserved receipt is unknown.

| Role | Input | Output | Evidence |
| --- | --- | --- | --- |
| Publisher | Committed change to one variant | One versioned hint per scoped subscription | Commit, event and attempt times |
| Reader | Known merchant and exact variant | Authoritative current offer or an explicit failure | Revision and observation time |
| Personal agent | Explicit authorization, hint and read | One local receipt or silence | Permission and local decision log |
| Delivery observer | User-controlled notification channel | Received, verified silence or unknown | Separate observation timestamp |

The actor who displays an alert must enforce consent again at the last boundary they control. A webhook acknowledgment, agent wake-up or merchant page view cannot establish device delivery. A response time measured between two lab services is not end-to-end latency to a shopper.

## 2. Authorization and setup

1. A page can propose a variant. Only the trusted user surface can create an active watch. Viewing, asking for a recommendation, sharing a preference and calling a page tool are separate from granting permission.
2. Record the exact merchant, variant, local quote context, currency, ceiling in integer minor units, kind, expiry, one-shot limit and a fresh opaque grant ID. The lab has one merchant, region and user, with KRW totals. Region, eligibility, required tax, fees and shipping must all be resolved for the same quote context. Reject unknown charges or mixed currencies.
3. Read a baseline. Require a valid, higher price for a price-drop watch, or an unavailable baseline for a restock watch. If the product already qualifies, return current information directly. A restock watch means the first later in-stock quote within budget. No inferred consent and no implied purchase authority.
4. Provision a separate callback key for each grant. Subscribe to the exact SKU using the opaque grant ID. Budget and local preference fields do not travel in the subscription. The publisher learns that this client monitors the SKU. Call patterns can still reveal interest.
5. Verify the endpoint before sending offer data. Ignore pending grants for delivery and retry transient activation races. Reconcile current state once at registration. Activate and decide atomically. A change that both starts and ends inside setup may still be missed.
6. Revoke locally first. Stop downstream delivery even when remote cleanup fails. Request idempotent unsubscribe, report cleanup failure and repeat or wait for expiry. Use a fresh grant, baseline and signing key on re-enrollment.

## 3. Change and quote formats

Example signed body carried by the [OpenAI-documented MCP Events subset](https://developers.openai.com/plugins/build/mcp-events). The example timestamp is illustrative.

~~~json
{"eventId":"evt_01","name":"offer.changed","timestamp":"2030-01-01T00:00:00Z","data":{"merchant":"demo","sku":"Q","version":2}}
~~~

The only interpretation is “check whether this revision changes eligibility.” Keep content free of action instructions, customer identifiers, tracking URLs and unverified prices. This profile uses UTC timestamps with whole seconds. IDs and SKUs contain 1–64 ASCII letters, digits, dots, underscores or hyphens. Exclude the single and double dot path segments. Use opaque local aliases where real merchant identifiers exceed that format. Offer versions increase within a merchant and variant. Retransmit the same event ID and body under a fresh signing timestamp. Reject an ID, subscription or scope mismatch.

Read the quote from the merchant endpoint configured at onboarding. Never follow an event-supplied destination. [OpenAPI fixture](examples/openapi.json) documents GET /offers/{sku}. Example response with an exclusive expiry in Unix seconds follows.

~~~json
{"merchant":"demo","sku":"Q","currency":"KRW","total":700000,"stock":true,"version":2,"valid_until":1893458700}
~~~

The total is positive, all-inclusive and representable as a safe integer. Stock is boolean. Readers must refuse expired quotes and suppress conflicting or unverifiable claims. The local publisher represents its own authoritative ledger. When the page and event share a stale database, a second page read is insufficient. Test against a distinct checkout quote or merchant ledger before using real customer notifications.

## 4. Decision boundary

Accept a candidate only after authenticating the transport, checking the event scope and consulting the local grant. If the stored revision is already at or beyond the hint, suppress it. A snapshot behind the hint can be retried. A newer snapshot supersedes a stale hint. Verify the same SKU, stock, currency, total and both exclusive deadlines. A qualifying observation is useful only if the watch is still active at inbox commit.

The reference agent commits its revision, delivery identity and inbox row in one SQLite transaction. A unique per-watch inbox key stops repeated delivery across retries. The local HTTP publisher and read-to-commit section share a lock. For distributed deployments an update can still occur after the read. State the exact observation time, limit staleness, and re-price before any later transaction. A separate device sender needs an idempotency key and its own revocation check.

An accepted decision produces a generic response for both silence and an alert. Completed watches ignore further hints and return the same acknowledgment through lease expiry. A short lease limits this overhead. An explicit cancellation stops the publisher as well. Do not infer user action from a successful response.

## 5. Transport bindings and local limits

| Binding | Implemented boundary | Outside this release |
| --- | --- | --- |
| MCP Events | Authenticated initialize or server/discover, tools/list, tools/call, events/list, events/subscribe and events/unsubscribe. Per-grant signed verification and webhook over pinned loopback HTTP. | Full MCP server compliance, externally routable TLS, key rotation with overlapping signatures, challenge caching, provider onboarding and hosted credentials |
| MCP Events push | [Official server and client SDKs](research/stream.md) on an in-memory connection with explicit push, filtering and cancellation | Offline wake-up, remote peer authentication and recovery after disconnect |
| WebMCP | Current-offer read and watch proposal, page-lifetime cleanup, feature detection | Durable background subscription or automatic permission |
| Poppy 1.0 | Validate the example discovery path and resolve one same-origin OpenAPI quote reader | Live session signatures, OAuth, proposals for push |
| A2A | [SendMessage over local HTTP](research/a2a.md) with a pinned peer and temporary bearer credential | Independent identity systems, public TLS, task lifecycle or A2A task push |
| CloudEvents 1.0 | [Structured JSON](https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/formats/json-format.md) conversion with a pinned source and exact reference round trip | Broker deployment and peer authentication |
| Polling, schedule, hybrid | Controlled comparative experiments | Automatic scanning of arbitrary sites |

The Python merchant advertises the OpenAI-style events capability on both handshakes. Modern discovery also lists `io.modelcontextprotocol/events` under extensions. In the [linked SDK check](research/webhook-a2a.md), the client subscribes over HTTP and receives a signed webhook before an A2A relay. A URL-only unsubscribe target is accepted for the same grant, SKU and pinned URL. Confirm remote removal independently of local cancellation.

The merchant supports a legacy initialize handshake and a [2026-07-28 discovery subset](https://modelcontextprotocol.io/specification/2026-07-28/server/discover). The read-only get_offer tool accepts exactly one sku. It returns structuredContent with the current regional KRW quote or isError for a missing, expired or unsupported quote. The legacy protocol alone cannot support Poppy's MCP requirements. The example Poppy descriptor lists OpenAPI. Before an actual session, follow [issuer discovery](https://personalagentprotocol.org/docs/1.0/spec) including protected resource metadata. An absent auth property does not prove that no issuer exists. Stop on inconclusive authority.

For ordinary notifications any 2xx response is an acknowledgment. Verification additionally requires a matching challenge echo. Recheck an outbox item's age and grant before dispatch, including after delays in the same batch. A receiver must still reject withdrawn or expired authority once a message is in flight. The [SDK reproduction](research/interop.md) accepts the equivalent .000Z spelling of a whole-second CloudEvents timestamp after authentication. Nonzero fractions stay outside this binding.

The reference callback is pinned to the operator's loopback port. The recipient checks Standard Webhooks v1 HMAC over exact bytes, a 60-second signing window, and an occurrence age in [0, 300) seconds. Four delivery attempts allow 1, 2 and 4 seconds of backoff. No replay cursor is offered. Local leases last at most seven days. This lab uses a stricter age boundary than the 30-minute experimental sensitivity model. The model and the wire implementation have different purposes.

Do not expose this teaching server to the public internet. It uses disposable secrets and plain local SQLite files. It has no production account isolation, TLS, key vault, callback registration service, rate controls or device channel. Keep non-public records in protected storage outside the repository. For a production adapter require authenticated users, per-resource authorization, audited egress destinations, encryption, bounded retention, observability, rate limits and tested data deletion.

### Local reader and lease checks in the 0.4 implementation

The public regional GET and both MCP tool variants require the same current KRW quote. The authenticated lab-only revision path can carry expired or out-of-region state so the recipient can retire stale prices. It never represents a payable quote. Keep the highest authenticated, in-scope change revision for each local grant. At inbox commit, reject any snapshot behind that revision, including after a failed read or restart.

The local client sends an optional absolute grant end in Unix seconds under the experimental metadata key `pao.example/leaseExpiresAt`. A publisher that supports it honors the earliest grant cap it received for that identity even on a refresh missing the field. The relative TTL starts before callback verification. A legacy-only publisher may have only a relative TTL. The recipient always enforces its own deadline. See the [reproductions and limits](research/handoff-fixes.md).

## 6. Compare your implementation

Run these commands from the repository root.

~~~sh
python3 -m pao.demo
python3 -m pao.conformance
python3 -m pao.conformance --json > local-counts.json
python3 -m pao.conformance --compare local-counts.json
~~~

[The 18 fixtures](examples/vectors.json) start at version 1 with Q at KRW 1,000,000. Restock cases start out of stock. The watch is authorized only where approved is true. TTL is 60 seconds. Steps advance the clock only when explicitly requested. Updates use the step index plus two as the version, with zero-based indexing, and expire after 600 seconds unless marked expired.

| Step | Meaning |
| --- | --- |
| price, restock | Publish an in-stock Q at the stated total and dispatch |
| queue, flush | Publish without dispatch, or deliver pending messages |
| sold, sibling, usd, expired | Publish with no stock, SKU S, wrong currency, or a quote expiring now |
| advance, revoke | Advance by seconds, or withdraw local permission before unsubscribe |

Dispatch remaining pending messages after the last step. An independent runner writes one JSON object mapping every case ID to its nonnegative integer inbox count. Missing rows, extra rows and mismatches fail the comparator. Use only opaque fixture IDs. Publish the adapter version and raw counts. Passing this decision suite says nothing about provider certifications, delivery reach or human satisfaction.

### Additional suite with hidden answers

The original 18-case CLI stays stable. The extended suite assigns opaque IDs to those 18 cases and three new cases and removes all answer fields from the input. IDs and ordering are deterministic. This is a safeguard against accidental use of labels. It cannot prove that a developer has never seen the answers.

~~~sh
mkdir -p artifacts
python3 -B -m pao.conformance --blind > artifacts/inputs.json
node examples/decision.cjs artifacts/inputs.json --revisions > artifacts/revisions.json
python3 -B -m pao.conformance --blind --revisions --compare artifacts/revisions.json
python3 -B -m pao.conformance --blind --revisions --json
~~~

[Go](optional/go/README.md) accepts the same input on stdin. For counts, omit --revisions on both sides. To compare actual observations, return an array of observed offer versions in inbox order for each ID. An empty array means silence. A wrong version fails even if the receipt count matches. The 21 inputs yield eight one-shot receipts and thirteen silent windows.

A queue step changes the live Q quote immediately to an in-stock KRW offer. It holds the signal. Every other offer update, including sibling, expired, sold and usd, dispatches all pending signals after updating the ledger. Flush drains all pending signals. Advance and revoke only change local state and time or authorization. Dispatch again after the last step. Each step, including a non-price step, consumes its position in the version sequence. For a qualifying hint, look up the newest live revision of the exact SKU. A valid newer snapshot advances the seen revision even when stock, currency, total or expiry suppresses a receipt. A restock watch with an unavailable baseline may first qualify after stock returns if a later correction brings the total within budget.

| Extra scenario | Correct evidence |
| --- | --- |
| Queue a discount at 650,000, change to 900,000 and flush | Silence. The old discount was withdrawn. |
| Repeat the withdrawal, advance one second, then offer 699,000 | Only version 6. A receipt from version 2 would be stale. |
| Restock at 710,000 and later reduce to 699,000 | Only version 3. |

## 7. Evidence and adoption

Measure from the instant the authoritative offer is actually usable. Report eligible windows, timely hits under 15 minutes and before expiry, all hits before expiry, invalid and duplicate receipts, negative windows with an alert, unauthorized receipts, unknowns, reads and callbacks. Distinguish denied registration from missing evidence. Retain a negative result when a delivery channel does worse than a simple calendar. A site can implement a revisioned reader first, then add transport once a partner has a working subscriber.
