"use strict";
// Real Chrome action, fresh disposable profile, local script and intercepted fixture only.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { setTimeout: wait } = require("node:timers/promises");
const root = path.resolve(__dirname, "..");
const report = path.join(root, "results/measured/bookmark-popup.json");
const files = [
  "tools/bookmark.cjs",
  ...["manifest.json", "popup.html", "popup.js", "popup.css"].map(
    (f) => "tools/bookmark_extension/" + f,
  ),
];
const origin = "https://offerwatch.invalid";
const url = origin + "/product/lamp-42/";
const expected = { origin, root: origin + "/wp-json/", url, id: 10, sku: "L-ASCII" };
const labStore = { theme: "ipsum", wordpress: "7.2", woocommerce: "11.4.1" };
async function readLab() {
  const chunks = [];
  let size = 0;
  for await (const chunk of process.stdin) {
    size += chunk.length;
    assert.ok(size <= 4194304, "oversized lab input");
    chunks.push(chunk);
  }
  let fixture;
  try {
    fixture = JSON.parse(Buffer.concat(chunks).toString("utf8"));
  } catch {
    throw Error("invalid lab input");
  }
  assert.deepEqual(Object.keys(fixture).sort(), ["html", "store"]);
  assert.deepEqual(fixture.store, labStore);
  assert.ok(typeof fixture.html === "string" && fixture.html.length > 0);
  return fixture;
}
function render() {
  // Render in an ephemeral local store. Only the tested identity and version metadata survive.
  const { execFileSync } = require("node:child_process");
  const fixture = JSON.parse(
    execFileSync(
      "python3",
      [
        "-B",
        "-c",
        `from optional.bookmark import shop,uri,u
import json
with shop() as (ask,req):
    ids=req('seed',seeds=u.seeds(0))
    req('style',style='normal')
    idx=req('index',ids=ids)
    row=idx['rows']['ascii']
    page=req('page',uri=uri(row['url']))['html']
    print(json.dumps(dict(versions=ask("versions"),theme=idx['theme'],root=idx['root'],row=row,html=page)))`,
      ],
      { cwd: root, encoding: "utf8", maxBuffer: 4194304 },
    ),
  );
  const {
    theme,
    root: rest,
    row: { url, id, sku },
    versions: { wordpress, woocommerce },
    html,
  } = fixture;
  assert.deepEqual({ origin, root: rest, url, id, sku }, expected);
  return { html, store: { theme, wordpress, woocommerce } };
}
function sources() {
  return Object.fromEntries(
    [...files, "optional/bookmark_popup.cjs"].map((f) => [
      f,
      createHash("sha256")
        .update(fs.readFileSync(path.join(root, f)))
        .digest("hex"),
    ]),
  );
}
async function until(fn) {
  for (let i = 0; i < 100; i++) {
    const value = await fn();
    if (value) return value;
    await wait(40);
  }
  throw Error("Chromium action did not complete.");
}
async function measure(fixture) {
  const { chromium } = require("playwright");
  const hashes = sources();
  const { html, store } = fixture;
  const tmp = fs.mkdtempSync(path.join(require("node:os").tmpdir(), "ow-bookmark-"));
  const extension = path.join(tmp, "extension"),
    downloads = path.join(tmp, "downloads");
  let ctx;
  try {
    fs.mkdirSync(extension);
    fs.mkdirSync(downloads);
    for (const file of files)
      fs.copyFileSync(
        path.join(root, file),
        path.join(extension, path.basename(file).replace(".cjs", ".js")),
      );
    const exe = path.join(
      require("node:os").homedir(),
      ".cache/ms-playwright/chromium-1243/chrome-linux64/chrome",
    );
    ctx = await chromium.launchPersistentContext(path.join(tmp, "profile"), {
      executablePath: fs.existsSync(exe) ? exe : chromium.executablePath(),
      headless: true,
      timeout: 15000,
      env: {
        HOME: tmp,
        TMPDIR: tmp,
        LANG: "C.UTF-8",
        XDG_CONFIG_HOME: tmp,
        XDG_CACHE_HOME: tmp,
        PATH: "/usr/bin:/bin",
      },
      args: [
        "--enable-unsafe-extension-debugging",
        "--host-resolver-rules=MAP * ~NOTFOUND",
        "--disable-background-networking",
        "--no-proxy-server",
      ],
      ignoreDefaultArgs: ["--disable-extensions"],
      offline: true,
      serviceWorkers: "block",
    });
    const browser = ctx.browser(),
      cdp = await browser.newBrowserCDPSession();
    const { id } = await cdp.send("Extensions.loadUnpacked", { path: extension });
    const popupURL = "chrome-extension://" + id + "/popup.html";
    const page = ctx.pages()[0];

    const requests = [];
    await ctx.route("**/*", (r) => {
      const target = r.request().url();
      requests.push(target);
      return target === url
        ? r.fulfill({
            status: 200,
            headers: { "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'" },
            contentType: "text/html; charset=utf-8",
            body: html,
          })
        : r.abort();
    });
    await page.goto(url);
    await page.bringToFront();
    const tabs = (await cdp.send("Target.getTargets", { filter: [{ type: "tab" }] })).targetInfos;
    assert.equal(tabs[0].url, url);
    assert.equal(tabs.length, 1);
    const { targetId } = tabs[0];
    await cdp.send("Browser.setDownloadBehavior", {
      behavior: "allow",
      downloadPath: downloads,
      eventsEnabled: true,
    });
    const started = [];
    cdp.on("Browser.downloadWillBegin", (e) =>
      started.push({ name: e.suggestedFilename, source: new URL(e.url).protocol }),
    );
    let actions = 0;
    const popup = async () =>
      (await cdp.send("Target.getTargets")).targetInfos.find((t) => t.url === popupURL);
    async function action() {
      await cdp.send("Extensions.triggerAction", { id, targetId });
      actions++;
      const panel = await until(popup);
      const { sessionId } = await cdp.send("Target.attachToTarget", {
        targetId: panel.targetId,
        flatten: false,
      });
      let sequence = 0;
      async function send(method, params = {}) {
        const num = ++sequence;
        const response = Promise.withResolvers();
        const listen = (event) => {
          if (event.sessionId !== sessionId) return;
          const msg = JSON.parse(event.message);
          if (msg.id !== num) return;
          if (msg.error) response.reject(Error(msg.error.message));
          else response.resolve(msg.result);
        };
        cdp.on("Target.receivedMessageFromTarget", listen);
        const timer = setTimeout(() => response.reject(Error("CDP timeout " + method)), 2500);
        try {
          await cdp.send("Target.sendMessageToTarget", {
            sessionId,
            message: JSON.stringify({ id: num, method, params }),
          });
          return await response.promise;
        } finally {
          clearTimeout(timer);
          cdp.off("Target.receivedMessageFromTarget", listen);
        }
      }
      async function read(expression) {
        const response = await send("Runtime.evaluate", {
          expression,
          returnByValue: true,
          awaitPromise: true,
        });
        if (response.exceptionDetails) throw Error(response.exceptionDetails.text);
        return response.result.value;
      }
      async function click(selector) {
        const [x, y] = await read(
          `(()=>{const b=document.querySelector("${selector}").getBoundingClientRect();return [b.x+b.width/2,b.y+b.height/2]})()`,
        );
        for (const type of ["mousePressed", "mouseReleased"])
          await send("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 });
      }
      async function close() {
        await cdp.send("Target.closeTarget", { targetId: panel.targetId });
        await until(async () => !(await popup()));
      }
      await until(() => read('document.readyState==="complete"'));
      await until(() => read('!document.querySelector("#review").hidden'));
      for (const [name, value] of Object.entries(expected))
        assert.equal(await read(`document.getElementById("${name}").textContent`), String(value));
      assert.equal(await read('document.querySelector("#consent").checked'), false);
      assert.equal(await read('document.querySelector("#save").disabled'), true);
      return { read, close, click };
    }
    async function closeWithoutSaving(panel) {
      await panel.close();
      await wait(120);
      assert.deepEqual(fs.readdirSync(downloads), []);
      assert.deepEqual(started, []);
      return started.length;
    }
    async function approve(panel) {
      await panel.click("#consent");
      assert.equal(await panel.read('document.querySelector("#save").disabled'), false);
    }
    async function replaceSku(previous, value) {
      await page.evaluate(
        ({ previous, value: sku }) => {
          document.querySelector(".sku").textContent = sku;
          for (const node of document.querySelectorAll('script[type="application/ld+json"]')) {
            node.textContent = node.textContent.replaceAll(previous, sku);
          }
        },
        { previous, value },
      );
    }
    const first = await action();
    await first.click("#save");
    const unapproved = await closeWithoutSaving(first);
    const second = await action();
    await approve(second);
    await replaceSku(expected.sku, "L-CHANGED");
    await second.click("#save");
    await until(() =>
      second.read('document.querySelector("#status").textContent.includes("달라졌")'),
    );
    assert.equal(await second.read('document.querySelector("#review").hidden'), true);
    const changed = await closeWithoutSaving(second);
    await replaceSku("L-CHANGED", expected.sku);
    const panel = await action();
    await approve(panel);
    await panel.click("#save");
    const artifact = path.join(downloads, "offerwatch-item.json");
    await until(() => fs.existsSync(artifact) && started.length);
    await panel.close();
    assert.deepEqual(fs.readdirSync(downloads), ["offerwatch-item.json"]);
    const saved = JSON.parse(fs.readFileSync(artifact, "utf8"));
    assert.deepEqual(saved, expected);
    assert.deepEqual(requests, [url]);
    assert.deepEqual(hashes, sources());
    return {
      sources: hashes,
      store,
      chromium: browser.version(),
      actions,
      requests,
      unapproved,
      changed,
      started,
      saved,
    };
  } finally {
    await ctx?.close();
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}
async function main() {
  const run = process.argv[2] === "--measure";
  const capture = process.argv[2] === "--capture-lab";
  const row =
    run || capture
      ? await measure(capture ? await readLab() : render())
      : JSON.parse(fs.readFileSync(report, "utf8"));
  assert.match(row.chromium, /^\d+\.\d+\.\d+\.\d+$/);
  assert.deepEqual(row, {
    sources: sources(),
    store: labStore,
    chromium: row.chromium,
    actions: 3,
    requests: [url],
    unapproved: 0,
    changed: 0,
    started: [{ name: "offerwatch-item.json", source: "blob:" }],
    saved: expected,
  });
  // The caller can resume its store only after measure's browser and profile cleanup.
  if (capture) {
    process.stdout.write(JSON.stringify(row) + "\n");
    return;
  }
  if (run) fs.writeFileSync(report, JSON.stringify(row, null, 2) + "\n");
  console.log(
    `Bookmark Chromium ${row.chromium} ${run ? "measured" : "record checked"}: ${row.actions} actions, ${row.started.length} JSON file.`,
  );
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
