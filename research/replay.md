# OfferWatch Replay

[Open the offline replay](../docs/replay.html) · [한국어](../docs/replay.html?lang=ko) · [Catalog import](catalog.md) · [Run a field comparison](../pilot/paired.md)

**Which offer would the shopper see when the alert appears?** Select the short sale and change the delay from 24 to 25 seconds. A check at second 75 still sees a discount. Checkout withdraws the price at 100. The old quote would display the expired discount. A revised expiry suppresses that alert, leaving a missed opportunity. Shorten the delay by a second and both work. A shopper gets at most one display.

## Try an existing comparison

For saved product HTML or JSON-LD, [inspect one static offer](../docs/replay.html#offer) and [prepare a proposed correction](offer.md). The same packer also creates `artifacts/OfferWatch-Check.ko.html` with this panel open in Korean.

To carry the demo and all five panels in a single offline file, run `python3 -B tools/pack_replay.py` and open `artifacts/OfferWatch-Replay.html`. The [packer](../tools/pack_replay.py) includes only public page assets. To refresh the embedded fixtures after regenerating experiment outputs, run `python3 -B -m experiments.replay_page` before packing.

Open the page from disk or use Node 20+ from the repository root. The [browser and CLI](../docs/replay-core.js) apply identical rules. No account or package installation is required. The first example is deliberately imperfect. Use the strict flag in CI on a panel with known outcomes.

~~~sh
node tools/replay.cjs --sample | node tools/replay.cjs --delay 25 -
python3 -B -m experiments.markup --sample | node tools/replay.cjs -
python3 -B -m optional.markup_model qwen3-1.7b --replay | node tools/replay.cjs -
python3 -B tools/catalog.py examples/catalog --start 2030-01-01T00:00Z --end 2030-01-01T01:00Z --ceiling 700000 --checks 0 600 2400 | node tools/replay.cjs --require-clean -
~~~

- The [HTML panel](markup.md) puts a fixed reader on the same rendered offer with and without a Product script. Row 5 illustrates losing a later deal by displaying an earlier wrong price.
- The [model panel](markup-model.md) projects recorded CPU predictions onto an illustrative clock. The HTML experiment and the model study have different inputs. Compare the two sides of a single panel.
- The [TSV panel](catalog.md) replays scheduled prices against independently entered checkout data. One more opportunity is captured and one incorrect display is prevented. Save the converter output locally to open it in the browser.

## Prepare a watch

Freeze the same SKU, buyer eligibility, shipping destination and service, taxes, payment conditions, reader and observation clock. Capture both feeds at every planned check. Label actual availability and payable totals from a distinct checkout source, including corrections and cancellations. A later checkout with a different promotion invalidates the comparison. Use a synthetic ceiling and local aliases. Keep private inputs and derived reports outside the public checkout.

Pass a UTF-8 JSON array of 1–1,000 rows up to 1 MiB to `node tools/replay.cjs input.json` or standard input with `-`. The CLI accepts a common `--delay` from 0 through 86,400 seconds, default 15. Use a shared relative clock starting at zero. All ends are exclusive. Use safe integers in decimal notation, with no fractional or exponent form. Every key in this example is required. Extra and duplicate keys fail.

~~~json
[{
  "id":"sample", "sku":"Q", "currency":"KRW", "ceiling":700000,
  "intent":"watch", "until":300, "revoked_at":null,
  "windows":[{"start":60,"end":100,"total":690000}],
  "checks":[{
    "at":75,
    "before":{"sku":"Q","currency":"KRW","stock":true,"total":690000,"valid_until":300},
    "after":{"sku":"Q","currency":"KRW","stock":true,"total":690000,"valid_until":100}
  }]
}]
~~~

| Input | Meaning |
| --- | --- |
| id, sku, currency | Unique watch ID, exact variant and uppercase three-letter currency. IDs and SKUs allow 1–64 ASCII letters, numbers, dots, underscores and hyphens. Exclude single and double dots. |
| ceiling, total | Positive integer minor units. Include every mandatory charge. A quote with a null total explicitly withholds costs. |
| intent, until, revoked_at | Only watch authorizes a read or display. Use interest and browse for silence controls. Authority stops at the earlier deadline or withdrawal. Use null for no withdrawal. |
| windows | From 0 to 64 ordered non-overlapping intervals during which the buyer could order the exact variant at that total. Include high prices. Gaps imply verified unavailability. Use [] for confirmed absence, null for incomplete history. |
| checks | 1–64 strictly increasing instants with paired before and after observations. Quote expiry is independent of checkout. Use the string "unreadable" for an observed extraction failure and null for missing evidence. |

## Interpret the result

Each reader processes the same schedule independently. A quote may trigger a display if scope matches, stock is true and the known total is within budget. Permission and quote validity must hold at the check and at display. The fixed delay preserves the order of pending candidates. If one expires, a later check can still qualify. Only the grader sees checkout. Any affordable interval overlapping permission makes that watch eligible once, even if every check missed it.

The first display consumes the watch. A hit requires the exact delivered total at that instant. Timely means at most 900 seconds from the first eligible opening, including time between successive promotions. The field pilot separately uses strictly under 15 minutes. An incorrect display on an eligible watch counts as both invalid and missed. A negative watch or permission control with no display counts as quiet. A missed watch reports the last suppression reason. The decision check number starts at one.

An unknown ledger or a missing authorized quote before the decision excludes the pair. A known incorrect display on the other side remains in `unpairedInvalid`. Later missing snapshots cannot undo a first display. The tool counts all incomplete authorized check pairs in `missingChecks`. The read count measures scheduled opportunities per side, including simulated checks after a decision. It cannot establish actual network cost.

The report omits raw aliases and amounts. Elapsed times and outcomes can still reveal business information. A normal run returns 0 on valid data. With `--require-clean` exit 1 means incomplete evidence, no eligible case, no exercised negative, a missed opportunity or any incorrect display on the revised side. The negative must include an in-scope, priced proposed observation valid through display under active permission. Invalid input returns 2. Passing covers only the supplied cases. The tool cannot discover omitted watches, prove the independence of the ledger or observe a device. Use [assignment reconciliation](../pilot/reconcile.md) for a registered field trial.
