"use strict";
// This file runs in a private namespace with a tmpfs home, no outside network, no real gateway.
const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const { setTimeout: sleep } = require("node:timers/promises");
const send = value => process.stdout.write(JSON.stringify(value) + "\n");
async function main() {
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/wake-lab");
  const {t: CronService} = await import("/lab/openclaw/dist/service-BOs9W1Lz.mjs");
  const {t: Scheduler} = await import("/lab/openclaw/dist/gateway-scheduler-BlHe-vxP.mjs");
  const scheduler = new Scheduler();
  const log = Object.fromEntries(["trace","debug","info","warn","error"].map(k=>[k,
    (...args)=>{if (["warn","error"].includes(k)) console.error(k,...args);}
  ]));
  const completed=new Set();
  const service = new CronService({
    scheduler,log,storePath:"/tmp/wake-lab/cron/jobs.json",cronEnabled:true,
    defaultAgentId:"main",isAgentAvailable:()=>true,enqueueSystemEvent:()=>false,
    runIsolatedAgentJob:async({job,message})=>{
      assert.equal(message,"local-quote");
      const at=Date.parse(job.schedule.at);
      assert.equal(job.id,"lab-"+at);
      assert(!completed.has(job.id));
      completed.add(job.id);
      send({due:at,called:Date.now(),id:job.id});
      return {status:"ok",executionStarted:true};
    },
  });
  await service.start();
  send({ready:true,node:process.version});
  for await(const line of createInterface({input:process.stdin})) {
    const at=JSON.parse(line);
    assert(Number.isSafeInteger(at) && Math.abs(at-Date.now())<30000);
    const id="lab-"+at;
    const r=await service.add({
      id,name:id,sessionTarget:"isolated",schedule:{kind:"at",at:new Date(at).toISOString()},
      payload:{kind:"agentTurn",message:"local-quote"},delivery:{mode:"none"},
      enabled:true,wakeMode:"now",deleteAfterRun:true,
    });
    assert.equal(r.id,id);
  }
  await sleep(100);
  service.stop();
  await service.waitForIdle();
  await scheduler.stop();
}
main().catch(err=>{console.error(err);process.exit(1)});
