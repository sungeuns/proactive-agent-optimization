# OfferWatch Resume • offline interoperability exercise

Can your store and agent recover the same deal after a gap? This is a test of the existing weekly `OfferWatch-Resume-preview-1` snapshot. It uses Unix **milliseconds**, unlike the separate offer.changed examples. The host owns authentication, clock, enrollment, withdrawals, replay protection, private durable state and any cart or display. These fixtures make no network request. Never send a watch to the merchant. Never show, schedule or buy from a result here.

## Local harness

For the exercise, one trusted JSON object per input line, one compact JSON result per output line, in order, no logging of inputs. Lines are local test calls with unique keys, valid UTF-8, no byte-order mark, at most 32 MiB, no embedded newlines. Ordinary whitespace and key order are free in this wrapper. A rejected call produces exactly `{"status":"reject"}` and the next line still works. Reject missing and extra fields. All integer fields throughout are safe integers, never strings or booleans. Use ordinary base-10 integer literals in calls. All arrays have the given lengths unless variable by definition.

The seller reads a call like this one. Its result line is the canonical packet itself. The harness adds a newline, which is **outside** the packet.

```json
{"series":"shop","epoch":1700000000000,"catalog":[["PEN",90000,110000],["BOOK",91000,115000]],"width":5,"scope":0,"at":1700000008000,"firm":1700000013000,"sale":1700000060000,"ledger":[["BOOK",0,120000],["PEN",0,90000],["BOOK",100,99000],["BOOK",500,102000],["BOOK",2000,99000],["BOOK",2500,100000]]}
```

- `series` matches the whole ASCII pattern `[A-Za-z][A-Za-z0-9_.-]{0,47}`. A catalog has 1–100 distinct entries `[sku,low,high]` in fixed order. Each SKU matches the whole ASCII pattern `[A-Z][A-Z0-9_]{0,31}`. All amounts are 1–999999999999 KRW including shipping. Limits satisfy low ≤ high. Prices can fall outside the limit range. Assume continuous stock, one fixed region, cart and seller and uninterrupted coverage.
- Width is one of 1, 5, 10, 20, 100. For n items compute k = max(1, floor(n / width)). The group of zero-based catalog index i is floor(i × k / n). Scope selects exactly one group from 0 through k−1.
- Epoch is 1 through 253402300799999 − 604800000. End = epoch + 604800000. Require epoch ≤ at < end, at < firm ≤ min(end, at + 5000) and at < sale ≤ end. All these times are absolute. No implied 5-second delay.
- Ledger has 1–150000 triples `[sku,offset,total]`, all SKUs known. Every catalog item must open at offset 0. Per SKU, each subsequent offset strictly increases and the total must change. SKUs may interleave in any order. Each offset is an applied time from 0 through at − epoch. Reject future edits, even in other groups. Validate the complete ledger before selecting a group. The existing CSV host also checks revisions and stock before projecting to these triples.

## Packet

```json
{"at":1700000008000,"catalog":"8581e936ecf3dfb0712f52472f2af4bf2062aa8b87836a3dcf4c00b27e8baa50","epoch":1700000000000,"firm":1700000013000,"format":"OfferWatch-Resume-preview-1","rows":[["PEN",90000,[]],["BOOK",100000,[[100000,101999,1700000002000],[102000,115000,1700000000100]]]],"sale":1700000060000,"scope":0,"series":"shop","width":5}
```

Exactly these ten keys. Canonical bytes are compact ASCII JSON, keys sorted ascending by ASCII, arrays in specified order, plain unescaped strings, integers in shortest decimal, zero written 0, no other whitespace, no trailing newline. Maximum packet size is 12582912 bytes. Catalog is the lowercase SHA-256 hex digest of the **complete ordered catalog array** encoded by the same rules, including all other groups. The example packet itself hashes to `f6efa27394348715b5ee9fb90ee609f1d58310161d9aeb4a3671e7b27a4284b6`.

Every selected item has one row `[sku,currentTotal,intervals]` in catalog order. Consider every integer cap from low through high. Opening below or at cap creates no entry. At an edit with previous total > cap and next total ≤ cap, remember the absolute time of entry. Forget it when price rises above cap. Retain a surviving entry only if its time is strictly greater than max(epoch, at − 10800000). Compress adjacent caps with the same surviving time into maximal inclusive triples `[left,right,time]` in increasing order of cap. Omit caps without such an entry. Do not iterate through the entire cap domain. One efficient method scans changes backwards in this time window, starting with a ceiling equal to the current total. Each previous price contributes the range from max(low, ceiling) to min(high, previous − 1) at that change's time if nonempty. Then raise the ceiling to max(ceiling, previous).

## Private agent exercise

Export a synchronous CommonJS function `inspect(call)` as a named export, also usable as the line harness. Input fields are exactly `series,epoch,catalog,width,scope,sku,cap,start,stop,now,prior,pin,packet`. First five are expected binding like the seller input, including the **array**. The selected SKU belongs to that scope and cap is within its inclusive bounds. The trusted host calls only during active consent with epoch ≤ start ≤ now < stop ≤ end. All times here are absolute. Any violation rejects. A host must stop before calling on withdrawal or expiration.

`packet` is the **untrusted raw packet as an ASCII string**. Reject any noncanonical representation including duplicate keys, extra fields, whitespace, escapes, floats, negative zero or Unicode. Check a separately supplied trusted `pin` equal to the lowercase SHA-256 hex of those exact bytes. Never infer trust from a digest computed from the incoming message. Enforce all packet rules detectable without the ledger including deadlines, full binding and all rows. Intervals may be empty. Otherwise left starts at max(low,currentTotal), then equals previous right + 1 with no gap. Require left ≤ right ≤ high. Times strictly decrease within the row and lie in (max(epoch, at − 10800000), at]. At most 150000 intervals total. A packet alone cannot prove the truth or completeness of a seller's history.

The trusted prior state is null on first observation or exactly `{"at":...,"seen":...,"sale":...,"claimed":...}`. Require start ≤ prior.at < packet.at, epoch < prior.sale ≤ end. A clipped prior sale may already have ended. Seen is null or an entry time in (max(epoch,prior.at − 10800000),prior.at]. Claimed is 0 or a durable consumed entry in (start,prior.at]. Only evaluate a strictly newer snapshot with start ≤ at ≤ now. The host handles exact repeats from storage.

1. Find the entry at cap in the watched row or null. If non-null and ≤ prior.at it must equal prior.seen or reject. When it matches prior.seen and is non-null, effective sale is min(prior.sale, sale). Otherwise use sale.
2. Return exactly `{"status":"empty","pending":null}` if entry is null, at or before start, or at or before claimed (default 0).
3. Set until = min(firm, effective sale, entry + 10800000, stop). If now + 3630 ≥ until return exactly `{"status":"expired","pending":null}`.
4. Otherwise return exactly the following shape. Example with the packet above, SKU BOOK, cap 100000, start 1700000000500, stop 1700000060000, now 1700000008000, no prior and its independently fixed pin.

```json
{"status":"pending","pending":{"sku":"BOOK","total":100000,"origin":1700000002000,"at":1700000008000,"until":1700000013000}}
```

This private diagnostic result is only a candidate for a fresh cart check. The live host must recheck authorization, latest independent pin, price, stock, remaining time and actual device availability, and serialize a durable claim before any bounded local submission. An outage notice carries no such authority. Do not use line wrappers as a remote service or persist them as logs.
