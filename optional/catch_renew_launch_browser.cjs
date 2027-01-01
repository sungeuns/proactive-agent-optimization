// Disposable admin and independently logged-out buyer. Never used with real credentials.
const { chromium } = require("/pw");
const assert = require("node:assert/strict");
const stdin = require("node:readline")
  .createInterface({ input: process.stdin })
  [Symbol.asyncIterator]();
const read = async () => JSON.parse((await stdin.next()).value);
const send = (x) => console.log(JSON.stringify(x));
const base = "https://shop.invalid";
async function main() {
  const { password, port, ids, zip, upgrade } = await read();
  const browser = await chromium.launch({
    executablePath: "/chrome/chrome-headless-shell",
    args: [
      "--disable-gpu",
      "--no-proxy-server",
      "--host-resolver-rules=MAP shop.invalid 127.0.0.1:" + port,
    ],
  });
  async function tab() {
    const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
    await ctx.route("**/*", (r) =>
      new URL(r.request().url()).origin === base &&
      !["image", "font", "media"].includes(r.request().resourceType())
        ? r.continue()
        : r.abort(),
    );
    const p = await ctx.newPage();
    p.setDefaultTimeout(9000);
    return p;
  }
  const admin = await tab();
  const buyer = await tab();
  const visit = async (p, path) => {
    let r = await p.goto(base + path, { waitUntil: "domcontentloaded" });
    assert.equal(r.status(), 200, path + " " + r.status());
  };
  const click = async (s) =>
    Promise.all([
      admin.waitForNavigation({ waitUntil: "domcontentloaded" }),
      admin.locator(s).first().click(),
    ]);
  const look = async (i) => {
    await visit(buyer, "/?post_type=product&p=" + ids[i]);
    const field = buyer.locator(".offerwatch-product .offerwatch-link");
    const n = await field.count();
    assert.ok(n <= 1);
    return n ? field.inputValue() : null;
  };
  async function upload(file, replace = false) {
    await visit(admin, "/wp-admin/plugin-install.php?tab=upload");
    await admin.locator("input[name=pluginzip]").setInputFiles("/tmp/" + file);
    await click("#install-plugin-submit");
    if (replace)
      await click(
        'a[href*="overwrite=update-plugin"],a[href*="overwrite=update"]',
      );
    else await click('a[href*="plugins.php?action=activate"]');
  }
  try {
    await visit(admin, "/wp-login.php");
    await admin.fill("#user_login", "local-operator");
    await admin.fill("#user_pass", password);
    await click("#wp-submit");
    if (upgrade) await upload("old.zip");
    await upload(zip, upgrade);
    await visit(admin, "/wp-admin/admin.php?page=offerwatch-launchpad");
    const field = admin.locator(".offerwatch-link");
    assert.equal(await field.count(), 0);
    send({ before: await look(0), upgrade });
    await read();
    await admin.fill("#offerwatch-ids", String(ids[0]));
    await admin.check("#offerwatch-consent");
    await click("#offerwatch-save");
    assert.match(
      await admin.locator("#offerwatch-notice").innerText(),
      /저장했습니다/,
    );
    const link = await field.inputValue();
    assert.equal(await look(0), link);
    send({ link, other: await look(1) });
    await read();
    await click("#offerwatch-clear");
    assert.match(
      await admin.locator("#offerwatch-notice").innerText(),
      /해제했습니다/,
    );
    assert.equal(await field.count(), 0);
    send({ after: await look(0) });
  } catch (e) {
    const content = await admin
      .locator("body")
      .innerText({ timeout: 2000 })
      .catch(() => "");
    console.error(
      new URL(admin.url()).pathname,
      content.replace(/\s+/g, " ").slice(-450),
    );
    throw e;
  } finally {
    await browser.close();
  }
}
main()
  .then(() => process.exit(0))
  .catch((e) => {
    console.error(e.message.split("\n")[0]);
    process.exit(1);
  });
