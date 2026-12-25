# Proactive Agent Optimization

**Can a store help a personal agent deliver one requested alert while protecting the shopper's right to silence?**

[한국어 전략과 실행 순서](README.ko.md) · [Offer Watch profile](PROFILE.md) · [Experiment results](research/experiments.md) · [Pilot](pilot/plan.md) · [Roadmap](ROADMAP.md)

> Let me know once if the queen mattress drops to ₩700,000 delivered this week. Don’t buy it.

The store changes its catalog and sends a signed reference to the new revision. The agent wakes, reads the current offer from its configured source and checks the exact variant, delivered total, currency, stock, permission and expiry. The store never needs the shopper's price ceiling. A repeat delivery cannot create a second inbox entry for the same watch.

**Status · 0.4.1 research preview.** This repository contains a working loopback publisher and receiver, a proposed cross-protocol decision profile and a reproducible benchmark. The measurements use synthetic offers and local inboxes. No vendor account, buyer's device or real purchase was measured. The HTTP lab binds to loopback only. Keep it there.

## Connect two agents

[Four price changes, one alert](research/webhook-a2a.md). A Python shop sends signed changes to the MCP Events SDK. The receiving host forwards each reference over A2A HTTP. The personal agent reads a current offer and keeps the shopper's ceiling local. A second test forces a failed cancellation and checks the store's retry queue after recovery. [Inspect the recorded decisions](docs/bindings.html#sdk).

Run `sh tools/check-sdks.sh --install` with Python 3.10+, Node.js 24, npm and a POSIX shell. The first run downloads locked packages. Rerun with `sh tools/check-sdks.sh`. The host roles are local and use synthetic data. See [the 15 A2A cases](research/a2a.md) for relay admission and timing tests.

## Test your store

[Open the merchant audit](docs/audit.html) to check one authorized alert against original and corrected quotes at the same moment. Bring synthetic price limits and independent checkout totals. All comparisons run locally. A mismatch report lists row numbers and fixes. The [command line](research/audit.md) also supports a strict gate for automated checks.

~~~sh
node tools/audit.cjs --sample | node tools/audit.cjs -
node tools/audit.cjs --require-clean examples/audit-clean.json
~~~

- [Reader agreement](research/audit-bridge.md). HTTP GET and MCP agreed across 24 observations. The independent checkout ledger still exposed four incorrect alert proposals.
- [After the store tab closes](research/browser-watch.md). Ten Chromium cases made a real WebMCP proposal and closed the store. A separate local agent used signed callbacks. Five inbox commits led to two visible notifications after final checks. No external device was contacted.
- [Seat openings](research/seats.md). The 8,192 map and price combinations and 29 timelines exposed two stale-state failures. See the [corresponding price fix](research/handoff-fixes.md) and the [25 additional cross-language cases](research/conformance-delta.md).

## Agent and shopping experiments

| Question | Evidence | Decision |
| --- | --- | --- |
| [Can the model set an alert?](research/agent-experiments.md) | 416 local classifications of 136 distinct bilingual messages. Eight OpenClaw turns with real inference across two model sizes. [Inspect the proposals](docs/intent.html). | Require confirmed structured permissions and expose cancellation independently. Derive prices from a verified quote. |
| [Can a failed callback be recovered?](research/reliability.md) | Fixed retries for incomplete quotes and cancellation during registration. 960 histories matched the prescribed behavior. The receiver still missed 36 of 108 first-sale windows. | [One authorized reconnect read](research/reconnect.md) can rescue a live sale. It has a cost and cannot revive an expired deal. |
| [Which policy wins?](research/field.md) | 216,000 synthetic histories and 43,200 new follow-up histories. Adaptive recovery caught 52.60% vs 46.04% for bounded recovery in the main holdout. [Explore 13 scenarios](docs/bench.html). | Check the read budget and callback attempts separately. A fresh quote can still change before display. |
| [What should a merchant change?](research/merchant-changes.md) | At the same four-read cap, disclosing charges gained 747 valid watches on the follow-up set with no losses or increase in invalid receipts. | Expose the payable total first. Measure corrections before speeding up publication. |

The model, HTTP and synthetic replay results have different denominators. No shopper was messaged. [Korean decision memo](research/validation.ko.md)

## Try it in three minutes

Open [the interactive lab](docs/index.html) locally. Withdraw permission while a signal is queued. Then try **Compare strategies** with a 60-minute delay. Use [Agent bindings](docs/bindings.html) to see which message goes to a second agent and which information stays local. The pages work from disk in English and Korean and have no analytics or remote dependencies.

From the repository root with Python 3.10+ and Node.js 20+, run these commands. No package install or cloud key is needed.

~~~sh
python3 -B -m pao.demo
python3 -B -m pao.conformance
python3 -B verify.py
~~~

The first command uses two actual local HTTP servers, SQLite and a background delivery worker. One active user receives the ₩700,000 quote. The revoked watch stays silent. Expect zero idle offer reads in the 100 ms observation window and one verification read after the change. Setup, including initial and reconciliation reads, is separate. Two verified callbacks include a challenge for each subscription. Only one change is dispatched. The last command runs the test suites and rebuilds the reports in isolation. [Optional Chromium checks](research/bindings.md) exercise the browser tools.

To preview the Pages site over HTTP, serve just its public directory.

~~~sh
python3 -m http.server 8080 --bind 127.0.0.1 --directory docs
~~~

For a virtual week with 36 active grants run `python3 -B -m experiments.week`. Both services restart while 24 callbacks are pending. Six watches are withdrawn before dispatch. Expect 18 single receipts across two discounts and a restock. All revoked, unchanged and exact-expiry cases remain silent. This test advances a virtual clock and drains the queue manually.

## What the experiments changed

| Decision | Result in the lab | Practical consequence |
| --- | --- | --- |
| [When to spend two reads](research/experiments.md) | Across 43,200 matched opportunities, a signal plus a scheduled check caught 19,152 before expiry. Two scheduled reads caught 15,360. For delivery under 15 minutes, scheduled led 12,480 to 12,432. | Choose a deadline and measure reliability before choosing a trigger. |
| [When the signal arrives promptly](research/experiments.md#exact-budget-comparison) | In 16,200 cases with fresh delivery and two reads used by every strategy, reacting to the signal caught 9,600 and the hybrid caught 8,040. | A reliable subscription can work without recurring page scans. This subset selects for delivery success. |
| [Whether markup is enough](research/storefront.md) | 90 local page trials used 144 GETs. Cross-checking JSON-LD reduced invalid receipts from 6 to 4 and valid hits from 9 to 7 out of 15. | Read an authoritative quote. Stale metadata can suppress good deals. |
| [When to stay silent](research/experiments.md#failure-controls-and-the-limit-of-rechecking) | The guarded policy still alerted for one cancelled sale when both the hint and page were stale. | Check for a genuinely independent revision, including corrections and cancellations. |

All counts are conditional on the declared clocks, delivery assumptions, costs and permissions. The two-read budget is a cap. Lost events leave unused reads. Webhooks also have a cost. The [first edition of OfferWatch Bench](BENCHMARK.md) includes parsing, polling phase and matched timing controls. The website's six-hour timing model and the newer two-read study answer different questions.

## Implement one part

| If you build… | Start here |
| --- | --- |
| A storefront | Add a versioned [current offer](examples/openapi.json) including shipping, expose a read tool and publish changes from the same transaction as the catalog update. [Operator steps](pilot/README.ko.md) |
| A personal agent | Keep the watch and its expiry locally. Check the grant again at final delivery. [Python lab](pao/http.py) · [Node decision example](examples/decision.cjs) |
| A protocol adapter | [MCP Events, WebMCP, Poppy, A2A, CloudEvents and more](research/standards.md) · [Implemented subset](PROFILE.md#5-transport-bindings-and-local-limits) |
| An evaluation harness | [18 decision vectors](examples/vectors.json) · [Manual assignments](pilot/plan.md) · [Ledger import](pilot/import.md) · [Assignment checks](pilot/reconcile.md) · [Matched outcomes](pilot/paired.md) |
| A product integration | Read [the product evidence](research/agents.md) for OpenAI dots, Claude Duet, Meta Muse, Instinct and Pickle. Check permission, availability and actual receipt evidence separately. |

Run a second language implementation against the same cases. The JavaScript example operates on fixture state. The Python implementation exercises the wire and inbox. Both were developed in this repository. We still seek independent reproductions.

~~~sh
mkdir -p artifacts
node examples/decision.cjs > artifacts/node-counts.json
python3 -B -m pao.conformance --compare artifacts/node-counts.json
~~~

## What worked with other implementations?

- A [Go consumer](optional/go/README.md) built from the written profile agreed on the original 18 counts. Go, Node and Python also matched all 21 [unlabeled cases](PROFILE.md#additional-suite-with-hidden-answers), including the actual revision of each qualifying receipt. One retracted sale would otherwise pass with the wrong price version.
- The [official MCP client](research/mcp-client.md) discovered and read a current quote over loopback. The [SDK push example](research/stream.md) used one connected stream, zero event polls and two reads. A withdrawn discount stayed silent. Only the later ₩680,000 offer reached the inbox.
- The [official Standard Webhooks and CloudEvents JavaScript SDKs](research/interop.md) exposed a timestamp spelling mismatch. After the adapter fix, either arrival order gave one inbox entry.
- An [installed OpenClaw Gateway](research/openclaw.md) ran an agent hook for one verified price change. The repeated request returned the same completed run. A local stub supplied the model response. Outbound messaging was disabled.

## Why this project exists

Price alerts, scheduled monitoring, agent discovery and event delivery all predate this work. The term [Personal Agent Optimization](https://promptingcompany.com/blog/personal-agents) is also in use. Spell out **Proactive Agent Optimization** when citing this project. Its research question is whether changing the merchant's publication method improves *verified, requested receipts* under a comparable budget, including the cases where silence is correct. The profile gives different transports one decision test and one way to describe missing evidence.

Read the [design record](docs/designs/watch.md), [change history](CHANGELOG.md) and [contribution guide](CONTRIBUTING.md). The preview has no license grant yet. External reuse and public distribution await the owner's license decision.
