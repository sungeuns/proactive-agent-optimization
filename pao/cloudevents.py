"""Strict PAO binding of the CloudEvents 1.0 structured JSON format.

An operator must authenticate the sender before calling decode. This is a
representation converter. The event's source string cannot authenticate a peer.
"""

import re

from .core import EVENT, check_event, require

SOURCE = "https://shop.example"
TYPE = "example.shop.offer.changed.v1"


def wrap(event, now):
    data = check_event(event, now)
    return {
        "specversion": "1.0",
        "id": event["eventId"],
        "source": SOURCE,
        "type": TYPE,
        "time": event["timestamp"],
        "subject": "offers/" + data["sku"],
        "datacontenttype": "application/json",
        "data": dict(data),
    }


def decode(message, now, *, authenticated_source):
    require(authenticated_source == SOURCE, "unknown publisher")
    require(
        type(message) is dict
        and set(message)
        == {
            "specversion",
            "id",
            "source",
            "type",
            "time",
            "subject",
            "datacontenttype",
            "data",
        }
    )
    require(message["specversion"] == "1.0" and message["source"] == SOURCE)
    require(
        message["type"] == TYPE and message["datacontenttype"] == "application/json"
    )
    # The CloudEvents JavaScript SDK serializes whole seconds with .000Z.
    # Preserve the exact instant. Never round fractional seconds or alter signed bytes.
    stamp = message["time"]
    require(isinstance(stamp, str))
    if re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.000Z", stamp
    ):
        stamp = stamp[:-5] + "Z"
    event = {
        "name": EVENT,
        "eventId": message["id"],
        "timestamp": stamp,
        "data": message["data"],
    }
    data = check_event(event, now)
    require(message["subject"] == "offers/" + data["sku"])
    return event
