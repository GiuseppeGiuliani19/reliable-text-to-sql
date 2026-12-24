import { h, hideTip, number, percent, s, showTip } from "./dom.js";

const KINDS = {
  G0: ["Nessuna garanzia", "Si prende la soglia che sui database di calibrazione rispetta l'errore massimo, senza margine."],
  G1: ["Garanzia per domanda", "La più usata: un test statistico che tratta ogni domanda come indipendente dalle altre."],
  G2: ["Garanzia per database", "Quella di questo lavoro: le domande sullo stesso database si somigliano, quindi ogni database conta una volta sola."],
};

function bars(title, values, limit, describe) {
  const width = 300, height = 190, left = 34, bottom = 160, top = 10;
  const y = (share) => bottom - share * (bottom - top);
  const band = (width - left) / values.length;
  return s("svg", { class: "chart", viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": `${title}. ${values.map(([alpha, value]) => `errore massimo ${percent(alpha)}: ${percent(value)}`).join("; ")}` },
    [0, 0.25, 0.5, 0.75, 1].map((tick) => [
      s("line", { class: tick ? "grid" : "base", x1: left, x2: width, y1: y(tick), y2: y(tick) }),
      s("text", { x: left - 6, y: y(tick) + 4, "text-anchor": "end" }, percent(tick)),
    ]),
    values.map(([alpha, value], i) => {
      const x = left + i * band + band / 2;
      const tall = Math.max(bottom - y(value), value > 0 ? 1.5 : 0);
      return s("g", {
        onpointermove: (event) => showTip(event.clientX, event.clientY, percent(value, 1), describe(alpha)),
        onpointerleave: hideTip,
      },
        s("rect", { class: "hit", x: x - band / 2, y: top, width: band, height: bottom - top }),
        tall > 0 && s("path", { class: limit !== null && value > limit ? "fill-wrong lift" : "fill-right lift", d: `M${x - 10} ${bottom}v${-Math.max(0, tall - 4)}q0 ${-Math.min(4, tall)} 4 ${-Math.min(4, tall)}h12q4 0 4 ${Math.min(4, tall)}v${Math.max(0, tall - 4)}z` }),
        s("text", { x, y: bottom + 18, "text-anchor": "middle" }, percent(alpha)));
    }),
    limit !== null && [
      s("line", { class: "limit", x1: left, x2: width, y1: y(limit), y2: y(limit) }),
    ]);
}

export function guarantees(overview) {
  const { by_alpha: table, by_size: sizes } = overview.guarantees;
  const alphas = Object.keys(table).map(Number).sort((a, b) => a - b);
  const main = alphas.includes(0.15) ? 0.15 : alphas[0];
  const cell = (alpha, kind) => table[String(alpha)][kind];
  const series = (kind, field) => alphas.map((alpha) => [alpha, cell(alpha, kind)[field]]);
  const { delta } = overview;
  const counts = Object.keys(sizes[String(main)] ?? {}).map(Number).sort((a, b) => a - b);

  return h("div", null,
    h("h1", null, "Quando promettono un errore massimo, lo mantengono?"),
    h("p", { class: "lead" }, `Per ogni garanzia si finge ${number(overview.guarantees.trials)} volte di calibrare il sistema su ${overview.guarantees.databases} database presi a caso e si guarda se l'errore vero supera quello promesso. Può succedere al massimo nel ${percent(delta)} delle prove: è la linea tratteggiata.`),
    h("div", { class: "panels" }, Object.entries(KINDS).map(([kind, [title, text]]) => h("figure", null, h("h3", null, title), h("p", null, text),
      bars(`${title}, quante volte la promessa si rompe`, series(kind, "broken"), delta, (alpha) => `delle prove supera l'errore massimo del ${percent(alpha)}. Consentito: ${percent(delta)}.`)))),
    h("p", { class: "quiet" }, "In orizzontale l'errore massimo promesso, in verticale quante volte la promessa si rompe. In magenta le garanzie non mantenute."),
    h("section", { class: "stack" },
      h("h2", null, "Quanto costa"),
      h("p", null, "Una garanzia più severa fa tacere di più. Ecco quante domande ricevono una risposta, in media tra le prove."),
      h("div", { class: "table", tabindex: "0", role: "region", "aria-label": "Costo delle garanzie" }, h("table", null,
        h("thead", null, h("tr", null, h("th", { scope: "col" }, "Errore massimo"), Object.values(KINDS).map(([title]) => h("th", { scope: "col", class: "n" }, title)))),
        h("tbody", null, alphas.map((alpha) => h("tr", null, h("th", { scope: "row" }, percent(alpha)), Object.keys(KINDS).map((kind) => h("td", { class: "n" }, percent(cell(alpha, kind).answers))))))))),
    counts.length > 0 && h("section", { class: "stack" },
      h("h2", null, "Quanti database servono"),
      h("p", null, `Con un errore massimo del ${percent(main)}, cosa cambia se per calibrare si hanno meno o più database.`),
      h("div", { class: "table", tabindex: "0", role: "region", "aria-label": "Effetto del numero di database" }, h("table", null,
        h("thead", null,
          h("tr", null, h("th", { scope: "col" }, "Database"), h("th", { scope: "col", class: "n" }, "Per domanda: promesse rotte"), h("th", { scope: "col", class: "n" }, "Per database: promesse rotte"), h("th", { scope: "col", class: "n" }, "Per database: risposte date"))),
        h("tbody", null, counts.map((n) => {
          const row = sizes[String(main)][String(n)];
          return h("tr", null, h("th", { scope: "row" }, n), h("td", { class: "n" }, percent(row.G1.broken)), h("td", { class: "n" }, percent(row.G2.broken)), h("td", { class: "n" }, percent(row.G2.answers)));
        }))))));
}
