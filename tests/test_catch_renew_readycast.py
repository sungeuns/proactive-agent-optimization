import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_readycast_kit as kit
from tests import test_catch_renew_pricecast_host as before
from tools import offerwatch_renew_readycast_publish as pub


class Publisher(unittest.TestCase):
    def setUp(self):
        t = pub.fg.clock()
        self.req = {
            "shop": "shop",
            "zone": "Z",
            "block": "block",
            "codes": ["OW-A", "OW-B"],
            "until": t + 3000,
            "current": [1, t, [100001, None]],
            "previous": None,
        }
        self.market = pub.fg.Market("shop", "Z", "block", ("OW-A", "OW-B"), t + 3000)

    def line(self, **kwargs):
        return json.dumps(self.req | kwargs).encode() + b"\n"

    def test_stream(self):
        source = self.req["current"]
        t = source[1] + 100
        data = self.line() + self.line(current=[2, t, [100000, 5]], previous=source)
        out = io.BytesIO()
        with patch.object(pub.fg, "clock", return_value=t):
            pub.serve(io.BytesIO(data), out)
        a, b, _ = out.getvalue().split(b"\n\n")
        baseline = pub.cast.receive(self.market, a + b"\n\n", now=t)
        latest = pub.cast.receive(self.market, b + b"\n\n", baseline, now=t)
        self.assertEqual(latest.totals, (100000, 5))

    def test_unsafe_inputs(self):
        a = self.req["current"]
        for row in [
            self.line(email="no"),
            self.line(codes="AB"),
            self.line(current=[1, a[1] - 3000, a[2]]),
            self.line(previous=a),
            self.line(current=[1, a[1], [False, 1]]),
            self.line(current=[1, a[1], [1]]),
            self.line().replace(b'"shop":', b'"shop":"x","shop":'),
            self.line() + b" " * 32768,
        ]:
            with self.assertRaises(ValueError):
                pub.encode(row)

    def test_reject_future_expiry_and_gaps(self):
        a = self.req["current"]
        with patch.object(pub.fg, "clock", return_value=a[1] + 1):
            for delta, rev in [(0, 2), (1, 3), (2, 2), (3000, 2)]:
                with self.assertRaises(ValueError):
                    pub.encode(self.line(current=[rev, a[1] + delta, a[2]], previous=a))


