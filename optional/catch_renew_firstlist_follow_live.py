"""Run the shipped client against loopback HTTP backed by a real temporary product API."""

import json
import sys
import threading
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstlist_follow as client

from . import catch_renew_firstlist_store as lab

need = lab.need
ROOT = lab.ROOT
EXAMPLE = ROOT / "examples/firstlist.json"
PLAN = ROOT / "research/catch-renew-firstlist-follow.ko.md"
OUT = ROOT / "results/measured/catch-renew-firstlist-follow.json"
SETUP = lab.prepare


def sources():
    files = [
        Path(__file__).resolve(),
        Path(client.__file__),
        Path(client.protocol.__file__),
        EXAMPLE,
        PLAN,
        Path(lab.__file__),
        lab.PLUGIN,
    ]
    return {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in files}


def prepare(folder):
    SETUP(folder)
    trial = folder / "trial.php"
    before = trial.read_text()
    marker = "if ($action==='edit'){"
    need(before.count(marker) == 1)
    trial.write_text(
        before.replace(
            marker,
            marker
            + """
        if (!empty($input['fail'])) add_filter('upload_dir', static function($v){
            $v['error']='Simulated outage';
            return $v;
        });""",
        )
    )
    p = folder / "manual.php"
    code = p.read_text()
    mark = "if ($op==='write')"
    need(code.count(mark) == 1)
    p.write_text(
        code.replace(
            mark,
            """if ($op==='list') {
        first_ok(!get_current_user_id());
        parse_str($input['query'],$args);
        first_ok($args['rest_route']==='/wc/store/v1/products' && $args['include']==='10');
        $req=new WP_REST_Request('GET',$args['rest_route']);
        $req->set_query_params($args);
        $res=rest_do_request($req);
        first_ok($res->get_status()===200);
        $data=rest_get_server()->response_to_data($res,false);
        first_ok(count($data)===1 && $data[0]['id']===10);
        ow_reply($data);
    }
    """
            + mark,
        )
    )


def test(shop):
    events = []
    config = json.loads(EXAMPLE.read_bytes())
    need(config[0]["id"] == shop.seed["id"])
    need(shop.call("auto", "activate")["active"])
    for other in (False, True):
        need(shop.call("auto", "edit", state="enable", other=other)["saved"])

    def price(n, other=False):
        r = shop.call("knock", "move", price=n, other=other)
        need(r == {"price": n, "error": False})

    price(118000)

    def api(path):
        need(path == client.PRICE + "10")
        return json.dumps(shop.call("list", query=path.split("?")[1])).encode()

    old = api(client.PRICE + "10")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            kind = (
                self.path.removeprefix(client.BASE)
                if self.path.startswith(client.BASE)
                else "product"
            )
            need(
                kind
                and not self.headers.get("Cookie")
                and not self.headers.get("Authorization")
            )
            need(
                self.headers.get("Cache-Control") == "no-cache, no-store"
                and not self.headers.get("If-None-Match")
            )
            status = 200
            if kind != "product":
                if kind == "counts.txt":
                    raw = (
                        frozen_counts
                        if scenario == "joint"
                        else (shop.path / kind).read_bytes()
                    )
                elif scenario in ("stuck", "joint"):
                    raw = frozen[kind].encode()
                else:
                    raw = shop.files()[kind].encode()
                if scenario == "missing" and "-" in kind:
                    status = 404
                    raw = b""
            elif scenario == "stale":
                raw = old
            elif scenario == "broken":
                status = 503
                raw = b""
            else:
                raw = api(self.path)
            requests.append([kind, status, len(raw)])
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            agent = client.Follower(config, client.local(server.server_port))
            for scenario in (
                "start",
                "same",
                "other",
                "discount",
                "again",
                "up",
                "missing",
                "broken",
                "recover",
                "stale",
                "retry",
                "end",
                "withdraw",
                *(["quiet"] * 12),
            ):
                if scenario == "other":
                    shop.call("knock", "repeat", count=128, other=True, raw=False)
                if scenario == "discount":
                    price(105000)
                    shop.call("knock", "repeat", count=64, other=True, raw=False)
                if scenario == "up":
                    price(118000)
                if scenario == "missing":
                    price(105000)
                if scenario == "broken":
                    price(117000)
                if scenario == "stale":
                    old = api(client.PRICE + "10")
                    price(105000)
                if scenario == "withdraw":
                    shop.call("auto", "edit", state="disable")
                requests = []
                decision = agent.step()
                events.append(
                    {
                        "scenario": scenario,
                        "requests": requests,
                        "decision": decision,
                        "cursor": agent.cursor,
                    }
                )
                if scenario != "quiet":
                    print(scenario, decision, file=sys.stderr, flush=True)
            comparison = []
            need(shop.call("auto", "edit", state="enable")["saved"])
            for failure in ("ok", "stuck", "joint"):
                price(118000)
                agent = client.Follower(
                    config, client.local(server.server_port), counts=True
                )
                frozen = shop.files()
                frozen_counts = (shop.path / "counts.txt").read_bytes()
                phases = []
                for index in range(14):
                    scenario = "normal" if index in (0, 13) else failure
                    if index == 1:
                        if failure == "ok":
                            shop.call(
                                "knock", "repeat", count=65, other=True, raw=False
                            )
                        else:
                            price(105000)
                    requests = []
                    decision = agent.step()
                    phases.append({"requests": requests, "decision": decision})
                comparison.append({"case": failure, "phases": phases})
                print(
                    failure,
                    [x["decision"] for x in phases[-2:]],
                    file=sys.stderr,
                    flush=True,
                )
            before = shop.files()
            need(not shop.call("auto", "edit", state="disable", fail=True)["saved"])
            held = shop.files() == before
            price(104000)
            restored = shop.files()
            need(
                held
                and json.loads(restored["head.json"])["end"] == 0
                and set(restored) == {"head.json", "tail.json"}
                and before["head.json"] != restored["head.json"]
            )
            need(not shop.call("auto", "deactivate")["active"])
            need(not shop.files() and not (shop.path / "counts.txt").exists())
        finally:
            server.shutdown()
            worker.join(timeout=4)
    return {
        "versions": shop.versions,
        "events": events,
        "counts": comparison,
        "withdrawal": {
            "oldFilesOnError": held,
            "clearedOnRetry": True,
            "deactivated": True,
        },
    }


if __name__ == "__main__":
    lab.isolated()
    results = []
    with patch.object(lab, "prepare", prepare):
        for zone in ("Asia/Seoul", "UTC"):
            with lab.shop(zone) as s:
                results.append(test(s))
    print(json.dumps({"sources": sources(), "shops": results}, indent=2))
