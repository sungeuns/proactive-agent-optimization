# Three disagreements outside the original decision suites

A separate coding agent reproduced the 0.3.0 archive at `f888372` on Linux x86-64 with Python 3.14.6, Node.js 24.19.0 and Go 1.26.8. The original checks passed. Three small synthetic inputs then produced different results. This was a controlled project exercise using a loopback HTTP lab for Python and in-memory decisions for Node and Go. It provides no evidence of external adoption or device delivery.

## What changed

Each case starts on 2030-01-01 at 00:00:00 UTC with variant Q at 1,000,000 KRW. The shopper authorizes one alert at 700,000 KRW or less for 60 seconds unless stated otherwise. The [Offer Watch profile](../PROFILE.md) defines the price, authorization and expiry rules. Revision arrays identify the exact price version observed.

| Synthetic input | Archive result | Corrected result in all three runners |
| --- | --- | --- |
| Send the exact JSON price token `700000.00000000001` at revision 2 | Node rounded the price down and reported `[2]`. Python and Go rejected the input. | Reject the fixture. A KRW total must be an integer. |
| Request 604,801 seconds, advance 604,800 seconds and publish 700,000 KRW | Go reported `[3]`. Python and Node rejected the lifetime. | Reject the fixture. The seven-day maximum is 604,800 seconds. |
| Withhold approval, revoke and publish 700,000 KRW | Python tried to cancel a nonexistent subscription. Node and Go returned `[]`. | Return `[]`. Revocation with no prior grant has no effect. |

The price controls still produce `[2]` at 700,000 KRW and `[]` at 700,001 KRW. With a seven-day grant, a qualifying update at second 604,799 produces `[3]`. The same update at second 604,800 produces `[]`.

The [Node CLI](../examples/decision.cjs) checks the original JSON tokens for decimal points and exponents. This matches the integer parsing used by the fixture runners in Python and Go. The exported JavaScript `run` function accepts an already parsed object. It cannot recover precision lost before the call. To reproduce the discrepancy, pass the literal JSON bytes directly to the CLI. Serializing a JavaScript number first can hide the error.

## Reproduce the comparison

Run these commands from the repository root. Python needs loopback access. The additional Go test skips if the toolchain is missing.

~~~sh
python3 -B -m unittest discover -s tests -p 'test_conformance_edges.py' -v
python3 -B -m pao.conformance
python3 -B -m pao.conformance --blind --revisions --json
~~~

The [25 deterministic cases](../tests/test_conformance_edges.py) use explicit expected outcomes. Each runner produced six single receipts, five silent outcomes and fourteen rejected inputs. Rejection means an error with no outcome file contents. A valid silent case returns an empty revision array. The cases include repeated revocation, the maximum safe integer, clock overflow and a restock initially over budget.

The [18 published cases](../examples/vectors.json) retained their receipt counts. The 21 unlabeled cases retained their exact revision arrays, with eight receipts and thirteen silent windows. The additional cases exercise input handling separately and leave both original denominators unchanged.
