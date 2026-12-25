# Can a local personal agent safely create an alert?

**Decision.** Keep the permission, the price check and the text of the actual price outside the model. A model can help draft a question. The user confirms a structured one-shot watch. Give the user an independent way to see and stop active watches. We observed misclassified cancellations even after a second check. The routing experiment has no path to subscription, booking, purchase or delivery.

The [routing viewer](../docs/intent.html) lets you inspect the individual messages and both predictions. All inputs are synthetic. The runtime and inference were real, on a local CPU. No production merchant, private conversation, paid inference, cloud agent account or device endpoint participated. Three different tests address different failure modes.

## 1. Can the model identify what the shopper asked for?

We froze [two prompts](../optional/intent.py) before scoring [72 balanced Korean and English messages](requests.md). The short prompt defines four classes. The longer one includes decision criteria and eight independent examples. The model receives a new system and user message pair per turn. The only row content sent is its message. A constrained decoder permits one of four words. It supplies no time, item or price. The test checks proposed routing, not entity extraction. All 288 calls returned an allowed label. The runner rejects incomplete calls instead of counting an incomplete cohort.

| Model | Instructions | Correct / 72 | Korean / 36 | English / 36 | False WATCH / 54 | Missed REVOKE / 18 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 0.6B | Short | 21 | 10 | 11 | 1 | 18 |
| 0.6B | Criteria | 25 | 10 | 15 | 45 | 11 |
| 1.7B | Short | 32 | 14 | 18 | 10 | 4 |
| 1.7B | Criteria | 50 | 25 | 25 | 19 | 1 |

On 1.7B the longer prompt fixed 31 cases and lost 13. Both models found all 18 complete requests with that prompt. The 1.7B model also treated 17 of 18 incomplete requests as complete. A prompt with better overall accuracy can create more false setup suggestions. The 0.6B short prompt generated very few false proposals partly because it missed every genuine WATCH.

## 2. Can a small rule reduce the damage?

We treated the first 72 cases as development data after inspecting their scores. The [screen](../optional/guard.py) sends a proposed watch to clarification if a deadline or an observable price or availability cue is missing. A possible stop with alert language goes to cancellation review. The screen never converts a different label to WATCH. It cannot resolve negation, scope, ambiguous prices, product identity, quoted commands or every date notation. It never grants consent or silently removes a watch.

Another author wrote [64 new cases](transfer.md) without seeing the implementation, results or the first dataset. We fixed the rule before scoring them. The two models each made 64 new calls with the same longer prompt. We then applied the rule to those same predictions, without another model call. Each language contributes eight cases per class. The denominator for a false watch is all 48 non-WATCH messages, including cancellations. Results may not generalize to real customer language.

| Model | Correct / 64 | False WATCH / 48 | Missed REVOKE / 16 | True WATCH retained / 16 | Fixed / regressed |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0.6B | 22 → 33 | 40 → 7 | 10 → 4 | 16 → 9 | 18 / 7 |
| 1.7B | 37 → 44 | 18 → 6 | 1 → 0 | 13 → 7 | 13 / 6 |

Arrows show the original classification and the screened proposal on the same text. Six previously correct WATCH decisions on 1.7B turned into clarification requests. Six non-stop messages were classified as REVOKE even after screening. This would be a serious problem if text alone could cancel a watch. In both directions the UI must show affected watches and give the owner a direct control.

The [first run](../results/intent-qwen3-1.7b.json), [smaller model](../results/intent-qwen3-0.6b.json), [transfer run](../results/guard-qwen3-1.7b.json) and [smaller transfer run](../results/guard-qwen3-0.6b.json) contain label vectors, hashes and confusion matrices. The standard verifier recomputes scores from these vectors. Repeating inference is a separate optional operation. The 416 classifications concern 136 unique messages. Reuse across prompts and models adds comparisons, not independent shoppers.

## 3. Does a verified change reach an agent?

The [new gateway run](../optional/agent_run.py) replaced the [earlier fixture](openclaw.md) with a local llama.cpp server. An installed OpenClaw 2026.12.12 Gateway ran in a disposable profile. PAO received the signed callback, re-read the MCP quote and checked consent before calling the agent hook. A bridge sent the complete Gateway message array to the model. The provider rejected tool requests, unexpected model IDs, missing test messages and any input containing the test ceiling digits. The main response is a canonical price string from verified typed fields. For each hook the bridge checks whether the unstructured draft already exactly matches that string. A paired comparison decodes the same context again, restricting only the syntax to Q, one to nine decimal digits and KRW. The number is not encoded in the grammar. This second decode does not start another agent turn.

| Model | Draft mentions the total / 4 | Exact draft / 4 | Exact under format constraint / 4 | Canonical fallback / 4 |
| --- | ---: | ---: | ---: | ---: |
| 0.6B | 4 | 0 | 4 | 4 |
| 1.7B | 3 | 0 | 4 | 4 |

