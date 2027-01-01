"""Small offline data view of the verified regional quote cost replays."""

from . import catch_renew_crossing_cost as cost
from . import catch_renew_crossing_cost_shift as shift

LEVELS = (
    ("sparse", "64개 상품당 비서 1개"),
    ("one", "상품당 비서 1개"),
    ("eight", "상품당 비서 8개"),
    ("sixty_four", "상품당 비서 64개"),
)


def demand():
    """Count distinct seller checks separately from individual device requests.

    The 2023 price-width comparison uses eight watches. The breach count is from
    a separate 64-watch cohort where demand pauses for three periods.
    """
    main = cost.verified()
    policies = main["strata"]["observed"]["policies"]
    rows = []
    for key, label in LEVELS:
        p = policies[key]
        rows.append(
            {
                "label": label,
                "individual": p["independent"]["checks"],
                "merged": p["merged"]["checks"],
                "all": p["all"]["pre"],
                "hits": p["all"]["used"],
                "possible": p["possible"]["pre"],
                "limited": p["limited"]["checks"],
                "limitedWarm": p["limited"]["warm_agents"],
            }
        )
    earlier = shift.verified()
    eight = earlier["totals"]["eight"]
    return {
        "year": 2024,
        "priceRows": sum(main["info"]["daily_rows"]),
        "rows": rows,
        "shift": {
            "year": 2023,
            "priceRows": sum(earlier["info"]["daily_rows"]),
            "agents": eight["agents"],
            "merged": eight["keys"],
            "priorWarm": eight["limited_warm"],
            "widthWarm": eight["width_warm"],
            "priorChecks": eight["keys"] + eight["limited_waste"],
            "widthChecks": eight["keys"] + eight["width_waste"],
            "shops": earlier["info"]["shops"],
            "over": earlier["totals"]["pause"]["ratio_breach"],
        },
    }
