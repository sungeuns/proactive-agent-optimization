"use strict";
// Local transport only. A trusted host owns the approved enrollment,
// cancellation signal and durable checkpoint, and supplies the live cart.
const { agent } = require("./switch_agent.cjs");
const { read } = require("./switch_watch.cjs");
async function listen({ config, saved, port, save, quote, report, signal }) {
  const enrollment = structuredClone(config);
  const device = agent(enrollment, saved);
  signal.throwIfAborted();
  if (device.done() || Date.now() >= enrollment.until) return;
  const remaining = enrollment.until - Date.now();
  if (remaining <= 0) return;
  const timeout = AbortSignal.timeout(Math.min(86400000, remaining));
  const bound = AbortSignal.any([signal, timeout]);
  try {
    for await (const text of read(port, enrollment.format, bound)) {
      await device.handle({ text, save, quote, report, signal: bound });
      if (device.done()) return;
    }
  } catch (error) {
    if (signal.aborted || !timeout.aborted || error !== timeout.reason) throw error;
  }
}
module.exports = { listen };