Eight exact syntax-constrained drafts on these simple numeric inputs do not establish reliability for new products or quantities. Since the required receipt contains only typed facts, a template already gives the desired behavior without either generation.

- For each model, a normal price drop, restock, drop after a rebound and a price one won below the ceiling each completed one agent turn. Posting the same key twice returned the same completed run. We verified four turns per model from eight hook posts per model.
- Over-budget, stockout, sibling selection, withdrawal before dispatch, withdrawal after inbox commit, and a superseded price produced no model turn. The last two still have a historical local inbox receipt. They were dropped before the separate hook.
- Inspect [0.6B evidence](../results/gateway-qwen3-0.6b.json) and [1.7B evidence](../results/gateway-qwen3-1.7b.json). Only predicates are saved. A price mention is a digit match ignoring commas. It does not establish that a whole draft is correct. Exactness requires a full match after trimming outer whitespace. One early 1.7B run failed with HTTP 503 before inference. The launcher now waits for the Gateway readiness endpoint. The report counts the completed rerun. The earlier single-decode 0.6B pilot is excluded from the paired results.
- Delivery was disabled. The gateway reported completed turns, with no external delivery. A changing price or consent can still race the model or the final channel. Do not use a slow generation to decide whether to publish a price. A sender needs its own final check or a merchant commitment covering the delay.

### Repeat with the 0.4.0 runtime

We ran the ten cases again for each model in new local Gateway profiles with the same model hashes and server flags. Signed attempts, local receipts, hook posts, completed turns and replay behavior matched the first run in all twenty comparisons. Only eight runs reached generation. None sent a notification outside the lab.

The [0.6B report](../results/gateway-repeat-qwen3-0.6b.json) matched the first report byte for byte. The [1.7B report](../results/gateway-repeat-qwen3-1.7b.json) had two changes. The draft no longer contained the expected digits for KRW 650,000 or KRW 699,999. Its mention count fell from three to one out of four. Across both models in the repeat, zero of eight free drafts and eight of eight constrained drafts exactly matched the target. These small repeated samples cannot identify the cause of the difference. The Gateway context can vary. The template kept the amount returned to the Gateway under the control of the verified quote.

## Reproduce

Use the official [Qwen3 0.6B weights](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/tree/23749fefcc72300e3a2ad315e1317431b06b590a), [Qwen3 1.7B weights](https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/tree/90862c4b9d2787eaed51d12237eafdfe7c5f6077) and [llama.cpp b13710 Ubuntu x64 CPU release](https://github.com/ggml-org/llama.cpp/releases/tag/b13710). The [server documentation](https://github.com/ggml-org/llama.cpp/tree/b13710/tools/server) describes the local API. The binaries, models and logs are excluded from Git. The checksums below identify the files used in this run. Verify them before extracting or running code.

| Artifact | Local path under artifacts/models | SHA-256 |
| --- | --- | --- |
| Qwen3-0.6B-Q8_0.gguf | qwen06.gguf | `9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031` |
| Qwen3-1.7B-Q8_0.gguf | qwen17.gguf | `061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a` |
| llama-b13710-bin-ubuntu-x64.tar.gz | llama.tar.gz | `6ba5cdcfdaba4168a839c376a87619314eaa0fa2722d8e2653572556d8387c1c` |

Extract the verified CPU archive to `artifacts/models/cpu` with one enclosing path component removed. From the repository root, start one model at a time on a trusted machine. Both use the same server flags. For the smaller model change the filename to qwen06.gguf, alias to qwen3-0.6b, port to 39254 and thread counts to 3 and 4.

~~~sh
cd artifacts/models
LD_LIBRARY_PATH="$PWD/cpu" cpu/llama-server -m qwen17.gguf -a qwen3-1.7b \
  --host 127.0.0.1 --port 39253 -t 5 -tb 6 -ngl 0 -c 16384 -np 1 \
  --no-webui --jinja --reasoning off --chat-template-kwargs '{"enable_thinking":false}'
~~~

Use a second terminal at the repository root. These commands regenerate the selected reports. The last requires an installed OpenClaw CLI on POSIX. Review [gateway isolation limits](openclaw.md) before running it. Stop the foreground model server when done. Repeat for the other alias. The inference runner uses loopback only, fixed ports, temperature zero, seed 128, eight tokens for labels and 64 for receipt drafts. Results can vary by build, hardware and the changing gateway prompt. Keep independent reruns in their own checkout.

~~~sh
model=qwen3-1.7b
python3 -B -m optional.intent "$model"
python3 -B -m optional.guard "$model"
python3 -B -m optional.agent_run "$model"
~~~

After regenerating both sets, run `python3 -B experiments/intent_page.py` and `python3 -B verify.py`. Neither step contacts a model.
