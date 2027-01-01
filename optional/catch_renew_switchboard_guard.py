"""Exploratory third run. Only the two slower SSE arms get a three-second check."""

from unittest.mock import patch

from . import catch_renew_switchboard_live as live


def main():
    service = live.hub.service

    def guard(*args, interval, **kwargs):
        assert interval in (1, 9)
        return service(*args, interval=min(interval, 3), **kwargs)

    with patch.object(live.hub, "service", guard):
        live.main()


if __name__ == "__main__":
    main()
