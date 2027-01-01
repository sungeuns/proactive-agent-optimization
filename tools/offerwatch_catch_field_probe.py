"""Optional local quote fallback. Never enlarge the user's total probe budget."""

from tools import offerwatch_catch_field_cases as cases

app = cases.app
T = cases.T
COUNTS = (2, 5, 10, 25, 100)
BUDGETS = (1, 2, 5, 10, 25, 100)
PATTERNS = ("rank1", "stale", "shared_old", "resume")
STRATEGIES = ("html", "jsonld_id", "spare")


def trial(prior, current, interest, budget, now, checkout):
    tick = now

    def record(sku):
        nonlocal tick
        answer = checkout(sku)
        tick = answer["now"]
        return answer

    result = app.trial(prior, current, interest, budget, now, record)
    skipped = {sku for sku, _ in result["checks"]}
    left = budget - len(skipped)
    if (
        not left
        or result["card"]
        or not interest["consent"]
        or tick >= current["at"] * 1000 + 5000
    ):
        return result
    if result["checks"] and result["checks"][-1][1] in ("withdrawn", "stale"):
        return result
    order = [k for k in interest["order"] if k not in skipped]
    if not order:
        return result
    remainder = dict(
        interest,
        order=order,
        reviewed={k: v for k, v in interest["reviewed"].items() if k not in skipped},
    )
    second = app.trial(
        prior, app.columns(current, False), remainder, left, tick, checkout
    )
    return {
        "checks": result["checks"] + second["checks"],
        "candidates": result["candidates"] + second["candidates"],
        "card": second["card"],
    }


def simulate(n, budget, case, policy):
    cases.need(policy in STRATEGIES and case in PATTERNS)
    cases.need(n in COUNTS and budget in BUDGETS and budget <= n)
    old, board, receipt, private = cases.fixture(case, T, n, 0)
    kind = policy if policy != "spare" else "jsonld_id"
    parsed = app.parse(app.render(board, kind), kind)
    check = trial if policy == "spare" else app.trial
    hits = calls = 0
    tick = T * 1000 + 100

    def checkout(sku):
        nonlocal tick
        tick += 2
        return {
            "quote": cases.quote(case, board, receipt, sku, tick),
            "now": tick + 1,
            "consent": True,
        }

    for i in range(n):
        tick = T * 1000 + 100
        interest = dict(private, order=private["order"][-i:] + private["order"][:-i])
        outcome = check(old, parsed, interest, budget, tick, checkout)
        queries = [k for k, _ in outcome["checks"]]
        cases.need(len(set(queries)) == len(queries) <= budget)
        if outcome["card"]:
            cases.need(outcome["card"]["sku"] == cases.SKU)
            hits += 1
        calls += len(queries)
    return {"cards": hits, "calls": calls}
