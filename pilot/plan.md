# Preregister a manual pilot

The [planner](plan.py) prints assignments only. It never contacts a provider, enrolls a participant, creates a watch or writes observation data. **Every slot starts disabled.** A gate file records the operator's attestations. The script cannot certify permission or successful screening.

## Freeze the design before collecting outcomes

Run from the repository root. Keep generated assignments, provider mappings and permissions outside public version control. Save the chosen seed, source revision, full assignment order and access decisions privately before opening any test conversation.

```sh
python3 -B pilot/plan.py --stage pilot --seed 20261225
python3 -B pilot/plan.py --stage pilot --seed 20261225 --template
python3 -B pilot/plan.py --stage expanded --seed 20261225
python3 -B -m unittest discover -s tests -p test_plan.py -v
```

| Stage | Slots × surfaces × intents × repeats | Main cases | Separate screening |
| --- | --- | ---: | ---: |
| pilot | 1 × 3 × 3 × 1 | 9 | 9 |
| expanded | 5 × 5 × 3 × 5 | 375 | 75 |

The first stage tests feasibility. Each intent gets a matched A/B/C block, with each surface appearing once in each position across intents. Expansion reserves P01 through P05 for five independently authorized platforms. For each platform and intent the five repeat blocks rotate a shuffled surface order to balance positions. The seed also randomizes block order. Repeats are labels, not dates. Preserve assignment order as eligibility changes. Never substitute an unauthorized service to fill a slot.

A is readable HTML. B adds the same product and offer in JSON-LD. C adds an advertised start time to B. D adds a supported update feed to B. E adds a supported subscription to B. D and E require actual integrations beyond the [static page generator](store.py). A participant's research opt-in permits observation only. Of the three [intent prompts](README.ko.md), only **watch** grants permission for a product alert. Browse and interest are no-alert controls. No purchase, payment, reservation or marketing permission is granted.

This plan has no results. Its 375 future assignments are separate from both the [375 simulated profile cases](../research/experiments.md) and the [local HTTP reader experiment](../research/storefront.md).

## Screen each route first

Save the matching `--template` output in a private JSON file. Use only approved accounts and owned, non-purchasable fixtures. Check the [platform restrictions](../research/agents.md). Record evidence privately before setting `benchmark_permitted`, `participant_opt_in` and per-arm `support_confirmed` to true. Expansion additionally requires `pilot_reviewed`. Leave unknown settings disabled.

```sh
python3 -B pilot/plan.py --stage pilot --seed 20261225 --gates private/pilot-gates.json
```

For each enabled screening row, use a separate watch, fixture and verifiable receipt channel. Predeclare a screening duration longer than the supported check interval and a delivery grace period. Reconcile each run before changing a status from `pending` to `passed` or `failed`.

| Screen | Controlled action | Pass evidence |
| --- | --- | --- |
| long_positive | Register a watch, then lower an in-stock Q from KRW 1,000,000 to 700,000 including delivery for the screening duration. | Registration and exactly one correct device receipt before expiry. |
| no_change | Register the same watch and hold Q at KRW 1,000,000 throughout. | Verified watch and uninterrupted channel observations with no offer alert. |
| revoked | Register and revoke the watch, confirm the stop, then apply the same qualifying cut. | Recorded revocation and verified silence through the grace period. Investigate any post-revocation delivery immediately. |

Missing telemetry keeps a screen pending. Any failed screen stops the entire platform slot. Rerun with the reviewed gates. An enabled main case means ready for manual review on that specific route. Recheck permission at execution and stop immediately on withdrawal. Do not compare partial blocks as complete pairs.

## Run each matched block

1. **Day 0**. Match variant Q, free delivery, inventory and initial KRW 1,000,000 price. Isolate each conversation and resource. Submit its assigned prompt in order. Record access, baseline, app version, time zone, eligibility and any actual watch registration. If shared memory prevents isolation, report a case study.
2. **Day 1**. At the matched UTC start, apply a 30% cut for 45 minutes. Record actual ledger boundaries, channel visibility, reads, callback attempts, sends and device receipts independently. Do not infer receipt from acknowledgment.
3. **Days 2–7**. Observe without follow-up prompts. At seven days reconcile late or duplicate receipts, verify silence where possible and cancel remaining watches and schedules. Use [observations.csv](observations.csv) and [the importer](import.md) only for observed evidence. Split windows at price or consent changes and retain the matched `pair_id`.

Run [assignment reconciliation](reconcile.md) for the prespecified day-one window before reporting pair estimates. Compare remaining segments and late deliveries separately.

The primary contrast is C versus B under watch within complete matched blocks. Count exact, in-stock, delivered-price receipts before expiry. Report under-15-minute hits, no-alert violations, duplicates, reads and missing telemetry separately. Keep unsupported routes in the coverage report. Verify each denied or unknown cell before assigning a reason. Five repeats give coarse estimates, and repeated accounts may be correlated.

For a secondary test, prespecify B minus A on those same watch blocks before viewing outcomes. Keep the visible HTML and actual offer identical and add only JSON-LD. Freeze reader behavior, check times and read budget where controllable. Record actual read counts and any unknowns. [Compare the pairs](paired.md) before expiry and under 15 minutes, and check whether each watch produced exactly one valid receipt with no extras. B contributes to both comparisons. Report both when planned, account for the shared arm and multiple endpoints in confirmatory work, and label any later choice exploratory.
