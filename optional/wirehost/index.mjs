// Lab only. The Gateway sees opaque labels and deadlines, never a store URL or user grant.
import { definePluginEntry } from "openclaw/plugin-sdk/plugin-entry";
import { createConnection } from "node:net";

function callback(label, action) {
  return new Promise((resolve, reject) => {
    const socket = createConnection("/wire/out.sock");
    let body = "";
    socket.setTimeout(90000, () => socket.destroy(Error("callback timeout")));
    socket.once("connect", () =>
      socket.write(JSON.stringify([label, action]) + "\n"),
    );
    socket.on("data", (chunk) => {
      body += chunk.toString("utf8");
      if (body.length > 2048) socket.destroy(Error("oversize"));
    });
    socket.once("error", reject);
    socket.once("end", () => {
      try {
        const result = JSON.parse(body);
        if (
          !result ||
          (action !== "display" &&
            (!Number.isSafeInteger(result.alerts) ||
              (result.next !== null && !Number.isSafeInteger(result.next))))
        )
          throw Error();
        resolve(result);
      } catch {
        reject(Error("invalid response"));
      }
    });
  });
}

export default definePluginEntry({
  id: "offerwatch-wire",
  name: "OfferWatch wire",
  description: "Isolated scheduling via local callbacks",
  register(api) {
    if (api.registrationMode !== "full") return;
    let scheduler;
    const slots = new Map();

    function submit(label, action, expected) {
      if (!slots.has(label))
        slots.set(label, { queue: Promise.resolve(), job: null, version: 0 });
      const slot = slots.get(label);
      const request = slot.queue.then(async () => {
        if (!scheduler || scheduler.signal.aborted) throw Error("closed");
        if (expected !== undefined && expected !== slot.version) return;
        const version = ++slot.version;
        slot.job?.cancel();
        slot.job = null;
        const result = await callback(label, action);
        if (action === "tick" && result.alerts === 1)
          await callback(label, "display");
        if (
          action !== "stop" &&
          result.next !== null &&
          !scheduler.signal.aborted
        ) {
          slot.job = scheduler.schedule({
            id: "wire-" + label,
            atMs: result.next,
            run: () => submit(label, "tick", version),
          });
        }
        return result;
      });
      slot.queue = request.catch(() => {});
      return request;
    }

    api.registerService({
      id: "offerwatch-wire",
      apiVersion: 2,
      start(context) {
        if (
          process.env.HOME !== "/tmp/home" ||
          process.env.OPENCLAW_STATE_DIR !== "/tmp/state" ||
          context.scheduler.version !== 1
        )
          throw Error("lab only");
        scheduler = context.scheduler;
      },
      async stop() {
        await Promise.all([...slots.values()].map((slot) => slot.queue));
        slots.clear();
        scheduler = undefined;
      },
    });
    api.registerHttpRoute({
      path: "/plugins/offerwatch/wire",
      auth: "gateway",
      match: "exact",
      async handler(req, res) {
        function reply(code, result) {
          res.writeHead(code, {
            "content-type": "application/json",
            "cache-control": "no-store",
          });
          res.end(JSON.stringify(result));
          return true;
        }
        if (!scheduler || scheduler.signal.aborted) return reply(503, {});
        if (
          req.method !== "POST" ||
          !(Number(req.headers["content-length"]) <= 160)
        )
          return reply(400, {});
        let body = "";
        for await (const piece of req) body += piece.toString("utf8");
        if (body === "probe")
          return reply(200, { scheduler: scheduler.version });
        const match = /^([a-z0-9-]{1,128}):(begin|notice|stop)$/.exec(body);
        if (!match) return reply(400, {});
        try {
          return reply(200, await submit(match[1], match[2]));
        } catch {
          return reply(500, {});
        }
      },
    });
  },
});
