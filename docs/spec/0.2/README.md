# OfferWatch · 0.2.0

A merchant publishes a change hint and exposes a separate current quote. A private agent evaluates both against local permission. This proposed profile covers a single, delivered KRW offer. Read the [specification](PROFILE.md) and [artifact index](manifest.json). Open [the interactive guide](index.html) locally, even with the network off.

## First minute

From the unzipped folder, using Python 3.12+ or Node.js 20+ with no external packages, run either program.

```sh
python3 -B -S offerwatch.py < example.json
node offerwatch.js < example.json
```

Both print a candidate with reason eligible. Pipes also work. Each program has its own example generator.

```sh
python3 -B -S offerwatch.py --example | node offerwatch.js
node offerwatch.js --example | python3 -B -S offerwatch.py
```

Validate a single public message before wiring up your transport. A valid result checks format only. The caller still has to establish trust, freshness and permission.

```sh
python3 -B -S offerwatch.py --hint < hint.json
node offerwatch.js --quote < quote.json
```

## Merchant

Implement the GET in [openapi.json](openapi.json) for one provisioned merchant and quote context. Use [hint.json](hint.json) and [quote.json](quote.json) as two independent messages. The hint only announces a revision of an exact variant. Publish after the price has committed. Revisions must also cover availability and mandatory fees. Refuse to quote unresolved costs. Test a stale reader, a higher shipping fee and stock loss. Validate [hint](hint.schema.json) and [quote](quote.schema.json) structure, then enforce the raw and semantic requirements of the profile. Never ask for the private watch.

## Agent

Bind a trusted shop and quote scope, authorize a one-shot request and read the baseline. Authenticate the hint, persist its revision floor and read a fresh quote from that shop. The [packet](example.json) is a local test harness. Its watch and clock are private. Never send the entire packet over the wire. Update quote.total to 700001 and expect silent/over-budget. Check for revocation and expiry again at commit. A candidate does not imply delivery. There is no hosted webhook, key management, or real notification sender in this kit.

## Compare your own implementation

Run a program you trust, once per synthetic observation. The runner passes just the packet on stdin. It checks the exact JSON decision, reason and exit status against [cases.json](cases.json). Exit 1 for a rejected input, 0 for other decisions. Each child gets five seconds. The runner reports failing IDs without quoting child output. It exits 1 on any disagreement. Replace the arguments after check_suite.py to test your adapter.

```sh
python3 check_suite.py python3 offerwatch.py
python3 check_suite.py node offerwatch.js
```

The expected report is 30 passed, 0 failed. Use the separate [21-case suite](https://github.com/sungeuns/proactive-agent-optimization/blob/main/PROFILE.md) to compare lifecycle behavior. Report exact versions, role, synthetic example IDs and limits via [the issue form](https://github.com/sungeuns/proactive-agent-optimization/issues/new?template=interoperability.md). No credentials or customer records.

## Scope and reuse

The files in this 0.2 directory and the corresponding kit are licensed under [Apache-2.0](LICENSE). This grant covers the versioned materials only. The repository outside this directory, linked resources and third-party datasets have separate terms. Include the license when redistributing the kit. File hashes in the manifest allow byte comparisons with a trusted copy. Obtain the manifest through a trusted channel.
