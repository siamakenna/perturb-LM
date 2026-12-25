(() => {
  const lab = window.labData;
  if (!lab) return;
  const $ = (id) => document.getElementById(id);
  const show = (id, value) => {
    $(id).textContent = value;
  };
  const ap = (x) => (x == null ? "Undefined" : x.toFixed(5));
  const name = (i) => "ABC"[Math.floor(i / 12)] + " · " + coord(i % 12);
  const node = (tag, value) => {
    const n = document.createElement(tag);
    if (value !== undefined) n.textContent = value;
    return n;
  };
  let run,
    generation = 0;
  if (lab.labels !== plates.join("")) throw Error("Plate labels disagree");
  show(
    "runtime",
    (lab.mode === "live"
      ? "Live Python · Recomputes locally"
      : "Offline · Precomputed in Python") +
      " · NumPy " +
      lab.versions.numpy +
      " · scikit-learn " +
      lab.versions.sklearn,
  );
  $("controls").hidden = false;
  function render() {
    const { result: r, settings: s } = run;
    const rows = r.rows.slice(0, Number($("limit").value));
    show("np", ap(r.numpy_ap));
    show("sk", ap(r.sklearn_ap));
    show("gap", r.max_gap.toExponential(2));
    const hits = rows.filter((row) => row[3]).length;
    show(
      "precision",
      hits + " / " + rows.length + " · " + (hits / rows.length).toFixed(2),
    );
    show(
      "state",
      "Plate " +
        name(s.query) +
        " · Treatment " +
        lab.labels[s.query] +
        " · " +
        r.rows.length +
        " candidates · " +
        (r.numpy_ap === null
          ? "No positive. AP undefined."
          : "All ranks agree."),
    );
    $("vector").replaceChildren(
      ...r.query_vector.map((x, i) => {
        const el = node("div", "F" + (i + 1));
        el.append(node("b", x.toFixed(2)));
        el.style.backgroundColor =
          (x < 0 ? "rgba(106,90,215," : "rgba(31,138,131,") +
          Math.min(0.38, 0.05 + 0.13 * Math.abs(x)) +
          ")";
        return el;
      }),
    );
    const header = node("div");
    header.className = "rank header";
    for (const label of ["Rank · Plate · Well", "Cosine", "NumPy", "sklearn"])
      header.append(node("span", label));
    $("ranking").replaceChildren(
      header,
      ...rows.map(([i, a, b, hit], j) => {
        const row = node("div");
        row.className = "rank";
        const track = node("div");
        track.className = "track";
        const fill = node("div");
        fill.style.width = Math.abs(a) * 50 + "%";
        fill.style.left = (a < 0 ? 50 + 50 * a : 50) + "%";
        fill.style.background = hit ? "var(--sea)" : "#6a5ad7";
        track.append(fill);
        row.append(
          node(
            "span",
            j + 1 + " · " + name(i) + " · " + lab.labels[i] + (hit ? " ✓" : ""),
          ),
          track,
          node("span", a.toFixed(5)),
          node("span", b.toFixed(5)),
        );
        $("ranking").setAttribute("aria-label", "Ranked synthetic candidates");
        return row;
      }),
    );
    $("output").hidden = false;
    $("save").disabled = false;
  }
  async function update() {
    const current = ++generation;
    const settings = {
      query,
      excludePlate: $("plate").checked,
      excludeWell: $("well").checked,
      position: Number($("bias").value),
      mapping: $("mapping").value,
    };
    const key = [
      query,
      +settings.excludePlate,
      +settings.excludeWell,
      settings.position,
      settings.mapping,
    ].join("-");
    $("output").hidden = true;
    $("save").disabled = true;
    run = null;
    show("state", "Computing…");
    try {
      let result;
      if (lab.mode === "live") {
        const response = await fetch("/run/" + key);
        if (!response.ok) throw Error();
        result = await response.json();
      } else result = lab.cases[key];
      if (current !== generation) return;
      if (!result) throw Error();
      run = {
        synthetic: true,
        mode: lab.mode,
        versions: lab.versions,
        labels: lab.labels,
        settings,
        result,
      };
      render();
    } catch {
      if (current === generation) {
        run = null;
        show(
          "state",
          "Comparison unavailable. Check the Python server or rebuild the page.",
        );
      }
    }
  }
  $("save").onclick = () => {
    if (!run) return;
    const a = node("a");
    a.href = URL.createObjectURL(
      new Blob([JSON.stringify(run, null, 2)], { type: "application/json" }),
    );
    a.download = "synthetic-ranking.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  for (const id of ["mapping", "bias"]) $(id).onchange = update;
  $("limit").onchange = () => {
    if (run) render();
  };
  window.addEventListener("platechange", update);
  update();
})();
