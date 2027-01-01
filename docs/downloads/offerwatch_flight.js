// OfferWatch • Estimate reads from anonymous arrival offsets for ONE public price.
// node offerwatch_flight.js WAIT_MS CART_COUNT < offsets-ms.txt
// One older read is already in flight. It never supplies a later group.
// This offline calculation has no clock, storage, network or notification API.
"use strict";
(function () {
  const maxLength = 24000;
  function natural(s, upper) {
    if (
      typeof s !== "string" ||
      !/^(0|[1-9][0-9]{0,5})$/.test(s) ||
      Number(s) > upper
    )
      throw Error("invalid number");
    return Number(s);
  }
  function offsets(text) {
    if (
      typeof text !== "string" ||
      text.length > maxLength ||
      /[^0-9. \n\r\t]/.test(text)
    )
      throw Error("invalid input");
    const words = text.trim().split(/\s+/);
    if (words.length > 1000) throw Error("too many arrivals");
    return words
      .map((word) => {
        if (!/^(0|[1-9][0-9]{0,5})(?:\.\d{1,3})?$/.test(word))
          throw Error("invalid offset");
        const [ms, fraction = ""] = word.split(".");
        return Number(ms) * 1000 + Number(fraction.padEnd(3, "0"));
      })
      .sort((a, b) => a - b);
  }
  function evaluate(text, wait, carts) {
    const times = offsets(text);
    const width = natural(wait, 1000) * 1000,
      checks = natural(carts, times.length);
    let next = -1,
      groups = 0,
      queued = 0;
    for (const t of times) {
      if (t >= next) {
        groups++;
        next = t + width;
      }
      queued += next - t;
    }
    return {
      arrivals: times.length,
      wait_ms: width / 1000,
      cart_checks: checks,
      reads_before: times.length + 1,
      reads_after: groups + 1,
      total_before: times.length + 1 + checks,
      total_after: groups + 1 + checks,
      queued_us: queued,
    };
  }
  if (typeof module === "object" && module.exports) {
    module.exports = { evaluate };
    if (require.main === module) {
      const args = process.argv.slice(2);
      const fail = () => {
        console.error(
          "Use WAIT_MS (0–1000), CART_COUNT and 1–1000 whitespace-separated nonnegative offsets in ms (up to 3 decimals) on stdin.",
        );
        process.exitCode = 1;
      };
      if (args.length !== 2) return fail();
      let text = "";
      process.stdin.setEncoding("utf8");
      process.stdin.on("data", (chunk) => {
        text += chunk;
        if (text.length > maxLength) {
          process.stdin.destroy();
          fail();
        }
      });
      process.stdin.on("end", () => {
        if (process.exitCode) return;
        try {
          console.log(JSON.stringify(evaluate(text, ...args)));
        } catch {
          fail();
        }
      });
    }
  } else window.OfferFlightWindow = { evaluate };
})();
