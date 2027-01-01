(() => {
  "use strict";
  const rows = __PORCH_TIMES__;
  const study = document.getElementById("study");
  const get = (name) => study.querySelector("#study-" + name);
  const time = get("time");
  function render() {
    const width = Number(
      study.querySelector('input[name="study-width"]:checked').value,
    );
    const sample = rows.filter((row) => row.width === width);
    const ms = time.valueAsNumber;
    const label = (ms / 1000).toFixed(2) + "초";
    get("at").textContent = label;
    time.setAttribute("aria-valuetext", label);
    for (const stage of ["first", "checked", "details"]) {
      const count = sample.filter((row) => row[stage] <= ms).length;
      get(stage).textContent = count;
      get(stage + "-bar").style.width = (100 * count) / sample.length + "%";
    }
    get("zero").textContent = sample.filter((row) => row.zero).length;
    get("zero-now").textContent = sample.filter(
      (row) => row.zero && row.first <= ms,
    ).length;
    get("within").textContent = sample.filter(
      (row) => row.within && row.checked <= ms,
    ).length;
  }
  time.addEventListener("input", render);
  for (const radio of study.querySelectorAll('input[name="study-width"]'))
    radio.addEventListener("change", render);
  render();
})();
