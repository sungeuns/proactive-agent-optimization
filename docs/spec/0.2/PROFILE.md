# OfferWatch 0.2 · Single-offer change and verification

**Proposed implementation profile** · Identifier `pao-offer-watch/0.2` · Artifact release `0.2.0` · [Apache-2.0](LICENSE)

A merchant signals a change. A personal agent checks a current, delivered price against a watch the user explicitly approved. A third party can implement either role. No central service, particular model or transport is required. This is a community proposal, with no standards-body endorsement. Start with the [kit](README.md) or [manifest](manifest.json).

## 1. Agreements

MUST, MUST NOT, SHOULD and MAY have their usual meaning under [BCP 14](https://www.rfc-editor.org/rfc/rfc8174). Sections 1–5 define the wire messages and behavior. Section 6 defines an offline test interface. A schema validates a message shape. Implementations also check the rules below.

Before activation peers MUST agree on the exact profile identifier, the publisher identity, the authoritative reader endpoint, the authenticated transport and a fixed quote context. One watch covers one merchant, one exact variant, quantity one, KRW and one delivery region with known eligibility. Never combine different taxes, shipping, membership or coupon contexts. Unknown profile, missing currency or unresolved mandatory charges MUST stop activation or the current decision. There is no implicit fallback to a different profile. Profile selection is out of band. Do not add a profile property to a message.

A publisher publishes a committed change. A reader resolves the current offer. An agent keeps the grant. An observer measures the final channel separately. One organization MAY run more than one role. A merchant alias is a case-sensitive token agreed at setup. It does not identify a network origin by itself. The original local lab pins the alias `demo`. Portable partners bind their own alias without changing the protocol.

## 2. Wire rules

Send one UTF-8 JSON object per message with media type `application/json`. Maximum size is 16,384 bytes. Reject a byte order mark, invalid UTF-8, unpaired surrogates, duplicate keys after unescaping, non-JSON whitespace or syntax and nesting beyond eight containers including the root. No extra properties. Numbers MUST be written as unsigned decimal integer literals, with no sign, exponent, fraction or leading zero except the literal 0. Each numeric field below is positive and at most 9,007,199,254,740,991. Booleans and numeric strings cannot stand in for integers. Validate the bytes before a lossy parser. JSON Schema alone cannot enforce duplicate keys or numeric spelling.

Tokens contain 1–64 ASCII letters, digits, dots, underscores or hyphens. A single dot and two dots are invalid tokens. Compare exact strings. Do not coerce case. A revision is a positive integer increasing within the agreed merchant, SKU and quote context. Never reset it for that binding or reuse it for different terms. A new binding requires new setup.

### Change hint

```json
{"eventId":"evt_01","name":"offer.changed","timestamp":"2030-01-01T00:00:00Z","data":{"merchant":"demo","sku":"Q","version":2}}
```

[Hint schema](hint.schema.json). These fields are required. The name is literal. The opaque eventId, merchant and sku are tokens. Version in data identifies the committed change. Timestamp is the event time in UTC, uppercase T and Z, Gregorian years 0001–9999, whole seconds, no leap seconds. Send after commit, including loss of stock, withdrawal and changes to mandatory charges. Retransmit the same body and ID for one event. Keep the event time unchanged. Authenticate every attempt. Never use the same event ID for a different event within a subscription. Reject conflicting reuse.

The hint MUST NOT carry a destination URL, price, user identifier, buyer threshold, executable instruction or order. Store an identifier for the subscription at the transport layer. A change can cause a read. It cannot authorize notification or purchase.

### Current quote

```json
{"merchant":"demo","sku":"Q","currency":"KRW","total":700000,"stock":true,"version":2,"valid_until":1893458700}
```

[Quote schema](quote.schema.json) · [OpenAPI 3.1 reader and webhook](openapi.json). These fields are required. Merchant and sku are tokens. Currency is the literal KRW. Total is the delivered amount in won, including all mandatory charges. Stock is a boolean for the exact variant. The version identifies these complete terms. The exclusive valid_until is Unix **seconds**. Never extend expiry on a cache hit. Even an out-of-stock quote must have a resolved total. Otherwise return no usable quote.

For this HTTP reader, use GET /offers/{sku} on the configured HTTPS origin. Bind the alias and quote context when provisioning the reader. On success return 200 with the current quote. Return 404 for an unknown or unavailable quote. Refuse redirects to new origins, stale copies, malformed responses and conflicting terms for one revision. A timeout or failure does not prove a change. Honor the read budget on retries. The example server in OpenAPI is a placeholder.

## 3. Enrollment and delivery

- The agent MUST obtain an explicit, one-shot local grant for the binding, watch kind, ceiling in won and exclusive expiry in Unix seconds. Read a baseline. For a price alert require a higher total. For restock require an unavailable baseline. Answer an already satisfied request directly. Passive browsing grants no permission.
- Retain a fresh opaque grant identifier and separate per-subscription authentication material. Provision the private binding out of band or through an authenticated adapter. Verify both endpoints and permission before activation. A publisher can learn which variant is being watched and infer interest from read times. The ceiling, decision, private grant and receipt MUST stay local.
- In a pending state verify the subscription, reconcile a current read with any higher authenticated hint and transition atomically to active. Do not notify from a pending watch. A change that starts and ends during setup can be missed. Reconcile after reconnect or a gap. Renew within the approved lifetime. A binding needs a recovery read or replay mechanism for lost hints.
- Use authenticated, integrity-protected delivery in production. For a webhook, verify the subscription, sender, body, transport timestamp and replay protections using the agreed adapter before processing. Do not trust callback destinations or credentials from content. Use bounded retries with backoff within the grant and hint validity. Acknowledge accepted work without revealing whether a match occurred. A transport success does not prove delivery.
- Revoke locally first, even if unsubscribe fails. Stop pending delivery, request idempotent cleanup and retry cleanup or let the lease expire. Re-enrollment needs a new grant, key and baseline. Do not repurpose an old subscription.

## 4. Decision and evidence

1. Authenticate and validate. Match the configured merchant and SKU exactly. Require 0 ≤ now − timestamp < 300 seconds. Reject future or stale hints. A stale hint may trigger independent recovery under a separate local policy.
2. Check that the grant is active, unspent and unexpired. Suppress processed IDs and hints at or below the last committed revision. **Before a read**, persist the maximum authenticated in-scope revision announced on this subscription, including across a failed read or restart. A lagging read never consumes an event. Compare with the highest floor again at commit.
3. Read the current quote independently. Reject scope mismatches. A quote below the floor requires a bounded retry. If a revision 5 read failed, a revision 4 hint and quote 4 cannot produce a candidate. A quote newer than the hint supersedes it. Do not use a price embedded in the hint.
4. On a valid fresh observation advance the committed revision even when stock, expiry or cost suppresses the result. Mark the event processed. Require current stock, the agreed currency, total ≤ ceiling and now strictly below both expirations. For a restock, the first in-stock quote within budget may follow an earlier unaffordable restock.
5. At inbox commit atomically recheck active consent, deadlines, highest announced revision and one-shot state. Store the committed revision, processed identity and any unique receipt in the same transaction. Deduplicate at the last delivery boundary and recheck permission there. Never place an order. Reprice before any later purchase.

A candidate, inbox row, visible display and human attention are different observations. Report observed timestamps and unknowns separately. A distributed read can race a later withdrawal. Bound freshness and check independent cart evidence before real alerts. Keep customer details and signed bodies out of public reports.

## 5. Versions and interoperability

`pao-offer-watch/0.2` identifies this contract. Artifact version `0.2.0` identifies the published package. The offer's version is unrelated. Negotiate only explicitly supported identifiers. The version URL identifies a compatible line. Incompatible syntax, required fields, changed decisions or wider price contexts require a new identifier and URL. Compatible errata and new examples update the artifact release and change log. Pin the artifact release and its hashes for reproducible tests. Keep previous versions addressable.

A transport can normalize its own envelope only after authenticating that envelope. For example, a CloudEvents adapter may normalize a permitted .000Z time to whole seconds. The canonical event still rejects fractional seconds. MCP tools, WebSub or a shop webhook may be used through explicit adapters. They do not imply support for this profile. No registration endpoint or hosted receiver is offered here.

## 6. Offline checker

[example.json](example.json) combines **two separate messages** with local simulation data. Never send this packet to the shop. A prequalified baseline, successful transport authentication and a trusted reader are assumed. The packet has exactly hint, quote, watch and now. The only wire objects are hint and quote. Now is a positive Unix second. The local watch has these nine required fields.

| Field | Type and meaning |
| --- | --- |
| merchant, sku | Bound tokens |
| ceiling, expires | Positive integer won and exclusive Unix seconds |
| seen, announced | Last committed and highest previously announced positive revisions. Initialize both to baseline. |
| active, completed, duplicate | Booleans for current permission, exhausted one-shot and processed event ID |

Apply the raw wire rules to the entire packet. Test the following in order and stop at the first match. Output exactly one decision and reason pair. The test validates both supplied records before classifying state. A real agent can stop before the read when consent fails. The checker is stateless. Caller-owned state, identity, signature verification, concurrent updates, baseline, retry scheduling, persistence and final delivery require separate tests.

| Decision | Reason | Condition |
| --- | --- | --- |
| reject | json | Raw byte, JSON, integer spelling, safe range or nesting error |
| reject | packet | Wrong outer keys, type or clock |
| reject | hint | Invalid hint |
| reject | quote | Invalid quote |
| reject | watch | Invalid private watch |
| reject | scope | Any merchant or SKU differs |
| reject | time | Hint age outside [0, 300) seconds |
| silent | revoked | Watch inactive |
| silent | completed | Watch already used |
| silent | grant-expired | now ≥ expires |
| silent | duplicate | Processed ID or hint version ≤ seen |
| retry | behind | Quote version below max(hint version, announced) |
| silent | expired | now ≥ valid_until |
| silent | sold-out | No stock |
| silent | over-budget | Total above ceiling |
| candidate | eligible | All preceding checks pass |

One UTF-8 packet on stdin produces one JSON object on stdout, for example `{"decision":"candidate","reason":"eligible"}`. Use exit code 1 for reject and 0 otherwise. The [cases](cases.json) contain id, packet and expected. Run [the comparison](check_suite.py) with an independent adapter. Passing those cases covers single observations only. The separate [repository lifecycle suite](https://github.com/sungeuns/proactive-agent-optimization/blob/main/PROFILE.md) checks sequences.

The optional single-message modes `--hint` and `--quote` consume only the indicated public body. A format check returns `valid` with reason `hint` or `quote` and exit code 0. A failure returns `reject` with reason `json` for raw input errors or the message kind for shape errors and exit code 1. Success establishes neither authenticity nor freshness, scope or permission.

## 7. Changes and claims

Propose changes in a [public interoperability issue](https://github.com/sungeuns/proactive-agent-optimization/issues/new?template=interoperability.md). Include the role, profile ID, artifact version, runtime, synthetic reproducer, expected and observed output, migration impact, privacy and failure behavior. Provide one positive and one negative case. Do not post customer data. Proposals stay draft until reviewed. Publish accepted changes with updated tests, examples and changelog. A stable version should have interoperating implementations from independent teams, published negative cases and documented recovery and consent behavior. This draft makes no claim of independent industry adoption.

Report tested roles and exact counts. A checker pass covers only the fixture set you ran. Do not claim certification, guaranteed delivery or platform support.

### Change log

- 0.2.0 · First portable packet kit. Reuses the Offer Watch 0.2 change and quote fields and documents binding a merchant alias outside the demo lab.
