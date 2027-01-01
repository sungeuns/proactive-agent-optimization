"""Run the installed OpenClaw Telegram adapter against only an in-memory test API."""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/measured/catch-renew-watchtray-host.json"
PIN = "ee58b6e800cbd6aa577594be1fee2e424a40adb608d45cbd69d6caeb9fd0ff35"
ADAPTER = "dist/extensions/telegram/runtime-api.js"
CONTROLS = "dist/plugin-sdk/interactive-runtime.js"
HASHES = {
    "dist/fetch-transport-iWSl0Fvv.mjs": "f39e50ae63db154f0b67d417319543edbacc5d0315ca499580dec3f010429300",
    "package.json": "2b659085ac6804c6aec6de7fd79f9f1a7a96d7369957602d5597f8123e50c201",
    ADAPTER: "cd58b5a0d80010619db2f646ce12f8afffcf61499637ee252979b8619d8c003c",
    CONTROLS: "41a5fc5c651bd9b57b889f0e678c368312cd1550658ffa5edce06660cdb1db5d",
    "dist/send-J24iKqN7.mjs": "cab35928dd705e1d65905b94a39e6b5a0808c4d114312f5d573c70fb32083354",
    "dist/send-outbound-BXT6v2OQ.mjs": "77f4bed2abb9cf49e52ab924eebb603d4e38d95f8ddfd2f7dbdaafe2eb8a0431",
    "dist/text-chunk-limit-C3hJRPVU.mjs": "0acf6bca7465f43169d4689b675a600a267e85358cbdcae8a37eee69e62cb641",
    "dist/agent-control-BfmwiAcx.mjs": "db628578a3810cb3f210cb8e67e11037b5531ddec3f6bf3c050799b870d0f398",
}

SCRIPT = r"""
import {Socket} from "node:net";
import {Socket as Datagram} from "node:dgram";
import dns from "node:dns";
let attempts=0;
function forbidden(){attempts++;throw new Error("Offline probe");}
globalThis.fetch=Socket.prototype.connect=Datagram.prototype.send=dns.lookup=forbidden;
const adapter=await import(process.argv[1]);
const controls=await import(process.argv[2]);
const calls=[];
let seq=100,error=null;
function record(method,...args){
  calls.push([method,...args]);
  if(error)throw new Error("400: Bad Request: "+error);
  return true;
}
const api={
  async sendMessage(...args){
    record("send",...args);
    return {message_id:++seq,chat:{id:42}};
  },
  async editMessageText(...args){return record("edit",...args)},
  async editMessageReplyMarkup(...args){return record("buttons",...args)},
  async deleteMessage(...args){return record("delete",...args)},
};
const token="100:offline-only",chat="42";
const opt={api,token,cfg:{channels:{telegram:{botToken:token,richMessages:false}}},retry:{attempts:1}};
function buttons(entry){
  const buttons=[
    {label:"이번 할인 닫기",action:{type:"callback",value:"close:"+entry}},
    {label:"관심 철회",action:{type:"callback",value:"stop:1"}}
  ];
  const p=controls.stampAgentControls({presentation:{blocks:[{type:"buttons",buttons}]}});
  return [p.presentation.blocks[0].buttons.map(b=>({text:b.label,callback_data:b.action.value}))];
}
const first=buttons(17);
async function append(text){
  const result=await adapter.sendMessageTelegram(chat,text,{...opt,silent:true,buttons:first});
  return result.messageId;
}
const fresh=[];
for(const text of ["279400원","279400원","277480원"])fresh.push(await append(text));
const id=await append("279400원");
async function probe(fn,fault=null){
  error=fault;
  try{
    const r=await fn();
    return {ok:r.ok,id:r.messageId??null,warning:!!r.warning};
  }catch(e){
    if(!fault)throw e;
    return {rejected:true};
  }finally{error=null}
}
const edit=(text,buttons)=>adapter.editMessageTelegram(chat,id,text,{...opt,buttons});
const remove=()=>adapter.deleteMessageTelegram(chat,id,opt);
const audit={
  same:await probe(()=>edit("279400원",first),"message is not modified"),
  lower:await probe(()=>edit("277480원",first)),
  clear:await probe(()=>adapter.editMessageReplyMarkupTelegram(chat,id,[],opt)),
  closed:await probe(()=>edit("이번 할인 닫음",[[first[0][1]]])),
  next:await probe(()=>edit("279400원",buttons(25))),
  missing:await probe(()=>edit("279400원",buttons(25)),"message to edit not found"),
  denied:await probe(remove,"message can't be deleted"),
  erased:await probe(remove),
  absent:await probe(remove,"message to delete not found")
};
const payloads=[...first[0],...buttons(25)[0]].map(b=>b.callback_data);
const decoded=[...payloads,"close:17"].map(v=>controls.agentControlText(v)??null);
console.log(JSON.stringify({attempts,calls,fresh,id,audit,decoded}));
"""


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def need(condition):
    if not condition:
        raise ValueError("WatchTray adapter mismatch")


