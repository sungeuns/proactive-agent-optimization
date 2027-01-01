"""Fixed seller edits and isolated offline receiver artifact."""

from tools import offerwatch_renew_runner as agent

from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import source
from .catch_renew_pocket_kit import MODULES

A = [95000, 4000, 4000, 0]
D = [96000, 4000, 4000, 0]
B = [96000, 4001, 4000, 0]
C = [96000, 4000, 4001, 0]
H = [100000, 4000, 4000, 0]
L = [95000, 3000, 3000, 0]
S = [96000, 9000, 9000, 1]
CASES = (
    ("early_fee", [D, B, [96000, 3999, 3999, 0], D]),
    ("late_fee", [A, D, C, D]),
    ("early_unit", [A, H, L, D]),
    ("late_unit", [A, L, H, D]),
    ("split", [A, [99000, 1000, 1000, 0], [95000, 5000, 5000, 0], D]),
    ("held", [A, S, [96000, 4000, 4000, 1], D]),
    ("release", [A, S, [96000, 9000, 9000, 0], D]),
    ("opposite", [A, B, C, D]),
    ("first", [H, [99000, 3000, 3000, 0], L, D]),
    ("drift", [A, H, L, D, [101000, 4000, 4000, 0]]),
    ("revoked", [A, H, L, D]),
    ("expensive", [A, H, L, [98000, 4000, 4000, 0]]),
)
ZONES = ("63122", "04524")
CAP = 100000
WINDOW = 8000
MODES = agent.MODES
FILES = tuple(
    "tools/offerwatch_renew_" + m + ".py"
    for m in (*MODULES, "show", "show_app", "runner")
)


def package():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_runner import main\nraise SystemExit(main())\n",
            "tools/__init__.py": b"",
            **{n: source(n) for n in FILES},
        }
    )
