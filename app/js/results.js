import { h } from "./dom.js";

function table({ caption, columns, rows }) {
  return h("div", { class: "table", tabindex: "0", role: "region", "aria-label": caption }, h("table", null,
    h("caption", null, caption),
    h("thead", null, h("tr", null, columns.map((name, i) => h("th", { scope: "col", class: i && "n" }, name)))),
    h("tbody", null, rows.map(([first, ...rest]) => h("tr", null, h("th", { scope: "row" }, first), rest.map((value) => h("td", { class: "n" }, value)))))));
}

export function results(overview) {
  const { findings = [], limits = [] } = overview;
  return h("div", null,
    h("h1", null, "Cinque domande, cinque risposte"),
    h("p", { class: "lead" }, "Le ipotesi sono state scritte prima di vedere i risultati. Quelle sbagliate restano qui, con lo stesso spazio delle altre."),
    h("section", null, findings.map((item) => h("article", { class: "finding" },
      h("div", null, h("h2", null, item.question), h("p", { class: "quiet" }, "Ipotesi: ", item.hypothesis)),
      h("div", null, h("p", null, h("span", { class: `outcome ${item.confirmed ? "" : "no"}` }, item.outcome)), item.text.map((line) => h("p", null, line)), item.tables?.map(table))))),
    limits.length > 0 && h("section", { class: "stack" }, h("h2", null, "Cosa questo lavoro non dimostra"), h("ul", null, limits.map((line) => h("li", null, h("p", null, line))))));
}