def encode(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def capture():
    node = shutil.which("node")
    cli = shutil.which("openclaw")
    need(node and cli)
    pkg = Path(cli).resolve().parent
    for key, digest in HASHES.items():
        path = pkg / key
        need(path.resolve() == path and sha(path.read_bytes()) == digest)
    with tempfile.TemporaryDirectory() as d:
        proc = subprocess.run(
            [
                node,
                "--permission",
                f"--allow-fs-read={pkg}",
                f"--allow-fs-read={d}",
                f"--allow-fs-write={d}",
                "--input-type=module",
                "-e",
                SCRIPT,
                str(pkg / ADAPTER),
                str(pkg / CONTROLS),
            ],
            env={"HOME": d, "TMPDIR": d, "OPENCLAW_HOME": d, "OPENCLAW_STATE_DIR": d},
            capture_output=True,
            cwd=d,
            timeout=30,
            check=True,
        )
        result = json.loads(proc.stdout)
    need(result["attempts"] == 0)
    return {
        "openclaw": json.loads((pkg / "package.json").read_bytes())["version"],
        "hashes": HASHES,
        "script": sha(SCRIPT.encode()),
        "probe": result,
    }


def expected():
    def markup(entry):
        buttons = [{"text": "관심 철회", "callback_data": "::stop:1"}]
        if entry:
            buttons.insert(
                0, {"text": "이번 할인 닫기", "callback_data": f"::close:{entry}"}
            )
        return {"parse_mode": "HTML", "reply_markup": {"inline_keyboard": [buttons]}}

    calls = [
        ["send", "42", amount, markup(17) | {"disable_notification": True}]
        for amount in ("279400원", "279400원", "277480원", "279400원")
    ]
    calls.extend(
        [
            ["edit", "42", 104, "279400원", markup(17)],
            ["edit", "42", 104, "277480원", markup(17)],
            ["buttons", "42", 104, {"reply_markup": {"inline_keyboard": []}}],
            ["edit", "42", 104, "이번 할인 닫음", markup(None)],
            ["edit", "42", 104, "279400원", markup(25)],
            ["edit", "42", 104, "279400원", markup(25)],
        ]
    )
    calls.extend([["delete", "42", 104] for _ in range(3)])
    results = {
        k: {"id": "104", "ok": True, "warning": False}
        for k in ("same", "lower", "clear", "closed", "next")
    }
    results.update(
        {
            "missing": {"rejected": True},
            "denied": {"id": None, "ok": False, "warning": True},
            "erased": {"id": None, "ok": True, "warning": False},
            "absent": {"id": None, "ok": True, "warning": False},
        }
    )
    return {
        "openclaw": "2026.12.12",
        "hashes": HASHES,
        "script": sha(SCRIPT.encode()),
        "probe": {
            "attempts": 0,
            "calls": calls,
            "fresh": ["101", "102", "103"],
            "id": "104",
            "audit": results,
            "decoded": [
                "callback_data: close:17",
                "callback_data: stop:1",
                "callback_data: close:25",
                "callback_data: stop:1",
                None,
            ],
        },
    }


def audit(data):
    need(encode(data) == encode(expected()))
    probe = data["probe"]
    commands = probe["calls"]
    return {
        "version": data["openclaw"],
        "append_ids": len(set(probe["fresh"])),
        "replace_ids": len({int(probe["id"]), *(row[2] for row in commands[4:6])}),
        "mock_calls": len(commands),
        "blocked_network_attempts": probe["attempts"],
        "missing_edit_rejected": probe["audit"]["missing"]["rejected"],
        "denied_delete_ok": probe["audit"]["denied"]["ok"],
    }


def frozen():
    raw = DATA.read_bytes()
    need(sha(raw) == PIN)
    return json.loads(raw)


def compute():
    return audit(frozen())


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--live"]))
    print(json.dumps(audit(capture()) if sys.argv[1:] else compute(), sort_keys=True))
