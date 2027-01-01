"use strict";
// Offline adapter. Input and output are bounded JSON. No network or state.
const A = require("./allowance.cjs");
const B = require("./bookmark.cjs");
function run(text, now = Math.floor(Date.now() / 1000)) {
  const obj = B.parse(text);
  if (
    !obj ||
    Object.keys(obj).some(
      (k) => !["items", "check", "rule", "reply", "receipt"].includes(k),
    )
  )
    throw Error();
  const url = A.plan(obj.items, obj.check);
  if (
    !url ||
    obj.rule?.authorized !== true ||
    !Number.isSafeInteger(obj.rule?.end) ||
    obj.rule.end <= now
  )
    throw Error();
  if (Object.hasOwn(obj, "receipt")) {
    const decision = A.confirm(obj, obj.receipt, now);
    return decision ? { state: "matched", ...decision } : { state: "hold" };
  }
  if (Object.hasOwn(obj, "reply")) return A.next(obj, now);
  return { method: "GET", url };
}
module.exports = { run };
if (require.main === module)
  (async () => {
    const chunks = [];
    let size = 0;
    for await (const chunk of process.stdin) {
      if ((size += chunk.length) > 2000000) throw Error();
      chunks.push(chunk);
    }
    console.log(
      JSON.stringify(
        run(
          new TextDecoder("utf-8", { fatal: true }).decode(
            Buffer.concat(chunks),
          ),
        ),
      ),
    );
  })().catch(() => {
    console.error(
      "입력 또는 권한을 확인하세요. 매장 조회는 실행하지 않았습니다.",
    );
    process.exitCode = 1;
  });
