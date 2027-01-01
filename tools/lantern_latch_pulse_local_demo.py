"""No network, store or customer. Replay a dated product on a simulated local clock."""

import tempfile
from pathlib import Path
from unittest.mock import patch

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_local as local


def demo():
    with tempfile.TemporaryDirectory() as folder:
        source, device, baseline = [
            Path(folder) / x for x in ("source", "agent", "standard")
        ]
        revisions = []
        for i in range(40):
            value = 98000 if i == 1 else 95000
            at = f"2026-12-01T10:{i:02}:00+09:00"
            period = "2026-12-01T10:00:00+09:00/2026-12-01T18:00:00+09:00"
            raw = (
                "id,price,sale_price,sale_price_effective_date,shipping,availability,observed_at\n"
                f"COFFEE,120000 KRW,{value} KRW,{period},KR:::4000 KRW,in_stock,{at}\n"
            ).encode()
            with patch.object(p.f, "now", return_value=p.importer.timestamp(at) + 10):
                p.publish(baseline, "Cafe", raw)
                step = local.capture(source, "Cafe", raw)
                if i == 0:
                    local.enroll(device, source, "Cafe", {"COFFEE": 100000})
                if step["status"] in ("created", "changed"):
                    revisions.append(i + 1)
        with patch.object(p.f, "now", return_value=p.importer.timestamp(at) + 10):
            work = local.follow(device, source, "Cafe")
        try:
            p.fetch(baseline, 1)
        except ValueError:
            return {
                "observations": p.fetch(baseline, 0)["head"][0],
                "stored_at": revisions,
                "through": work["through"],
                "recheck": work["pending"],
                "ordinary_window_exceeded": True,
                "sent": False,
                "may_display": False,
            }
        raise ValueError("Expected a bounded log")
