"""Single local, synthetic MCP tool over stdio. No accounts, network or watches."""

import json
import re
import sys
import time

VERSION = "2025-11-25"
NAME = "get_coupon_timing"
LABEL = "LAB-LIGHTS"
CHECK = {"type": "string", "pattern": "^[a-f0-9]{32}$"}
SECOND = {"type": "integer", "minimum": 1000000000, "maximum": 9999999999}
FIELDS = {
    "label": {"type": "string", "const": LABEL},
    "check": CHECK,
    "read": SECOND,
    "until": SECOND,
    "expires": {"anyOf": [SECOND, {"type": "null"}]},
    "last": {"type": ["boolean", "null"]},
}


def schema(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


TOOL = {
    "name": NAME,
    "description": "Read timing for one synthetic local coupon. A check signal only. No price, purchase, stock, reservation or notification.",
    "inputSchema": schema({"check": CHECK}),
    "outputSchema": schema(FIELDS),
    "annotations": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "openWorldHint": False,
    },
}


def sample(check):
    now = int(time.time())
    return {
        "label": LABEL,
        "check": check,
        "read": now,
        "until": now + 10,
        "expires": None,
        "last": True,
    }


def second(value):
    return type(value) is int and SECOND["minimum"] <= value <= SECOND["maximum"]


def call(params, fetch, seen):
    error = {
        "isError": True,
        "content": [{"type": "text", "text": "No usable test observation."}],
    }
    if (
        type(params) is not dict
        or params.get("name") != NAME
        or params.keys() - {"name", "arguments", "_meta"}
    ):
        return error
    args = params.get("arguments")
    if type(args) is not dict or args.keys() != {"check"}:
        return error
    token = args["check"]
    if (
        type(token) is not str
        or not re.fullmatch(CHECK["pattern"], token)
        or token in seen
        or len(seen) >= 128
    ):
        return error
    seen.add(token)
    d = fetch(token)
    now = int(time.time())
    if (
        type(d) is not dict
        or d.keys() != FIELDS.keys()
        or d["label"] != LABEL
        or d["check"] != token
        or not second(d["read"])
        or not second(d["until"])
        or not d["read"] <= now < d["until"] <= d["read"] + 10
        or (
            d["expires"] is not None
            and (not second(d["expires"]) or d["expires"] <= now)
        )
        or (d["last"] is not None and type(d["last"]) is not bool)
    ):
        return error
    return {
        "isError": False,
        "structuredContent": d,
        "content": [{"type": "text", "text": json.dumps(d, separators=(",", ":"))}],
    }


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def serve(fetch):
    seen = set()
    phase = "new"
    for _ in range(180):
        raw = sys.stdin.buffer.readline(16385)
        if not raw or len(raw) > 16384:
            return
        try:
            data = json.loads(raw.decode(), object_pairs_hook=unique)
            if type(data) is not dict or data.get("jsonrpc") != "2.0":
                return
            method = data.get("method")
            params = data.get("params", {})
            if (
                method == "notifications/initialized"
                and "id" not in data
                and phase == "started"
            ):
                phase = "ready"
                continue
            if "id" not in data:
                continue
            if type(data["id"]) not in (str, int):
                return
            reply = {"jsonrpc": "2.0", "id": data["id"]}
            if phase == "new" and method == "initialize":
                reply["result"] = {
                    "protocolVersion": VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "lantern-local-lab", "version": "0.2.0"},
                }
                phase = "started"
            elif phase == "ready" and method == "tools/list":
                reply["result"] = {"tools": [TOOL]}
            elif phase == "ready" and method == "tools/call":
                reply["result"] = call(params, fetch, seen)
            elif phase == "ready" and method == "ping":
                reply["result"] = {}
            else:
                reply["error"] = {
                    "code": -32601,
                    "message": "Unavailable in local demo",
                }
            print(json.dumps(reply, separators=(",", ":")), flush=True)
        except (ValueError, TypeError, RecursionError, BrokenPipeError):
            return


if __name__ == "__main__":
    if sys.argv[1:] != ["--sample"]:
        sys.exit("Use --sample for the local synthetic MCP demonstration.")
    serve(sample)
