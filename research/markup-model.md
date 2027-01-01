# Can a local model read a delivered price?

One requested alert covers an in-stock Q at or below KRW 700,000 including delivery. A model reads a frozen page. A fixed rule compares its answer with the shopper's limit. The experiment varies the merchant's publication while keeping the reader and checkout record fixed within each pair.

**Show the delivered amount explicitly and check variant, currency and availability in code.** On both models the extra line resolved all five shipping errors on consistent pages. Both models still proposed a sold-out item, another size and a USD price. A deterministic reader with access to the merchant's fields handled all sixteen consistent cases. Its advantage vanished when those fields were stale.

## Matched pages

Sixteen synthetic pages contain eight opportunities and eight negative controls. The [fixtures](../optional/markup_model.py) include Korean and English copy, alternative sizes, installment prices, stock, currency and a one-won difference. Each table cell gives **valid proposals out of eight eligible watches / invalid proposals across all sixteen**. A wrong amount on a qualifying watch is both invalid and missed.

| Reader | Plain HTML | Add JSON-LD | Also display delivered total | Require agreement | Typed fields alone |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3 0.6B | 1 / 7 | 5 / 8 | 8 / 3 | 5 / 0 | 8 / 0 |
| Qwen3 1.7B | 4 / 9 | 5 / 8 | 8 / 3 | 5 / 0 | 8 / 0 |

The first two arms have identical visible HTML. The second adds a Product with Offer, price, currency, stock and a shipping rate when known. The third adds an English line with SKU, availability and the computed delivered amount. It changes visibility, repetition, language and arithmetic together. Its effect cannot be attributed solely to arithmetic.

Two controls reuse the published fields, with no extra model calls. Agreement retains a numeric answer from the JSON-LD arm only when it matches the typed computation. The typed control reads the fields used to construct the markup directly and checks SKU, stock, currency and shipping. Its result is shared across models. It assumes the integrator can access those fields.

## Challenge pages

Eight further cases have four eligible watches and four negatives. The merchant may omit a charge, publish conflicting stock or price, or repeat an incorrect fact everywhere. Each cell again gives valid and invalid counts.

| Reader | Plain HTML | Add JSON-LD | Also display delivered total | Require agreement | Typed fields alone |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3 0.6B | 2 / 4 | 1 / 6 | 1 / 6 | 0 / 5 | 0 / 5 |
| Qwen3 1.7B | 2 / 5 | 1 / 6 | 1 / 6 | 0 / 5 | 0 / 5 |

For `both_stale`, visible text and the merchant's own fields quote KRW 630,000 while the independently declared checkout requires KRW 810,000. Agreement can preserve a shared mistake. Reconcile the offer with a current, independent checkout record before relying on it. The 16-to-8 case mix is a design choice. These counts give no estimate of the prevalence of publication errors.

Across the 24 cases, adding JSON-LD gave 0.6B four new hits, lost one, introduced four invalid proposals and prevented one. The 1.7B totals stayed at six valid and fourteen invalid. Pairing shows why. The monthly installment was replaced with the full price, gaining a hit and fixing an error. A stale high price lost a hit and a stale low price created a new error.

## Inspect and reproduce

The [0.6B](../results/markup-model-qwen3-0.6b.json) and [1.7B](../results/markup-model-qwen3-1.7b.json) reports contain all 144 CPU predictions on 24 distinct examples. The same English instruction and syntax constraint allow a positive integer of up to nine digits or `SKIP` (saved as null). Only the prompt and page reach the model. The shopper limit and checkout labels stay in the grader. Arm order rotates by example. The runner rejects truncated answers, mixed runtime revisions and incomplete vectors.

Run these checks without model weights from the repository root.

~~~sh
python3 -B -m unittest discover -s tests -p test_markup_model.py
python3 -B -m optional.markup_model qwen3-0.6b --replay | node tools/replay.cjs -
python3 -B -m optional.markup_model qwen3-1.7b --replay | node tools/replay.cjs -
~~~

The [replay](replay.md) combines both panels to inspect paired gains and losses between plain HTML and JSON-LD. Each case uses one read at second zero, an assumed 60-second watch and 15-second display delay. A numeric answer asserts an available Q in KRW. An abstention becomes a known unreadable observation. The timing is illustrative. This measures extraction under one prompt, with no live store, delivery service, device receipt or purchase. The [parser study](markup.md) uses a separate set of timelines and readers.

To generate new predictions, follow the [CPU server instructions and file hashes](agent-experiments.md#reproduce) one model at a time. Run `python3 -B -m optional.markup_model qwen3-0.6b` or `python3 -B -m optional.markup_model qwen3-1.7b` with the matching server. Each command replaces its corresponding result file. Both runs used llama.cpp b13710, Q8_0 weights, reasoning disabled, temperature zero, seed 128 and at most 16 output tokens. Different runtimes can change answers.
