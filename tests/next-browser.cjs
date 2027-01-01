"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const path = require("node:path");
const fs = require("node:fs");
(async () => {
  const browser = await chromium.launch({
    headless: true,
    args: ["--no-sandbox"],
  });
  try {
    const p = await browser.newPage({
      offline: true,
      acceptDownloads: true,
      locale: "ko-KR",
    });
    const noise = [];
    p.on("pageerror", (e) => noise.push(e.message));
    p.on("request", (r) => {
      if (!r.url().startsWith("file:")) noise.push(r.url());
    });
    const page = path.resolve(process.argv[2] || "docs/next.ko.html");
    await p.goto(pathToFileURL(page).href);
    assert.match(await p.innerText("#stats"), /3\.06배/);
    assert.match(await p.textContent("#mexico"), /3,931/);
    assert.match(await p.innerText("#times"), /473ms/);
    const scores = await p.evaluate(() => {
      const at = (id) => document.getElementById(id),
        pick = (k, v) => {
          at(k).value = v;
          at(k).dispatchEvent(new Event("change"));
        },
        all = (k) => Array.from(at(k).options, (o) => o.value),
        check = (ok, key) => {
          if (!ok) throw Error(key);
        },
        fmt = (v) => v.toLocaleString("ko-KR");
      let trials = 0,
        costs = 0;
      for (const c of all("case")) {
        pick("case", c);
        for (const b of all("budget")) {
          pick("budget", b);
          const lines = at("table").children;
          check(lines.length === (b === "1" ? 2 : 7), "arms");
          for (const line of lines) {
            const k = line.dataset.key,
              r = evidence.cases[c][k];
            const msg = r.wrong
              ? "기존 행사 오인"
              : r.valid
                ? (r.visible_ms / 1000).toFixed(2) + "초"
                : c === "steady"
                  ? "정상 무알림"
                  : "새 행사 놓침";
            check(
              line.textContent.includes(msg) &&
                line.textContent.includes("개인 요청 " + r.requests + "건"),
              k,
            );
            if (r.tail)
              check(line.textContent.includes(fmt(r.tail) + "ms"), "tail");
            trials++;
          }
        }
      }
      for (const k of all("panel")) {
        pick("panel", k);
        const names =
          k === "all"
            ? Object.keys(evidence.prices)
            : k === "winter"
              ? ["dec", "jan", "feb"]
              : [k];
        for (const d of all("drop")) {
          pick("drop", d);
          const r = names.map((n) => evidence.prices[n][parseInt(d, 10)]);
          for (const route of all("route")) {
            pick("route", route);
            const count = (key) =>
              r.reduce((sum, o) => sum + o.cost[route][key], 0);
            for (const line of at("costs").children) {
              check(
                line.lastElementChild.firstChild.textContent ===
                  fmt(count(line.dataset.key)) + "단위",
                k + d + route,
              );
            }
            check(
              at("stats").textContent.includes(
                count("defer")
                  ? (count("enroll") / count("defer")).toFixed(2) + "배"
                  : "비교 불가",
              ),
              "ratio",
            );
            check(
              !/NaN|Infinity|undefined/.test(at("cost").textContent),
              "display",
            );
            costs++;
          }
        }
      }
      for (const [route, x] of [
        ["direct", "42.62배"],
        ["relay_join", "5.49배"],
      ]) {
        pick("panel", "winter");
        pick("drop", "5%");
        pick("route", route);
        check(at("stats").textContent.includes(x), "winter");
      }
      pick("case", "retro");
      pick("budget", "4");
      pick("route", "hosted_join");
      let resumed = 0,
        history = 0;
      for (const c of all("offline")) {
        pick("offline", c);
        for (const mode of all("intent")) {
          pick("intent", mode);
          const allow =
            mode === "latest" ||
            c === "first" ||
            (mode === "price" && c === "above");
          check(
            at("verdict").textContent ===
              (allow ? "지금 한 번 알립니다." : "이번에는 알리지 않습니다."),
            c + mode,
          );
          const rows = at("ledger-table").children;
          check(
            rows.length ===
              (mode === "latest" ? 2 : mode === "episode" ? 3 : 4),
            "paths",
          );
          for (const cell of rows) {
            const lane = cell.dataset.key,
              result = evidence.ledger.cases[c].lanes[lane];
            check(
              Boolean(cell.querySelector(".ok")) ===
                (allow === result.visible > 0),
              c + lane,
            );
            check(
              cell.textContent.includes("개인 요청 " + result.requests + "건"),
              "cart",
            );
          }
          resumed++;
        }
      }
      for (const d of all("silence")) {
        pick("silence", d);
        for (const k of all("ledger-drop")) {
          pick("ledger-drop", k);
          const a = evidence.ledger.history[parseInt(d, 10)][parseInt(k, 10)];
          check(
            a.proof_first_in_cap + a.proof_prior_under === a.proof_live &&
              a.proof_two_wrong === 0 &&
              a.suffix_wrong === 0,
            "history",
          );
          check(
            at("ledger-stats").textContent.includes(
              fmt(a.proof_prior_under) + "건",
            ) &&
              at("history-note").textContent.includes(
                fmt(a.proof_overblocked) + "건",
              ),
            d + k,
          );
          history++;
        }
      }
      let scheduled = 0,
        phase = 0;
      for (const c of all("appointment")) {
        pick("appointment", c);
        for (const option of all("compare-when")) {
          pick("compare-when", option);
          const container = at("agenda-rows"),
            sale = evidence.agenda.cases[c];
          check(
            container.children.length === (option === "all" ? 7 : 4),
            c + option,
          );
          for (const cell of container.children) {
            const from = sale.methods[cell.dataset.key];
            check(
              cell.textContent.includes(
                "공개 " + from.public + " · 개인 " + from.private + "건",
              ),
              "traffic",
            );
            check(
              Boolean(cell.querySelector(".ok")) ===
                (from.visible > 0 === sale.eligible),
              "decision",
            );
          }
          scheduled++;
        }
      }
      for (const goal of all("agenda-goal")) {
        pick("agenda-goal", goal);
        const top = at("agenda-history").firstElementChild;
        check(
          top.dataset.key === (goal === "right" ? "hybrid" : "next_only"),
          "objective",
        );
        check(
          top.textContent.includes(goal === "right" ? "18,615" : "15,480"),
          "replay",
        );
      }
      for (const row of evidence.agenda.phase) {
        for (const [id, n] of [
          ["length-sale", row.duration],
          ["shift-sale", row.shift],
          ["reads-sale", row.budget],
          ["signal-sale", Number(row.delay > 0)],
        ])
          pick(id, n);
        const cells = at("phase-stats").children;
        for (const [i, field] of ["fixed", "hint", "job", "both"].entries())
          check(
            cells[i].textContent.includes(fmt(row[field][0]) + "건"),
            field,
          );
        check(
          at("phase-note").textContent.includes(fmt(row.bound) + "건"),
          "bound",
        );
        phase++;
      }
      let evening = 0,
        policies = 0;
      for (const sale of all("evening-case")) {
        pick("evening-case", sale);
        for (const goal of all("evening-criterion")) {
          pick("evening-criterion", goal);
          const base = evidence.evening.base[sale],
            more = evidence.evening.extra[sale];
          const methods = { ...base?.methods, ...more?.methods };
          const lines = at("evening-rows").querySelectorAll("[data-key]");
          check(
            lines.length === Object.keys(methods).length,
            "evening arm count",
          );
          for (const row of lines) {
            const key = row.dataset.key,
              proof = methods[key];
            const correct = (base || more).eligible
              ? !!proof[goal]
              : !proof.visible;
            check(
              row.querySelector(".state").classList.contains("ok") === correct,
              "evening goal " + key,
            );
            check(
              row.textContent.includes(
                "상품 " + proof.public + " · 카트 요청 " + proof.private + "건",
              ),
              "read cost",
            );
            for (const t of proof.times)
              check(
                row.textContent.includes((t / 1000).toFixed(1) + "초"),
                "cart time",
              );
            evening++;
          }
        }
      }
      for (const pref of all("evening-prefer")) {
        pick("evening-prefer", pref);
        for (const early of all("evening-early")) {
          pick("evening-early", early);
          for (let end = 990; end <= 1350; end += 15) {
            at("evening-minute").value = String(end);
            at("evening-minute").dispatchEvent(new Event("input"));
            const due =
              early === "yes" && end - 30 < +pref
                ? Math.max(1020, end - 30)
                : +pref;
            const items = Array.from(
              at("evening-summary").querySelectorAll("strong"),
              (t) => t.textContent,
            );
            check(
              items[1] === +pref - due + "분" &&
                items[2] === (end <= due ? "이미 마감" : end - due + "분"),
              "chosen time",
            );
            policies++;
          }
        }
      }
      pick("evening-prefer", "1140");
      pick("evening-early", "yes");
      const result = () => at("evening-audit").textContent,
        enter = (text) => {
          at("evening-input").value = text;
          at("evening-input").dispatchEvent(new Event("input"));
        };
      check(
        result().includes("새로 맞춘 일정 2건, 새로 놓친 일정 1건") &&
          result().includes("공개 조회 5건"),
        "audit example",
      );
      enter("17:20,18:00,17:20\n19:00,-,19:00");
      check(
        result().includes("어려운 1건") &&
          result().includes("공개 조회 1건") &&
          result().includes("안 보인 조회 1건"),
        "audit absent",
      );
      enter(Array(1000).fill("21:00,18:00,18:00").join("\n"));
      check(result().includes("새로 맞춘 일정 1,000건"), "audit boundary");
      enter(Array(1001).fill("21:00,18:00,18:00").join("\n"));
      check(result().includes("1,000줄"), "audit limit");
      for (const bad of [
        "17:00,18:00,18:00",
        "21:00,24:00,21:00",
        "21:00,18:59,19:60",
        "21:00,<em>,22:00",
        "21:00,17:02",
        "21:00,18:00,20:00,x",
      ]) {
        enter("18:00,-,19:00\n" + bad);
        check(
          result().includes("2번째 줄") &&
            at("evening-audit").children.length === 0,
          "audit rejects",
        );
      }
      at("evening-clear").click();
      check(!at("evening-input").value, "private reset");
      at("evening-example").click();
      pick("evening-early", "no");
      check(
        result().includes("공개 조회 0건") && result().includes("어려운 2건"),
        "no early",
      );
      pick("evening-early", "yes");
      pick("evening-case", "lost_cut");
      pick("evening-criterion", "timely");
      let retimed = 0,
        mixes = 0;
      for (const c of all("retime-case")) {
        pick("retime-case", c);
        const row = evidence.retime.cases[c];
        for (const k of all("retime-count")) {
          pick("retime-count", k);
          check(
            at("retime-rows").children.length === { one: 2, two: 5, all: 7 }[k],
            "methods " + k,
          );
          check(
            at("retime-road").textContent.includes(
              (row.webhook / 1000).toFixed(2) + "초",
            ),
            c,
          );
          for (const cell of at("retime-rows").children) {
            const v = row.methods[cell.dataset.key];
            check(
              cell.textContent.includes(
                "상품 " + v.public + " · 카트 요청 " + v.private + "건",
              ),
              "corrected requests",
            );
            check(
              !!cell.querySelector(".ok") === (!!v.visible === row.eligible),
              "retime result",
            );
            if (v.visible)
              check(
                cell.textContent.includes(
                  (v.visible / 1000).toFixed(2) + "초 표시",
                ),
                "visible time",
              );
          }
          retimed++;
        }
      }
      for (const k of all("retime-period")) {
        pick("retime-period", k);
        for (const f of all("retime-flow")) {
          pick("retime-flow", f);
          const threshold = {
            slow: { mixed: 43 / 88, clean: 26 / 41 },
            retime: { mixed: 14 / 19, clean: 41 / 49 },
          }[k][f];
          for (let p = 0; p <= 100; p++) {
            at("retime-share").value = p;
            at("retime-share").dispatchEvent(new Event("input"));
            check(
              at("retime-stats").textContent.includes(
                (100 * threshold).toFixed(2) + "%",
              ),
              "threshold",
            );
            check(
              at("retime-advice").textContent.includes(
                p / 100 < threshold ? "늘어납니다" : "줄어듭니다",
              ),
              "change sign",
            );
            check(at("retime-portion").textContent === p + "%", "percentage");
            check(
              at("retime-advice").textContent.includes("416건"),
              "notice costs",
            );
            mixes++;
          }
        }
      }
      for (const [unit, fullOld, fullNew, selectOld, selectNew] of [
        ["fixture", 37323, 40060, 30030, 35935],
        ["body", 37601, 40348, 30308, 36223],
        ["http_bytes", 57933, 61994, 50640, 58925],
      ]) {
        pick("packing-unit", unit);
        check(at("packing-method").textContent.length > 10, "source note");
        for (let n = 0; n <= 100; n++) {
          at("packing-use").value = String(n);
          at("packing-use").dispatchEvent(new Event("input"));
          const full = (100 - n) * fullOld + n * fullNew,
            part = (100 - n) * selectOld + n * selectNew;
          const values = Array.from(
            at("packing-transfer").querySelectorAll("strong"),
            (x) => x.textContent,
          );
          check(
            values.join() ===
              [full, part, full - part].map((v) => fmt(v) + " B").join(),
            "transfer " + n,
          );
          check(
            at("packing-savings").textContent.includes(fmt(100 + 2 * n) + "건"),
            "choices unchanged",
          );
        }
      }
      for (const name of ["packing", "select"]) {
        pick("packing-plugin", name);
        check(
          at("packing-command").textContent.includes("--select") === (name === "select"),
          "opt-in command",
        );
      }
      at("packing-use").value = "10";
      at("packing-use").dispatchEvent(new Event("input"));
      let packing = 0;
      for (const name of all("packing-case")) {
        pick("packing-case", name);
        const d = evidence.packing.cases[name];
        const sku = (i) => "ABC"[i - 10];
        check(
          at("packing-items").querySelector(".chosen b")?.textContent[0] ===
            sku(d.goal),
          "packing goal " + name,
        );
        for (const view of all("packing-scope")) {
          pick("packing-scope", view);
          for (const metric of all("packing-metric")) {
            pick("packing-metric", metric);
            const lines = at("packing-list").children;
            check(
              lines.length === (view === "main" ? 4 : 9),
              "packing row count",
            );
            for (const line of lines) {
              const key = line.dataset.key,
                r = d.methods[key],
                s = evidence.packing.summary[key],
                msg = line.innerText;
              const outcome = r.unknown
                ? "판정 보류"
                : r.best
                  ? sku(r.selected) + " 표시"
                  : r.lower
                    ? sku(r.selected) + " · 차순위"
                    : !d.goal
                      ? "정상 무알림"
                      : r.state === "reranked"
                        ? "순위 변경 · 보류"
                        : r.state === "above"
                          ? "한도 초과"
                          : "기회 놓침";
              const total = {
                best: "최우선 " + s.best + "/10",
                lower: "차순위 " + s.lower + "건",
                http: "HTTP " + (s.public + s.private) + "회",
              }[metric];
              check(
                msg.includes(outcome) &&
                  msg.includes(total) &&
                  msg.includes("요청 " + (r.public + r.private) + "회"),
                "packing " + key + " " + msg,
              );
              packing++;
            }
          }
        }
      }
      pick("packing-case", "late");
      pick("packing-scope", "all");
      pick("packing-metric", "best");
      let bouquet = 0;
      for (const name of all("bouquet-case")) {
        pick("bouquet-case", name);
        for (const scope of all("bouquet-scope")) {
          pick("bouquet-scope", scope);
          const rows = at("bouquet-rows").children,
            data = evidence.bouquet.cases[name];
          const letters = (i) => "ABC"[i - 10],
            target = at("bouquet-road").querySelector(".turned b");
          check(
            target?.textContent === letters(data.goal),
            "bouquet expected SKU",
          );
          check(
            rows.length === { main: 4, one: 7, all: 9 }[scope],
            "bouquet count",
          );
          for (const row of rows) {
            const key = row.dataset.key,
              r = data.methods[key],
              text = row.innerText;
            const status = r.best
              ? letters(r.selected) + " 표시"
              : r.confirmed
                ? letters(r.selected) + " · 차순위"
                : data.goal
                  ? "기회 놓침"
                  : "정상 무알림";
            check(
              text.includes(status) &&
                text.includes("카트 요청 " + r.private) &&
                text.includes(
                  "최우선 성공 " + evidence.bouquet.summary[key].best + "/8",
                ),
              "bouquet " + key + " " + text,
            );
            bouquet++;
          }
        }
      }
      const setField = (key, s, valid) => {
        const f = at("bouquet-" + key);
        f.value = s;
        f.dispatchEvent(new Event("input"));
        check(at("bouquet-save").disabled !== valid, "config " + key + " " + s);
      };
      const sample = at("bouquet-watch").value;
      for (const invalid of [
        "",
        "-1,S,100",
        "2,a.b,1",
        "1,_a,1",
        "10,0,1",
        "1,Q,100\n1,R,100",
        "1,A,1\n2,a,1",
        "2,X,1.1",
        "2,X,1e3",
        "2,X,0",
        "2,X,1000000000000",
        "2,X,2,3",
        "2,<script>,5",
      ]) {
        setField("watch", invalid, false);
      }
      const hundred = Array.from({ length: 100 }, (_, i) =>
        [i + 1, "S-" + i, 999999999999].join(","),
      ).join("\n");
      setField("watch", hundred + "\n101,EX,1", false);
      setField("watch", hundred, true);
      at("packing-build").click();
      check(
        at("bouquet-setup").open &&
          at("bouquet-kit").value === "packing" &&
          at("bouquet-save").disabled &&
          at("bouquet-run").hidden &&
          !at("packing-run").hidden,
        "packing wizard",
      );
      setField("watch", hundred.split("\n").slice(0, 10).join("\n"), true);
      setField("watch", hundred.split("\n").slice(0, 11).join("\n"), false);
      pick("bouquet-kit", "bouquet");
      check(
        !at("bouquet-save").disabled &&
          !at("bouquet-run").hidden &&
          at("packing-run").hidden,
        "bouquet wizard",
      );
      setField("watch", sample, true);
      for (const invalid of [
        "http://shop.example",
        "https://shop.example/",
        "https://EXAMPLE.com",
        "https://shop.example:80",
        "https://a@shop.example",
        "https://127.0.0.1",
        "https://local",
        "https://" + "a".repeat(64) + ".example",
      ])
        setField("origin", invalid, false);
      setField("origin", "https://test.example", true);
      setField("shipping", "-1", false);
      setField("shipping", "0", true);
      for (const s of ["5", "86401", "6.0"]) setField("lead", s, false);
      setField("lead", "86400", true);
      pick("bouquet-times", "day");
      check(at("bouquet-preview").textContent.includes("24회"), "24 checks");
      for (const schedule of all("bouquet-times")) {
        pick("bouquet-times", schedule);
        for (const lead of [6, 60, 839, 840, 841, 899, 900, 901, 86400]) {
          setField("lead", String(lead), true);
          const grant = bouquetConfig(),
            slack = grant.until - grant.times.at(-1);
          check(
            grant.lead === lead &&
              slack >= 900 &&
              slack - lead >= 60 &&
              at("bouquet-preview").textContent.includes(fmt(slack) + "초"),
            "room for final cart",
          );
        }
      }
      at("bouquet-clear").click();
      check(
        !at("bouquet-watch").value &&
          !at("bouquet-origin").value &&
          at("bouquet-save").disabled,
        "clear",
      );
      at("bouquet-shipping").value = "2500";
      at("bouquet-lead").value = "60";
      at("bouquet-origin").value = "https://shop.example";
      setField("watch", sample, true);
      pick("bouquet-times", "two");
      pick("bouquet-case", "mixed");
      pick("bouquet-scope", "all");
      pick("retime-case", "blind");
      pick("retime-count", "two");
      pick("appointment", "late");
      pick("intent", "price");
      pick("offline", "twice");
      document.querySelectorAll("details").forEach((d) => (d.open = true));
      return {
        costs,
        trials,
        resumed,
        history,
        scheduled,
        phase,
        retimed,
        mixes,
        evening,
        bouquet,
        packing,
        policies,
      };
    });
    assert.deepEqual(scores, {
      costs: 160,
      trials: 36,
      resumed: 15,
      history: 12,
      scheduled: 24,
      phase: 60,
      retimed: 36,
      mixes: 404,
      evening: 156,
      bouquet: 220,
      packing: 507,
      policies: 200,
    });
    for (const width of [320, 360, 400, 480, 570, 571, 672, 731, 992, 1440]) {
      await p.setViewportSize({ width, height: 896 });
      const bad = await p.evaluate(() =>
        Array.from(
          document.querySelectorAll(
            "body,header,footer,section,div,label,select,small,span,nav,b,strong",
          ),
        )
          .filter((d) => d.clientWidth && d.scrollWidth > d.clientWidth + 1)
          .map((d) => [
            d.tagName,
            d.id,
            d.className,
            d.clientWidth,
            d.scrollWidth,
          ]),
      );
      assert.deepEqual(
        bad,
        [],
        "overflow at " + width + ": " + JSON.stringify(bad.slice(0, 3)),
      );
    }
    const before = Math.floor(Date.now() / 1000);
    const [config] = await Promise.all([
      p.waitForEvent("download"),
      p.click("#bouquet-save"),
    ]);
    assert.equal(config.suggestedFilename(), "bouquet-watch.json");
    const json = JSON.parse(fs.readFileSync(await config.path(), "utf8"));
    const now = json.times[0] - 300;
    assert.ok(now >= before && now <= Math.floor(Date.now() / 1000));
    assert.deepEqual(json, {
      origin: "https://shop.example",
      watch: [
        [10, "LEAD-A", 100000],
        [11, "LEAD-B", 100000],
        [12, "LEAD-C", 100000],
      ],
      shipping: 2500,
      times: [now + 300, now + 900],
      until: now + 1800,
      lead: 60,
    });
    await config.delete();
    for (const namePart of [
      "Next",
      "Ledger",
      "Agenda",
      "Retime",
      "Evening",
      "Bouquet",
      "Packing",
    ]) {
      const [zip] = await Promise.all([
        p.waitForEvent("download"),
        p.click(
          namePart === "Next"
            ? "#download"
            : "#download-" + namePart.toLowerCase(),
        ),
      ]);
      assert.equal(zip.suggestedFilename(), "OfferWatch-" + namePart + ".zip");
      const base = path.resolve(path.dirname(page), ".."),
        name = zip.suggestedFilename();
      assert.deepEqual(
        fs.readFileSync(await zip.path()),
        fs.readFileSync(
          fs.existsSync(path.join(base, name))
            ? path.join(base, name)
            : path.join(base, "artifacts", name),
        ),
      );
      await zip.delete();
    }
    assert.deepEqual(noise, []);
    console.log(scores, "10 widths, offline, ZIP matches");
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
