# A corrected price across a local MCP restart

A seller withdrew a $40.99 offer before the agent wrote its inbox. **The watch without another read recorded $40.99. The watch that read the correction waited and recorded $42.98 once at the next qualifying revision.** A third watch, revoked before the first decision, stayed silent. These are three synthetic one-shot grants on one fixed path.

The [runner](../optional/catalog_bridge.py) starts a real [Node MCP server](catalog-stdio.md) from the [Python client](https://pypi.org/project/mcp/2.4.1/) and reads the public catalog over standard input and output. The only tool inputs are Q and USD. The harness supplies the changes, schedule and synthetic approvals locally. There is no automatic notification when the file changes. The private [decision store](../pao/core.py) uses a temporary SQLite database. The store retains the minimum observed revision and rechecks the grant in the inbox transaction.

## What crossed the boundary

The [publisher](prepare-catalog.md) declares a fixed $2.99 shipping charge, all mandatory charges included and an inclusive last day in America/New_York. The upper limit of $42.98 stays in the agent. Each successful read checks that the structured quote agrees with its JSON text copy, matches the requested SKU and currency, and is valid now for at most 60 seconds from observation. The inbox checks the deadline again at commit.

| Revision | Delivered amount in the fixture | Observation |
| --- | --- | --- |
| 1 | $52.98 | Initial read and activation read. All watches start above the limit. |
| 2 | $42.99 | One cent too high. |
| 3 | Sold out | No payable total returned. |
| 4 | $40.99 | Hold a pending candidate. Revoke one grant. |
| 5 | $52.98 | Publish the correction. The control commits the unexpired candidate. A separate call reads revision 5 before the main watch commits. |
| 5 after restart | $52.98 | Reopen the database and start a second MCP process. Reject pending revision 4 as behind, then reread 5. |
| 6 | $42.98 | One inbox record for the main watch. A second attempt finds the grant completed. |

The [saved result](../results/catalog-bridge.json) separates the no-recheck control from the main and revoked watches. Across all three grants there were two local entries, one intentionally incorrect. Eight tool calls include the extra check and the restart read. Both connections used the 2026-07-28 protocol.

## Reproduce locally

Use Linux, Node 24, Python 3.12, the system time zone database and the [locked Node dependencies](stream.md#reproduce). To isolate the optional SDK, run these commands from the repository root. The first installation downloads packages. The exercise needs no network access, account or client configuration.

~~~sh
python3.12 -m venv artifacts/catalog-sdk
artifacts/catalog-sdk/bin/python -m pip install --only-binary :all: mcp==2.4.1
artifacts/catalog-sdk/bin/python -B -m optional.catalog_bridge
~~~

The check compares the entire result to the saved report and fails on any changed assertion. The [offline tests](../tests/test_catalog_bridge.py) use the same quote validator without either SDK.

## Limits

A higher observed revision can invalidate a pending quote. A change that occurs **after** the last read can still be missed. The consumer trusts the configured publisher to use a new revision for each change. A minimum revision alone cannot expose changed data reusing that revision after a server restart. This fixture reopens state in the same Python interpreter. It never measures an independent checkout, a phone display, real subscriptions, latency or the frequency of real withdrawals. See [the browser trial](markup-browser.md) for a case where two fresh public sources share the same mistake.
