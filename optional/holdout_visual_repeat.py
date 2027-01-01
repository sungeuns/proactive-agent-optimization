"""Run the same rendering probe on the eight replication layouts only."""

from . import holdout_visual
from .holdout_pages import REPLICATION

REPORT = holdout_visual.REPORT.with_name("holdout-visual-repeat.json")


if __name__ == "__main__":
    holdout_visual.main(REPLICATION, REPORT)
