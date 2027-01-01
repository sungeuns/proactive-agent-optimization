"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const site = "https://sungeuns.github.io/proactive-agent-optimization/";
  const examples = window.OfferWatchExamples;
  const labels = Array.from(document.querySelectorAll("[data-en]"), (el) => [
    el,
    el.textContent.trim(),
  ]);
  const url = new URL(location.href);
  let en = url.searchParams.get("lang") === "en";
  let runtime = url.searchParams.get("runtime") === "node" ? "node" : "python";
  let choice =
    url.searchParams.get("case") === "over-budget" ? "over-budget" : "eligible";
  const t = (ko, english) => (en ? english : ko);
  let download;
  function draw() {
    const lang = en ? "en" : "ko";
    document.documentElement.lang = lang;
    for (const [el, ko] of labels) el.textContent = t(ko, el.dataset.en);
    $("language").textContent = t("EN", "한국어");
    $("language").lang = t("en", "ko");
    $("home").href = "index.html?lang=" + lang + "&runtime=" + runtime;
    const guide = "spec/0.2/index.html?lang=" + lang;
    $("guide").href = guide + "#contract";
    $("check").href = guide + "&case=" + choice + "#check";
    for (const a of document.querySelectorAll("[data-guide]"))
      a.href = guide + "#" + a.dataset.guide;
    for (const b of document.querySelectorAll("[data-case]"))
      b.setAttribute("aria-pressed", String(b.dataset.case === choice));
    for (const b of document.querySelectorAll("[data-runtime]"))
      b.setAttribute("aria-pressed", String(b.dataset.runtime === runtime));

    const python = runtime === "python";
    const pkg = examples.packages[runtime];
    $("archive").href = pkg.href;
    $("archive").textContent = (python ? "Python wheel" : "npm tarball") + " ↓";
    $("environment").textContent = python
      ? t(
          "가상환경에서 실행하세요. 설치할 파일의 SHA-256이 명령에 포함돼 있습니다.",
          "Run in a virtual environment. This command pins the wheel by SHA-256.",
        )
      : t(
          "npm 프로젝트 폴더에서 실행하세요. CommonJS, ESM과 TypeScript 선언을 지원합니다.",
          "Run inside an npm project. Includes CommonJS, ES modules and TypeScript declarations.",
        );
    $("installCommand").textContent = python
      ? 'python3 -m pip install "' +
        site +
        pkg.href +
        "#sha256=" +
        pkg.sha256 +
        '"'
      : "npm install " + site + pkg.href;
    $("methods").textContent = python
      ? "make_hint · make_quote"
      : "makeHint · makeQuote";
    const file = python ? "demo.py" : "demo.cjs";
    $("filename").textContent = file;
    $("runLine").textContent = (python ? "python3 " : "node ") + file;
    const { packet } = window.OfferWatchCases.find((row) => row.id === choice);
    const verdict = window.OfferWatch.check(JSON.stringify(packet));
    $("decision").textContent = verdict.decision + " " + verdict.reason;
    $("why").textContent =
      choice === "eligible"
        ? t(
            "한도와 같아 최종 확인 대상입니다.",
            "Exactly on budget. Recheck before delivery.",
          )
        : t(
            "한도보다 1원 높아 알림을 보내지 않습니다.",
            "One won above budget. Suppress the alert.",
          );
    const code = examples[runtime].replace(
      "700000",
      String(packet.quote.total),
    );
    $("source").textContent = code;
    if (download) URL.revokeObjectURL(download);
    download = URL.createObjectURL(
      new Blob([code], { type: "text/plain;charset=utf-8" }),
    );
    $("save").href = download;
    $("save").download = file;
    $("save").textContent = t(file + " 내려받기 ↓", "Download " + file + " ↓");
  }
  function update() {
    if (/^https?:$/.test(location.protocol)) {
      const current = new URL(location.href);
      current.searchParams.set("lang", en ? "en" : "ko");
      current.searchParams.set("runtime", runtime);
      current.searchParams.set("case", choice);
      history.replaceState(null, "", current);
    }
    draw();
  }
  for (const b of document.querySelectorAll("[data-case],[data-runtime]")) {
    b.onclick = () => {
      runtime = b.dataset.runtime ?? runtime;
      choice = b.dataset.case ?? choice;
      update();
    };
  }
  $("language").onclick = () => {
    en = !en;
    update();
  };
  for (const [b, ko] of labels.filter(([el]) => el.dataset.copy)) {
    let timer;
    b.onclick = async () => {
      const src = $(b.dataset.copy);
      clearTimeout(timer);
      try {
        await navigator.clipboard.writeText(src.textContent);
        b.textContent = t("복사됨", "Copied");
      } catch {
        const range = document.createRange();
        range.selectNodeContents(src);
        getSelection().removeAllRanges();
        getSelection().addRange(range);
        b.textContent = t("선택됨", "Selected");
      }
      timer = setTimeout(() => (b.textContent = t(ko, b.dataset.en)), 1600);
    };
  }
  draw();
})();
