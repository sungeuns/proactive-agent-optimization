# Recheck an announced sale after a local restart

**A quote can be fresh enough for a catalog and still predate a requested check.** The local MCP server returned a $42.98 quote observed one second before the opening. The scheduled agent rejected it. A second grant found $42.99, one cent above its limit. Only the third grant recorded $42.98, observed at its own due time.

The [runnable example](../optional/opening_bridge.py) connects the [JavaScript window reader](../docs/window.js), the [SQLite schedule](schedule.md), a real [MCP stdio lookup](catalog-bridge.md) and the [agent inbox](../pao/core.py). It uses synthetic offers and local approvals. The one provisional receipt is a database record. The example makes no independent checkout, device display or shopper response measurement.

## Run the example

Use the same [optional SDK setup](catalog-bridge.md#reproduce-locally) as the catalog bridge. From the repository root run the following with those dependencies installed. Runtime needs no network, remote account or client configuration.

~~~sh
artifacts/catalog-sdk/bin/python -B -m optional.opening_bridge
~~~

The command runs the integration and compares its JSON report byte for byte with the [saved result](../results/opening-bridge.json). Append `--save` only to deliberately replace that file. The test run used Python MCP 2.4.1 and Node MCP 2.6.0, with protocol 2026-07-28 on both connections. These supporting checks need no MCP SDK.

~~~sh
node tests/window.test.cjs
python3 -B -m unittest discover -s tests -p test_schedule.py -v
python3 -B -m unittest discover -s tests -p test_opening_bridge.py -v
~~~

## Trace one synthetic opening

The public announcement only supplies a future window. This sample shows its shape with fixed dates. The runner substitutes relative UTC instants at execution.

~~~json
{
  "@context": "https://schema.org",
  "@type": "Product",
  "sku": "Q",
  "offers": {
    "@type": "Offer",
    "priceCurrency": "USD",
    "validFrom": "2030-01-01T00:00:05Z",
    "validThrough": "2030-01-01T00:00:50Z"
  }
}
~~~

1. The host extracts the interval for Q and USD. It separately reads the fixed-market catalog twice for setup and activation. Both calls return revision 1 at $52.98 delivered. Six individual watches share this public observation. Each requests one alert up to $42.98. Five separately authorize a scheduled read. Seed 4361 shuffles registration order.
2. The synthetic seller supplies schedule revision 11. A higher schedule revision cancels one timer. The host revokes another watch. Neither consumes a scheduled read. A sixth watch lacks the extra permission and receives no timer.
3. The first MCP connection closes. A new agent instance opens the same SQLite database in the same Python interpreter. A second Node server starts. The host advances its injected clock directly to each next due instant. It never polls the seller for a change.
4. Each claim spends that watch's single attempt before lookup. The MCP tool receives only `{"sku":"Q","currency":"USD"}`. The limit, approvals, IDs and calendar remain private to the host. The publisher supplies $2.99 shipping and asserts all mandatory charges are included.

| Due relative to opening | Catalog revision | Observed relative to due | Total | Decision |
| ---: | ---: | ---: | ---: | --- |
| 0 s | 2 | −1 s | $42.98 | Predates the check |
| +1 s | 3 | 0 s | $42.99 | Above the ceiling |
| +2 s | 4 | 0 s | $42.98 | One local receipt |

These are three distinct grants, each with a different delay and no retries. A final reopen verifies the single receipt and no remaining claim.

## Timing boundaries and limits

The fixture begins 15 seconds before the runner's wall clock. Its opening is five synthetic seconds later. The agent clock advances by event, while the Node server checks its real UTC clock against the 60-second freshness limit. The short backdated interval avoids sleeps and future-dated snapshots. A long system pause can invalidate the fixture. Relative times and outcomes enter the report. Wall-clock timestamps and private watch IDs stay out.

The [ordinary quote validator](../optional/catalog_bridge.py) checks identity, currency, amount, observation, expiry and freshness. This example also requires observation **at or after the claimed due time**, even if a delayed check falls after opening. The transaction that spends the timer returns its own due time and exclusive deadline because a previously inspected timer can be replaced. The example caps quote validity at that deadline through inbox commit. A new withdrawal after the last lookup can still be missed.

The fixture measures five catalog reads in total. It does not test a background wake service or estimate an effect across merchants. See the [timing experiment design](opening-plan.md) for the separate comparison of read schedules.