class Channels(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for k, v in kit.engine().items():
            (self.root / k).write_bytes(v)

    def node(self, program):
        result = subprocess.run(
            ["node", "-e", program, sys.executable],
            cwd=self.root,
            timeout=20,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        return json.loads(result.stdout)

    def test_user_demo(self):
        result = self.node('require("./test.cjs")')
        self.assertEqual(
            result,
            {
                "states": ["baseline", "won", "quiet", "quiet", "won"],
                "shown": [[2, 100000], [5, 99000]],
                "reads": 6,
                "notifications": 0,
            },
        )

    def test_sequence_and_duplicate_key(self):
        for line in (b"999 {}\n", b"1 " + b" " * 4096 + b"\n"):
            c = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-S",
                    "ready.py",
                    "account",
                    str(self.root / "watch"),
                    str(self.root / "db"),
                ],
                input=line,
                cwd=self.root,
                capture_output=True,
                check=False,
            )
            self.assertEqual(c.returncode, 2)
            self.assertEqual(c.stdout, b'0 "ready"\n')
        c = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "ready.py", "reader"],
            input=b'1 {"a":1,"a":2}\n',
            cwd=self.root,
            capture_output=True,
            check=True,
        )
        self.assertEqual(c.stdout, b'0 "ready"\n1 null\n')

    def exercise(self, code):
        out = self.node(
            before.PREAMBLE
            + before.SETUP.replace("pricecast.cjs", "readycast.cjs").replace(
                "queueonce.cjs", "readyqueue.cjs"
            )
            + """
async function test(){
 const reader=await cast.openReader(opts);
 const acc=await cast.openAccount(file,db,opts);
 let more;
 try{
    const feed=cast.create(market,{...opts,reader});
    const [one,two,three,four,up,down,again,stale]=packet();
    const control={...opts,account:acc};
    const assertReady=async(p,i)=>assert.equal((await feed.push(p)).revision,i);
    const observer=cast.follow(feed,sku,"trial");
    const inspect=(before,options=control)=>{
      const receivedAt=Date.now();
      const row={sku,state:"active",receivedAt,until:market.until,cost:25,hint:{reviewAt:receivedAt}};
      fs.writeFileSync(file,JSON.stringify({format:"OfferWatch-Recheck-1",watches:[row]}));
      return observer.review(mock(before),file,db,{
       current:()=>({sku,active,cap,receivedAt,guard}),
       onDisplay:(req,value)=>shown.push(value.revision)
      },options);
    };
"""
            + code
            + """
 }finally{
   await Promise.all([reader.close(),acc.close(),more?.close()]);
 }
}
test().then(pass).catch(fail);
"""
        )
        self.assertEqual(out, {"passed": True})

    def test_gap_partial_and_reconnect(self):
        self.exercise("""
    assert.equal((await feed.push(one.subarray(0,3))).state,"waiting");
    await assertReady(one.subarray(3),1);
    assert.equal((await feed.push(down)).state,"hold");
    assert.equal((await feed.push(two)).state,"hold");
    feed.reconnect();
    await assertReady(two,2);
    await assertReady(down,3);
    feed.disconnect();feed.reconnect();
    assert.equal((await feed.push(one)).state,"hold");
    feed.reconnect();
    await assertReady(four,4);
    assert.equal((await feed.push(stale)).state,"hold");
    """)

    def test_revocation_and_latest_price(self):
        self.exercise("""
    await assertReady(one,1);await inspect();await assertReady(up,2);
    let n=0;
    const r=await inspect(()=>{if(++n===3)active=false;});
    assert.equal(r.display,"skipped");assert.deepEqual(shown,[]);
    active=true;guard="second";
    await assertReady(down,3);await inspect();await assertReady(again,4);
    const x=await inspect(()=>{feed.disconnect()});
    assert.notEqual(x.display,"returned");
    assert.deepEqual(shown,[]);
    """)

    def test_wrong_account(self):
        self.exercise("""
    await assertReady(one,1);await inspect();await assertReady(up,2);
    more=await cast.openAccount(file,db+".other",opts);
    const r=await inspect(null,{...opts,account:more});
    assert.equal(r.state,"hold");
    assert.deepEqual(shown,[]);
    assert.ok(!fs.existsSync(db)&&!fs.existsSync(db+".other"));
    """)

    def test_abort_and_close(self):
        self.exercise("""
    await assertReady(one,1);await inspect();await assertReady(up,2);
    const ctrl=new AbortController();
    const r=await inspect(()=>ctrl.abort(),{...control,signal:ctrl.signal});
    assert.notEqual(r.display,"returned");
    await acc.close();
    const p=await queue.pending(file,db,control);
    assert.deepEqual(p,{state:"hold",items:[]});
    await reader.close();
    assert.equal((await feed.push(down)).state,"hold");
    assert.deepEqual(shown,[]);
    """)

    def test_same_ledger_reopen_never_replays_grant(self):
        self.exercise("""
    await assertReady(one,1);await inspect();await assertReady(up,2);
    const r=await inspect();
    assert.equal(r.state,"won");assert.deepEqual(shown,[2]);
    await acc.close();
    more=await cast.openAccount(file,db,opts);
    const next={...opts,account:more};
    const result=await queue.present(mock(),file,db,{sku,event:"trial-2"},()=>"accept",()=>shown.push(2),next);
    assert.equal(result.state,"done");
    assert.deepEqual(shown,[2]);
    """)

    def test_simultaneous_claims_and_interruption(self):
        self.exercise("""
    const receivedAt=Date.now();
    fs.writeFileSync(file,JSON.stringify({format:"OfferWatch-Recheck-1",watches:[
      {sku,state:"active",receivedAt,until:market.until,cost:25,hint:{reviewAt:receivedAt}}]}));
    const key={sku,event:"trial-1"};
    const ok=()=>"accept";
    const attempts=await Promise.all([1,2].map(()=>queue.stage(mock(),file,db,{...key,receivedAt},ok,control)));
    assert.equal(attempts.filter(r=>r.state==="queued").length,1);
    await acc.close();
    more=await cast.openAccount(file,db,opts);
    const cfg={...opts,account:more};
    const list=await queue.pending(file,db,cfg);
    assert.deepEqual(list.items,[key]);
    await Promise.all([1,2].map(()=>queue.present(mock(),file,db,key,ok,()=>shown.push(1),cfg)));
    assert.deepEqual(shown,[1]);
    """)
