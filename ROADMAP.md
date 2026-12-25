# From a local preview to a field result

## Reproduction status

| Work | Current evidence | Next gate |
| --- | --- | --- |
| Baseline, timing and parsing | Four generators, seven checked artifacts and [a single verifier](verify.py) | Ask an external operator to run a release candidate without changing code |
| Merchant-controlled changes | [90 local HTTP trials](research/storefront.md), [375 simulated trials](research/experiments.md), 43,200 matched clocks per policy | A supported, observable device path with merchant permission |
| Subscription and delivery | Loopback publisher, restart and revocation tests, [seven virtual days](experiments/week.py), 18 common vectors, 21 hidden-answer checks, [OpenClaw Gateway with a stub model](research/openclaw.md) | A separately maintained implementation and an observable consumer device |
| [Local agent experiments](research/agent-experiments.md) | Two Qwen sizes and an isolated OpenClaw Gateway, 136 distinct synthetic requests | A human-reviewed set of unprompted utterances, explicit cancellation UX and an opt-in device test |
| [Merchant tests](research/merchant-changes.md) | 259,200 unique histories and a paired exploratory rerun on the final 43,200 | Validate fee disclosure, correction timing and display delay against merchant logs |
| Store inspection | [Browser and CLI](research/audit.md), paired quote checks and [two-reader exercise](research/audit-bridge.md) | Repeat an audit with an operator's authorized records |
| Browser handoff | [Ten merchant-tab closures](research/browser-watch.md), two visible local alerts | Observe the same controls on an independent notification device |
| Second domain | [Seat-adjacency study](research/seats.md), 29 synthetic timelines | A real venue's declared topology and eligibility rules |
| Prospectively assigned pilot | [Nine initial cases and up to 375 later assignments](pilot/plan.md), all gated | Record actual permission, opt-in, reachability and three screening outcomes per surface |
| [SDK subscription and relay](research/webhook-a2a.md) | Signed HTTP delivery, four A2A messages, zero event polls, explicit recovery from a failed stop | Repeat with an independently operated recipient, durable handoff and an observed device |
| [Observation coverage](pilot/reconcile.md) | An entirely missing pair withheld the synthetic comparison | Freeze the operator gates before enrollment and reconcile real evidence |
| Distribution | Bilingual static lab, optional offline browser tests, read-only CI and issue templates | Confirm attribution, licenses, public destination and release date |

## First external trial

1. Secure an owned, non-purchasable fixture and a supported test account. Run long-positive, no-change and revoked controls. Suspend any route that alerts without permission. Treat missing device evidence as unknown.
2. On day 0, record baseline, approval and registration. Change the actual price on day 1. Observe without prompting until day 7. Close every trial watch. Reconcile the ledger with device evidence. Do not use server reads to infer a receipt.
3. Compare C and B for approved watches in matched pairs. [Report discordant counts and missingness bounds](pilot/paired.md). Record read and callback cost, invalid receipts, duplicates and consent violations. Confirmatory work needs a separate sample size grounded in a meaningful effect, pair disagreement and clustering by account and shop. Five repeats per cell are exploratory.
4. Try a second shop and a simpler page monitor under the same budget. Test cancellations and schedule jitter. If only transport integrations help, prioritize subscription support and feed quality. Leave a negative result public if the calendar wins.

## Publication checklist

- Freeze an attributed version, review prior names and choose code, documentation and fixture terms. A proposed starting point is Apache-2.0 for code, CC BY 4.0 for original documentation and CC0 for wholly synthetic data, subject to the owner's rights review. No license is granted by this proposal.
- Have another developer reproduce the clean archive, file a synthetic counterexample and verify the fix. Include the actual environment, failed controls, known exclusions and limitations in release notes. Inspect every staged path and archived entry for personal data, secrets, private URLs and third-party material.
- With owner authorization, publish the reviewed tree to the intended repository, run the CI matrix and configure [Pages from the main branch and /docs](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site). Verify both languages, keyboard use, offline scoring, bindings, relative URLs under the repository prefix and no external log transmission. Link the live site and versioned source in both directions. Follow [Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits). Keep all callbacks, private processing and commercial operations separate.
- Seek technical feedback in the relevant protocol discussions on a reproducible mismatch and in GeekNews on Korean delivery fees and variants. Check each channel's rules. For [Show HN](https://news.ycombinator.com/showhn.html), the creator should first personally run, improve and be ready to discuss the project. Follow [HN guidelines](https://news.ycombinator.com/newsguidelines.html) on authorship and voting. Write submissions and replies personally without AI generation or editing. Keep the demo accessible without signup.
- Track external reproductions, distinct valid counterexamples, fixes repeated across shops, alerts received on time and opt-outs. Ask five operators about the last discrepancy, observed cost and willingness to repeat an audit. Seek two controlled shop pilots before offering a paid retest. Measure purchases separately with consent, random assignment and all assigned participants in the denominator.

## Profile evolution

The seat-opening prototype shares grant, expiry, version and stop semantics with shopping. It needs topology and group pricing in addition to a scalar total. Check the finding with a second venue and an external implementer. Keep domain-specific price, availability and seating rules in separate profiles. Propose a change upstream when two independently maintained implementations can demonstrate a gap. Record competing proposals, version transitions, unsupported modes and reproducible failures in the open.
