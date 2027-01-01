# What does a single SKU lookup save?

**When a tool already exists, ask it for the selected variant. When the shop already serves just that variant, use the smaller direct response.** On this fixture the application request and result occupied 500 bytes. The same terms in a single self-contained Product used 410 bytes.

The [runner](../optional/stream/catalog-context.cjs) builds one public JSON-LD graph per catalog size with a shared domestic shipping rate. It opens the [local MCP server](catalog-stdio.md), discovers its tool and makes five calls per size, sampling the first through last items with repetition for small inputs. It checks each price against a separately constructed expected amount, the whole graph and the selected self-contained Product. These synthetic fixtures share a fixed SKU width and price length.

## Application data per decision

| Products | One public graph, bytes | Graph / call after discovery | Graph / (discovery + call) | Calls below one cached graph, including discovery |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 449 | 0.90× | 0.22× | 0 |
| 10 | 2,384 | 4.77× | 1.18× | 1 |
| 100 | 21,734 | 43.47× | 10.73× | 40 |
| 500 | 107,734 | 215.47× | 53.18× | 212 |

One tool listing accounts for 1,526 bytes. A call uses 71 bytes for the name and arguments and 429 bytes for the SDK result, including both the text and structured forms. The structured object alone uses 127 bytes. The first lookup including the listing is 2,026 bytes. The graph column counts just the raw JSON-LD block and excludes snapshot metadata. See the [machine-readable result](../results/catalog-context.json).

With one unchanged graph cached by the caller, 41 lookups for 100 products already cost more application bytes than that graph. For 500 products the crossover is 213. A newly published revision can change that choice. Use a shared cache only for identical public terms and verify freshness before a decision.

These are UTF-8 lengths of compact JSON serialized from application values. The calculation excludes protocol initialization, framing, headers, compression, server installation, model prompts and the request for the comparison file. It measures neither tokens nor time, energy, total network cost or alerts. The server still reads the file on every call and traverses the catalog. The comparison is useful only if the caller would otherwise consume the entire graph.

## Reproduce

Install the [optional Node packages](stream.md#reproduce), then run `node optional/stream/catalog-context.cjs` from the project root. The runner compares its result byte for byte with the saved report. The [unit tests](../tests/dollars.test.cjs) also check the graph sizes and cache crossover without any SDK installation.
