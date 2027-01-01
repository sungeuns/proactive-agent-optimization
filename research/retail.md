# How often do retail orders overlap?

**Only 3,668 of 517,256 invoice–product pairs shared a minute, product code, country and unit price with at least one other invoice.** Giving each group one hypothetical lookup would remove 1,926 lookups, or 0.37%. Even a full week produced no group of 100. These are transaction coincidences. The dataset contains no watch registrations, quote reads or alert receipts.

The [local HTTP experiment](fanout.md) placed 100 simultaneous watches on one public offer and measured 100× fewer change callbacks and 90× fewer change reads. With 100 different offers both factors were 1×. The retail counts test how sensitive such a calculation is to the assumed overlap. The denominator here is one hypothetical lookup per matching group, with no updates, retries or early completions.

| Fixed window | Groups | One-member groups | Largest group | Pairs in groups of 10+ | Pairs / groups | Factor with 10-member cap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Minute | 515,330 | 513,588 | 5 | 0 | 1.0037× | 1.0037× |
| Hour | 470,637 | 432,004 | 20 | 375 | 1.0991× | 1.0990× |
| Midnight to midnight | 358,419 | 266,784 | 21 | 5,445 | 1.4432× | 1.4419× |
| Noon to noon | 365,819 | 276,979 | 22 | 4,785 | 1.4140× | 1.4129× |
| Seven days | 195,319 | 106,009 | 86 | 119,245 | 2.6483× | 2.5441× |

The cap splits each group into batches of at most ten. On the daily panel this costs 310 additional hypothetical lookups. In the separate HTTP loss test, a failed first delivery during a one-second sale affected ten people in a group of ten and 100 in a group of 100. A merchant can measure concurrent, explicitly authorized watches per **interchangeable public quote** and the impact of one lost callback before choosing a group size.

Long-lived watches can overlap even when purchases happen on different days. Conversely, identical unit prices and countries can mask different taxes, shipping, eligibility or inventory. Country records residence. Prices are observed at purchase. Neither establishes what a receiver knew when a promotion started. Waiting a week to combine lookups could miss the entire sale. These factors quantify one grouping rule on one store and cannot predict live savings.

## Source and transformations

Adapted from **Daqing Chen (2015), Online Retail**, UCI Machine Learning Repository, licensed under CC BY 4.0. The source covers a UK online retailer selling gifts, including wholesale orders, from December 1, 2010 through December 9, 2011. This project filters, deduplicates and aggregates the records. Only aggregate results are published here. [Dataset and download](https://archive.ics.uci.edu/dataset/352/online+retail) · [DOI](https://doi.org/10.24432/C5BW33) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

1. Start with 541,909 lines. Exclude 11,805 cancellation or nonpositive quantity or price lines. Discard 2,379 further lines whose codes fall outside the chosen pattern of five digits followed by zero or more ASCII letters.
2. Keep the first remaining occurrence of each invoice and product code in workbook order. This removes 10,469 repeats and leaves 3,900 distinct codes. Each pair counts once regardless of quantity. Customer identifiers play no part.
3. Match the exact code, country and stored unit price within each fixed local time window. Use midnight on December 1, 2010 as the origin, including for seven-day windows. Shift the daily boundary by twelve hours for the noon sensitivity. Count members in large groups separately from the number of groups.

## Reproduce

The [fast tests](../tests/test_retail.py) use invented lines and the [saved aggregates](../results/retail.json). The optional [full check](../optional/retail.py) uses Python 3.10+ with openpyxl 3.1.5 and the original UCI download at `artifacts/online-retail.zip`. It checks the archive SHA-256 and the workbook columns, then compares the regenerated output byte for byte.

~~~sh
python3 -B -m unittest discover -s tests -p test_retail.py -v
python3 -B -m optional.retail --check
~~~

A second read-only pass over the workbook used an in-memory SQLite unique constraint for invoice and product, separate calendar components for binning and SQL counts for each group size. It reproduced all five panels, including the capped counts and both tail thresholds.
