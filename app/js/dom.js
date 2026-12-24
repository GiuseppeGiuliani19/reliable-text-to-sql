// Piccoli aiuti. Il testo entra sempre come testo: nessun contenuto diventa mai HTML.
const SVG = "http://www.w3.org/2000/svg";

function fill(node, attributes, children) {
  for (const [name, value] of Object.entries(attributes ?? {})) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

export const h = (tag, attributes, ...children) => fill(document.createElement(tag), attributes, children);
export const s = (tag, attributes, ...children) => fill(document.createElementNS(SVG, tag), attributes, children);

const whole = new Intl.NumberFormat("it-IT", { useGrouping: "always" });
export const number = (value) => whole.format(value);
export const percent = (share, digits = 0) =>
  `${(share * 100).toLocaleString("it-IT", { minimumFractionDigits: digits, maximumFractionDigits: digits })}%`;
export const count = (n, one, many) => `${number(n)} ${n === 1 ? one : many}`;

const loaded = new Map();
export function load(path) {
  if (!loaded.has(path)) {
    loaded.set(
      path,
      fetch(path).then((answer) => {
        if (!answer.ok) {
          loaded.delete(path);
          throw new Error(`Non riesco a leggere ${path}.`);
        }
        return answer.json();
      }),
    );
  }
  return loaded.get(path);
}

const KEYWORDS =
  /("[^"]*"|'[^']*')|\b(select|distinct|from|where|join|left|right|inner|outer|on|as|and|or|not|in|is|null|like|between|exists|group by|order by|having|limit|union|all|except|intersect|count|sum|avg|min|max|asc|desc|case|when|then|else|end|cast|with)\b/gi;

export function sql(text) {
  const block = h("pre");
  let last = 0;
  for (const match of text.matchAll(KEYWORDS)) {
    if (!match[2]) continue;
    block.append(text.slice(last, match.index), h("b", null, match[2]));
    last = match.index + match[2].length;
  }
  block.append(text.slice(last));
  return block;
}

export function resultTable(result, caption) {
  if (result.error) return h("p", { class: "notice bad" }, `La query non funziona: ${result.error}`);
  if (!result.total) return h("p", { class: "quiet" }, "Nessuna riga.");
  const rest = result.total - result.rows.length;
  return h(
    "div",
    { class: "table data", tabindex: "0", role: "region", "aria-label": caption },
    h(
      "table",
      null,
      h("thead", null, h("tr", null, result.columns.map((name) => h("th", { scope: "col" }, name)))),
      h("tbody", null, result.rows.map((row) => h("tr", null, row.map((value) => h("td", null, value === null ? "vuoto" : String(value)))))),
    ),
    rest > 0 && h("p", { class: "quiet" }, `e altre ${number(rest)} righe`),
  );
}

const tip = document.getElementById("tip");
export function showTip(x, y, title, text) {
  tip.replaceChildren(h("b", null, title), text ?? "");
  tip.hidden = false;
  const box = tip.getBoundingClientRect();
  tip.style.left = `${Math.min(Math.max(8, x + 14), innerWidth - box.width - 8)}px`;
  tip.style.top = `${y + 18 + box.height > innerHeight ? y - box.height - 12 : y + 18}px`;
}
export const hideTip = () => (tip.hidden = true);

// Un simbolo per ogni esito: la forma cambia insieme al colore.
export function mark(kind, x = 7, y = 7, r = 4.6) {
  if (kind === "wrong") {
    const d = r * 0.78;
    return s("path", { class: "mark-wrong", d: `M${x - d} ${y - d}L${x + d} ${y + d}M${x + d} ${y - d}L${x - d} ${y + d}` });
  }
  return s("circle", { class: `mark-${kind}`, cx: x, cy: y, r });
}
export const icon = (kind) => s("svg", { viewBox: "0 0 14 14", "aria-hidden": "true" }, mark(kind));
