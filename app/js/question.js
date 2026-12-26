import { count, h, icon, load, percent, resultTable, s, sql } from "./dom.js";
import { chosenPercent, outcome, threshold } from "./state.js";

const CLUES = {
  accordo: "Accordo tra i tentativi",
  sicurezza: "Sicurezza del modello mentre scrive",
  rilettura: "Rilettura della query",
  forma: "Forma della query",
  risultato: "Tipo di risultato",
  esempi: "Somiglianza con domande già risolte",
};

function effectsChart(effects) {
  const rows = Object.entries(effects);
  const reach = Math.max(1, ...rows.map(([, value]) => Math.abs(value)));
  const width = 520, middle = 380, span = 125, height = rows.length * 28 + 26;
  return s(
    "svg",
    { class: "chart effects", viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": rows.map(([key, value]) => `${CLUES[key]}: ${value > 0 ? "più" : "meno"} fiducia, ${Math.abs(value).toFixed(1)}`).join("; ") },
    s("text", { x: middle - 8, y: 12, "text-anchor": "end" }, "meno fiducia"),
    s("text", { x: middle + 8, y: 12 }, "più fiducia"),
    rows.map(([key, value], i) => {
      const y = 24 + i * 28, size = (Math.abs(value) / reach) * span;
      return [
        s("text", { x: 0, y: y + 13, class: "strong" }, CLUES[key]),
        s("rect", { class: value >= 0 ? "fill-right" : "fill-wrong", x: value >= 0 ? middle : middle - size, y, width: Math.max(size, 1), height: 16, rx: 2 }),
      ];
    }),
    s("line", { class: "base", x1: middle, x2: middle, y1: 20, y2: height }),
  );
}

function voteStrip(votes, attempts) {
  return s("svg", { viewBox: `0 0 ${attempts * 14} 14`, "aria-hidden": "true" },
    Array.from({ length: attempts }, (_, i) => s("circle", { cx: i * 14 + 7, cy: 7, r: 5, class: i < votes ? "fill-right" : "fill-quiet" })));
}

export function route(item, schema, limit) {
  const answers = item.sql && limit !== null && item.confidence >= limit;
  const failed = item.attempts - item.groups.reduce((sum, [, votes]) => sum + votes, 0);
  // Se arrotondate sembrano uguali, fiducia e soglia si mostrano con più decimali.
  const digits = limit === null || percent(item.confidence) !== percent(limit) ? 0 : 2;
  const steps = [];
  steps.push([
    "Legge il database",
    h("details", null, h("summary", null, "Tabelle, colonne ed esempi di valori"), h("pre", null, schema)),
    item.values.length > 0 && h("p", null, "Ritrova nel database le parole della domanda: ", item.values.map(([table, column, value]) => `${table}.${column} = “${value}”`).join(", "), "."),
  ]);
  if (item.examples.length) {
    steps.push([
      "Cerca domande simili già risolte",
      h("p", { class: "quiet" }, "Vengono sempre da altri database, quindi non contengono la risposta."),
      h("details", null, h("summary", null, count(item.examples.length, "esempio trovato", "esempi trovati")),
        h("div", { class: "pairs" }, item.examples.map((example) => h("div", null, h("p", null, example.question, " ", h("span", { class: "quiet" }, `(${example.database})`)), sql(example.sql))))),
    ]);
  }
  steps.push([
    `Scrive ${item.attempts} tentativi e li mette ai voti`,
    h("p", null, item.groups.length ? "I tentativi si contano per risultato, anche su copie del database con dati cambiati: due query diverse che danno sempre lo stesso risultato votano insieme." : "Nessun tentativo funziona."),
    item.groups.length > 0 && h("ol", { class: "votes" }, item.groups.slice(0, 4).map(([text, votes]) => h("li", null, h("div", null, voteStrip(votes, item.attempts), h("span", { class: "count" }, `${votes} su ${item.attempts}`)), sql(text)))),
    item.groups.length > 4 && h("p", { class: "quiet" }, `e altri ${item.groups.length - 4} risultati diversi`),
    failed > 0 && h("p", { class: "quiet" }, count(failed, "tentativo non funziona", "tentativi non funzionano"), "."),
    !item.sql && item.failed_sql && sql(item.failed_sql),
  ]);
  if (item.sql) {
    steps.push([
      "Misura quanto fidarsi",
      h("p", null, "Fiducia: ", h("b", null, percent(item.confidence)), ". Ecco cosa la alza e cosa la abbassa rispetto a una query media."),
      effectsChart(item.effects),
    ]);
  }
  steps.push([
    "Decide",
    h("p", null, limit === null
      ? `Nessuna soglia garantisce un errore massimo del ${chosenPercent()}%: tace.`
      : item.sql
        ? `Per un errore massimo del ${chosenPercent()}% serve una fiducia di almeno ${percent(limit, digits)}. Qui è ${percent(item.confidence, digits)}: ${answers ? "risponde" : "tace"}.`
        : "Senza una query che funziona, tace."),
  ]);
  return { answers, list: h("ol", { class: "route" }, steps.map(([title, ...body]) => h("li", null, h("h2", null, title), body))) };
}

export function answerBox(item, answers) {
  if (!answers) return h("div", { class: "verdict silent" }, h("p", null, h("strong", null, "Nessuna risposta")), h("p", null, "Il sistema non è abbastanza sicuro per rispondere."));
  return h("div", { class: "verdict" }, resultTable(item.result, "Risposta"), sql(item.sql));
}

function detail(item, schema, limit) {
  const { answers, list } = route(item, schema, limit);
  const right = item.strict
    ? "La query scelta è giusta: dà lo stesso risultato del riferimento, anche su dati cambiati."
    : item.simple
      ? "La query scelta dà il risultato giusto solo per caso: su dati cambiati non corrisponde più al riferimento."
      : item.sql ? "La query scelta è sbagliata: il risultato non corrisponde al riferimento." : "Non c'è una query da confrontare.";
  const lesson = item.sql && (answers ? (item.strict ? "" : " Doveva tacere.") : item.strict ? " Poteva rispondere." : " Ha fatto bene a tacere.");
  return h(
    "article",
    null,
    h("p", { class: "asked" }, item.question),
    answerBox(item, answers),
    list,
    h("section", null,
      h("h2", null, "Confronto con la risposta giusta"),
      h("p", { class: "lead" }, right, h("b", null, lesson || "")),
      h("div", { class: "compare" },
        item.sql && h("div", null, h("h3", null, "Query scelta"), sql(item.sql), resultTable(item.result, "Risultato della query scelta")),
        h("div", null, h("h3", null, "Riferimento"), sql(item.gold), resultTable(item.gold_result, "Risultato del riferimento")))),
  );
}

export async function question(overview, [name, id]) {
  const limit = threshold(overview);
  const zone = overview.databases.find((item) => item.name === name) ?? overview.databases[0];
  const content = await load(`data/db/${zone.name}.json`);
  const rows = new Map(zone.questions.map((row) => [row[0], row]));
  const current = content.questions.find((item) => item.id === id) ?? content.questions[0];

  const choose = h("select", { id: "db", onchange: () => (location.hash = `#/domanda/${choose.value}`) },
    [...overview.databases].sort((a, b) => a.name.localeCompare(b.name)).map((item) => h("option", { value: item.name, selected: item === zone }, `${item.name.replaceAll("_", " ")} (${item.questions.length})`)));
  const filter = h("select", { id: "kind" }, [["", "Tutte le domande"], ["right", "Risposte giuste"], ["wrong", "Risposte sbagliate"], ["silent", "Astensioni"]].map(([value, text]) => h("option", { value }, text)));
  const list = h("ol", { "aria-label": "Domande" });
  const words = h("input", { type: "search", id: "words", placeholder: "Cerca nelle domande" });
  function draw() {
    const wanted = words.value.trim().toLowerCase();
    const shown = content.questions.filter((item) => {
      const kind = outcome(rows.get(item.id), limit);
      return (!filter.value || kind === filter.value) && item.question.toLowerCase().includes(wanted);
    });
    list.replaceChildren(...shown.map((item) => {
      const kind = outcome(rows.get(item.id), limit);
      return h("li", null, h("a", { href: `#/domanda/${zone.name}/${item.id}`, "aria-current": item === current && "true" },
        icon(kind === "silent" ? "quiet" : kind), h("span", null, item.question, h("span", { class: "visually-hidden" }, { right: ", risposta giusta", wrong: ", risposta sbagliata", silent: ", nessuna risposta" }[kind]))));
    }));
    if (!shown.length) list.replaceChildren(h("li", { class: "quiet" }, "Nessuna domanda con questi filtri."));
  }
  filter.addEventListener("change", draw);
  words.addEventListener("input", draw);
  draw();
  queueMicrotask(() => list.querySelector("[aria-current]")?.scrollIntoView({ block: "nearest" }));

  return h("div", null,
    h("h1", null, "Una domanda, passo per passo"),
    h("p", { class: "lead" }, `Errore massimo: ${chosenPercent()}%. Si cambia dalla `, h("a", { href: "#/mappa" }, "mappa"), "."),
    h("div", { class: "split" },
      h("div", { class: "picker" }, h("div", null, h("label", { for: "db" }, "Database"), choose), h("div", null, h("label", { for: "kind" }, "Mostra"), filter), h("div", null, h("label", { class: "visually-hidden", for: "words" }, "Cerca"), words), list),
      detail(current, content.schema, limit)));
}
