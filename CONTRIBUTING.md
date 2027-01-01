# Help reproduce a requested alert

For the proposed [OfferWatch 0.2 profile](docs/spec/0.2/PROFILE.md), start with the [merchant and agent kit](docs/spec/0.2/README.md). The version folder, corresponding kit and [SDKs](sdk/README.md) carry [Apache-2.0](docs/spec/0.2/LICENSE). Contributions there must be available under those terms. Leave other projects' materials and data under their own terms.

Use the [interoperability template](.github/ISSUE_TEMPLATE/interoperability.md) for a change or mismatch. Give an affected role, a reproducible synthetic example, expected and observed decisions, impact on older clients and a proposed migration. Changes to syntax or decisions need a new profile ID and directory. Compatible updates require an updated artifact version, tests, package and release notes. Keep existing released URLs available. Proposed changes remain drafts until reviewed.

From the repository root run `python3 -B -S -m tools.offerwatch_profile` and `node tests/offerwatch-packet.cjs`. After reviewing changes to package inputs, regenerate using `python3 -B -S -m tools.offerwatch_profile --write`. Never edit generated files directly. For browser checks with Playwright and Chromium, run `node tests/offerwatch-profile-browser.cjs`.

The most useful contribution is a small case where two implementations disagree on whether the shopper should have been notified. We welcome failed runs and unsupported paths.

For the separate weekly recovery experiment, run `node examples/resume/check.cjs` from the root. Compare your implementation against the [seller and reader cases](examples/resume/START.ko.md) using the [millisecond contract](examples/resume/CONTRACT.md). The snapshot exercise ends at a candidate for a fresh cart check.

## Reproduce first

1. Record the commit, runtime versions, system and role under test. Use a fresh copy and run `python3 -B verify.py`. The main suite needs Python 3.12+, a current Node 22 or 24 with built-in SQLite, and loopback access. The portable 0.2 kit also runs on Node 20. The suite rebuilds required historical ZIP and Python app files in `artifacts/` from tracked sources and removes its temporary copies on exit. If an existing copy differs, move it aside before rerunning. The [browser tests](research/bindings.md) are optional.
2. Run [the cases](examples/vectors.json) against your own state machine. The [profile](PROFILE.md) defines the clock, update order, receipt counts and comparison command. Identify the exact implementation and upstream revision. A document parser, a connected transport and verified device delivery are different evidence.
3. Reduce a disagreement to a synthetic case. State what the user allowed, the actual offer, clock boundaries, observed decision and expected result. Add one positive and one silent control. Use the [replay template](.github/ISSUE_TEMPLATE/replay.md) for observations and the [adapter template](.github/ISSUE_TEMPLATE/adapter.md) for integration reports.

## Maintain evidence

- Keep synthetic fixtures deterministic. Record a seed, how outcomes were labelled and counts for both successes and failures. When changing the policy experiment run `python3 -B experiments/policies.py` and `python3 -B experiments/web_panels.py` and check that the documented interpretation still holds.
- Keep effect estimates separate from cost estimates. Record unknown receipt evidence, unsupported routes, duplicates, consent violations and misses. Do not infer human receipt from a successful callback.
- Use invented examples and reserved domains. Keep logs, chat transcripts, addresses, account and device identifiers, API keys, real callback paths and private pilot material outside Git. Never post a real security issue or credentials in a public issue.
- Before live testing, confirm provider terms, merchant authorization and participant consent. Run the three [screening controls](pilot/plan.md) with controlled offers. Do not spend money, book, reserve or alter anyone's real purchases.

## Evolve the proposal

A profile change should name its user benefit, include the smallest counterexample, cite the upstream contract and explain compatibility. Preserve the old fixture version if decisions change. Add a regression test for every resolved discrepancy. Seek a second maintainer's implementation before proposing an upstream extension. Document dissent and failures alongside the result.

This public research preview has no project-wide license grant. Preserve attribution and verify rights to any contributed material before accepting external code or data.
