// Invented treatment labels. Plate A is the query source. Never include the query itself.
const plates = ["ABCDABEFGHIJ", "ABCDEFAGKLMB", "ABCDQREGFHIB"];
const coord = (i) => "ABC"[Math.floor(i / 4)] + ((i % 4) + 1);
const byId = (id) => document.getElementById(id);
let query = 1;
const cells = plates.map((labels, p) => {
  const group = document.createElement("div");
  group.className = "grid";
  const title = document.createElement("b");
  title.textContent = "Plate " + "ABC"[p];
  group.append(title);
  byId("plates").append(group);
  return [...labels].map((label, i) => {
    const cell = document.createElement(p === 0 ? "button" : "span");
    if (p === 0) {
      cell.addEventListener("click", () => {
        query = i;
        draw();
      });
    } else cell.setAttribute("role", "img");
    group.append(cell);
    return cell;
  });
});

function draw() {
  window.dispatchEvent(new Event("platechange"));
  let matches = 0;
  let available = 0;
  const target = plates[0][query];
  cells.forEach((row, p) =>
    row.forEach((cell, i) => {
      const label = plates[p][i];
      const selected = p === 0 && query === i;
      const blocked =
        (p === 0 && byId("plate").checked) ||
        (i === query && byId("well").checked);
      const state = selected
        ? "query"
        : blocked
          ? "excluded"
          : label === target
            ? "match"
            : "other";
      if (state === "match") matches++;
      if (!selected && !blocked) available++;
      cell.className = state;
      cell.textContent = state === "excluded" ? "×" : label;
      cell.title =
        "Plate " +
        "ABC"[p] +
        ", " +
        coord(i) +
        ", treatment " +
        label +
        ", " +
        state;
      cell.setAttribute("aria-label", cell.title);
      if (!p) cell.setAttribute("aria-pressed", String(selected));
    }),
  );
  byId("score").textContent =
    matches +
    (matches === 1 ? " match" : " matches") +
    " / " +
    available +
    " candidates";
  byId("reason").textContent =
    coord(query) +
    " · Treatment " +
    target +
    " · " +
    (matches
      ? "Eligible for ranking"
      : "No positive remains. AP is undefined.");
}
for (const id of ["plate", "well"]) byId(id).addEventListener("change", draw);
byId("reset").addEventListener("click", () => {
  byId("plate").checked = byId("well").checked = true;
  query = 1;
  draw();
});
draw();
byId("interactive").hidden = false;
