"""Read a single local public FirstReturn file over stdio. No model tools or writes."""

import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_firstreturn as app
else:
    app = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("Return.py"))))

URI = "offerwatch://local/first-return"
VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")


def public(path):
    try:
        app.need(path.is_file() and not path.is_symlink())
        with path.open("rb") as stream:
            raw = stream.read(262145)
        app.need(len(raw) <= 262144)
        page = app.read_json(raw.decode("utf8"))
        return app.encode(page)
    except (ValueError, TypeError, OSError, RecursionError):
        return '{"status":"hold"}'


def rpc(path, request):
    app.need(type(request) is dict and request.get("jsonrpc") == "2.0")
    if "id" not in request:
        return None
    ref = request["id"]
    app.need(type(ref) in (str, int))
    base = {"id": ref, "jsonrpc": "2.0"}
    params = request.get("params", {})
    app.need(type(params) is dict)
    op = request.get("method")
    if op == "initialize":
        version = params.get("protocolVersion")
        result = {
            "protocolVersion": version if version in VERSIONS else VERSIONS[-1],
            "capabilities": {"resources": {}},
            "serverInfo": {"name": "offerwatch-firstreturn", "version": "0.1.0"},
        }
    elif op == "ping":
        result = {}
    elif op == "resources/list":
        result = {
            "resources": [
                {
                    "name": "Public price history",
                    "uri": URI,
                    "mimeType": "application/json",
                }
            ]
        }
    elif op == "resources/templates/list":
        result = {"resourceTemplates": []}
    elif op == "resources/read" and params.get("uri") == URI:
        result = {
            "contents": [
                {"uri": URI, "mimeType": "application/json", "text": public(path)}
            ]
        }
    else:
        return base | {"error": {"code": -32601, "message": "Unavailable"}}
    return base | {"result": result}


def serve(path):
    while raw := sys.stdin.buffer.readline(65537):
        if len(raw) > 65536:
            return
        try:
            response = rpc(path, app.read_json(raw.decode("utf8")))
        except (TypeError, ValueError, RecursionError):
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid request"},
            }
        if response:
            print(json.dumps(response), flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Use ReturnMCP.py /path/to/public.json")
    serve(Path(sys.argv[1]))
