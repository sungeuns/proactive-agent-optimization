# An independent SDK check exposed a timestamp mismatch

On 25 December 2026 the PAO lab exchanged a synthetic offer change with the official [Standard Webhooks JavaScript library](https://github.com/standard-webhooks/standard-webhooks/tree/main/libraries/javascript) and [CloudEvents JavaScript SDK](https://github.com/cloudevents/sdk-javascript). The first CloudEvents round trip failed. An exact change to the inbound converter resolved it. Both delivery orders then produced one local inbox entry each.

## Reproduce

Use Python 3.10+ and Node.js 24 from the repository root. The recorded run used Python 3.14.6, Node.js 24.19.0, npm 11.17.0, `standardwebhooks` 1.4.2 and `cloudevents` 10.0.0. The [optional manifest](../optional/interop/package.json) and [lockfile](../optional/interop/package-lock.json) pin the dependency graph. The main lab does not import these packages.

```sh
mkdir -p artifacts/interop
cp optional/interop/package.json optional/interop/package-lock.json artifacts/interop/
npm ci --prefix artifacts/interop --cache=artifacts/interop/cache --ignore-scripts --no-audit --no-fund
python3 -B -m optional.interop.check -v
python3 -B -m unittest discover -s tests -p test_events.py -v
```

The installation fetches 43 packages from npm with install scripts disabled. npm warned that the CloudEvents dependency `uuid` 8.3.2 is deprecated. Keep these dependencies isolated for reproductions and reassess versions before deployment. On a subsequent run with the npm cache populated, adding `--offline` to `npm ci` also worked. The Python test launches one local Node child per delivery order. Temporary SQLite stores stay under ignored `artifacts/interop/`. The SDK exchange uses standard input and output. The only HTTP traffic in the check is on loopback.

## What crossed the boundary

The [Python driver](../optional/interop/check.py) starts a fresh lab, verifies a callback, registers a one-shot watch, and publishes a change from ₩1,000,000 to ₩700,000 delivered. It takes the queued body and the subscription's disposable secret from the lab outbox and signs the unchanged bytes through the lab's webhook signer.

1. The [Node process](../optional/interop/sdk.cjs) verifies the actual body with `Webhook.verify`. Adding a space leaves the JSON value identical but invalidates the original signature. The SDK rejects that combination. It signs the changed bytes itself with two signing timestamps.
2. The lab wraps the occurrence in a CloudEvents 1.0 envelope. The Node process checks the identity, time and data against the verified body, parses the structured message with `HTTP.toEvent`, explicitly calls `validate()`, then serializes with `HTTP.structured`. The [SDK documentation](https://github.com/cloudevents/sdk-javascript) explains why parsing alone cannot establish schema validity.
3. The Python driver passes the returned structured JSON to [the PAO decoder](../pao/cloudevents.py) and checks exact equality with the original occurrence. The runner supplies a trusted local source identity. An envelope's `source` cannot authenticate a remote sender.
4. Each run delivers the structured occurrence to the local decision function and the freshly SDK-signed request to the HTTP receiver in a different order. The lab then delivers the original queued webhook too. Each accepted route must preserve the same event identity.

## Observed results

| First route in a fresh lab | Changed bytes with old signature | SDK signature 120 s old | New verification reads | Final inbox rows |
| --- | --- | --- | ---: | ---: |
| CloudEvents structured JSON | HTTP 403 | HTTP 403 | 1 | 1 |
| SDK-signed webhook | HTTP 403 | HTTP 403 | 1 | 1 |

The SDK verified its own 120-second-old signature. The [library's five-minute tolerance](https://github.com/standard-webhooks/standard-webhooks/blob/main/libraries/javascript/src/index.ts) differs from PAO's 60-second signing window. Both deliberately rejected requests left the inbox empty and caused zero offer reads. Each accepted route returned status 200. Counts exclude the initial baseline and setup reconciliation reads. The result covers a one-shot watch, where completion itself also prevents a second receipt.

## The timestamp fix

The CloudEvents SDK serialized `2030-01-01T00:00:00Z` as `2030-01-01T00:00:00.000Z`. The original inbound decoder passed the latter directly to the profile's whole-second parser, which rejected it. This was reproduced before the fix.

After checking the caller-supplied source and envelope, the CloudEvents decoder now accepts exactly three zero fractional digits in UTC and restores the whole-second representation. It does not touch the signed input bytes, change the raw webhook grammar or round any nonzero fraction. The [regression tests](../tests/test_events.py) retain source rejection, check the 299- and 300-second occurrence boundaries, reject nonzero and differently formatted fractional suffixes, and verify that the input object stays unchanged.

This check exercises two external libraries with a synthetic merchant and an in-process CloudEvents conversion. It provides no evidence about a deployed broker, HTTPS endpoint ownership, hosted agent onboarding, remote identity verification or delivery to a person's device.
