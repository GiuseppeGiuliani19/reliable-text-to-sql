import { count, h, hideTip, icon, mark, number, percent, s, showTip } from "./dom.js";
import { choosePercent, chosenPercent, outcome, threshold } from "./state.js";

const COLUMNS = 10;
const STEP = 14;
const NAMES = { right: "Risposta giusta", wrong: "Risposta sbagliata", silent: "Non lo so" };

export function map(overview) {
  const total = overview.databases.reduce((sum, zone) => sum + zone.questions.length, 0);
  const reading = h("p", { class: "reading", "aria-live": "polite" });
  const silence = h("p");
  const value = h("output", { for: "alpha" });
  const slider = h("input", { type: "range", id: "alpha", min: 5, max: 30, step: 1, value: chosenPercent() });
  const reveal = h("input", { type: "checkbox", id: "reveal" });
  const zones = overview.databases.map((zone) => ({ zone, drawing: s("svg", { "aria-hidden": "true" }), link: null }));

  function draw() {
    const limit = threshold(overview);
    const tally = { right: 0, wrong: 0, spared: 0, lost: 0 };
    for (const item of zones) {
      const rows = Math.ceil(item.zone.questions.length / COLUMNS);
      item.drawing.setAttribute("viewBox", `0 0 ${COLUMNS * STEP} ${rows * STEP}`);
      let answered = 0;
      const marks = item.zone.questions.map((question, i) => {
        let kind = outcome(question, limit);
        if (kind === "silent") {
          const hidden = question[2] ? "lost" : "spared";
          tally[hidden] += 1;
          if (reveal.checked) kind = hidden;
        } else {
          tally[kind] += 1;
          answered += 1;
        }
        return mark(kind, (i % COLUMNS) * STEP + STEP / 2, Math.floor(i / COLUMNS) * STEP + STEP / 2, 4.8);
      });
      item.drawing.replaceChildren(...marks);
      item.link.setAttribute("aria-label", `${item.zone.name}: ${answered} risposte su ${item.zone.questions.length} domande`);
    }
    const p = chosenPercent();
    value.textContent = `${p}%`;
    slider.setAttribute("aria-valuetext", `${p} per cento`);
    const answers = tally.right + tally.wrong;
    if (limit === null) {
      reading.replaceChildren(`Con al massimo ${p} errori su 100 risposte, `, h("b", null, "il sistema tace sempre"), ": nessuna soglia dà questa garanzia.");
    } else {
      reading.replaceChildren(
        "Risponde a ", h("b", null, number(answers)), ` domande su ${number(total)} e ne sbaglia `,
        h("b", null, number(tally.wrong)), ` (${percent(tally.wrong / answers, 1)}). Alle altre dice “non lo so”.`,
      );
    }
    silence.textContent = `Tacendo evita ${count(tally.spared, "errore", "errori")} e rinuncia a ${count(tally.lost, "risposta giusta", "risposte giuste")}.`;
  }

  const at = (event, item) => {
    const box = item.drawing.getBoundingClientRect();
    if (event.clientY < box.top || event.clientY > box.bottom) return null;
    const size = box.width / COLUMNS;
    const column = Math.floor((event.clientX - box.left) / size);
    const i = Math.floor((event.clientY - box.top) / size) * COLUMNS + column;
    return column >= 0 && column < COLUMNS && item.zone.questions[i] ? i : null;
  };

  for (const item of zones) {
    item.link = h(
      "a",
      {
        class: "zone",
        href: `#/domanda/${item.zone.name}`,
        onclick: (event) => {
          const i = event.detail ? at(event, item) : null;
          if (i === null) return;
          event.preventDefault();
          location.hash = `#/domanda/${item.zone.name}/${item.zone.questions[i][0]}`;
        },
        onpointermove: (event) => {
          const i = at(event, item);
          for (const node of item.drawing.querySelectorAll(".mark-on")) node.classList.remove("mark-on");
          if (i === null) return hideTip();
          const question = item.zone.questions[i];
          item.drawing.children[i].classList.add("mark-on");
          const kind = outcome(question, threshold(overview));
          const why = kind === "silent" ? (question[2] ? "Avrebbe risposto bene." : "Avrebbe sbagliato.") : "";
          showTip(event.clientX, event.clientY, NAMES[kind], `Fiducia ${percent(Math.max(0, question[1]))}. ${why}`);
        },
        onpointerleave: () => {
          hideTip();
          for (const node of item.drawing.querySelectorAll(".mark-on")) node.classList.remove("mark-on");
        },
      },
      h("span", null, item.zone.name.replaceAll("_", " ")),
      item.drawing,
    );
  }

  slider.addEventListener("input", () => {
    choosePercent(Number(slider.value));
    draw();
  });
  reveal.addEventListener("change", draw);
  draw();

  return h(
    "div",
    null,
    h("h1", null, "Meglio tacere che sbagliare"),
    h(
      "p",
      { class: "lead" },
      `Un modello linguistico piccolo traduce domande in SQL. Ogni segno è una delle ${number(total)} domande di prova, ogni zona uno dei ${overview.databases.length} database che non aveva mai visto.`,
    ),
    h(
      "div",
      { class: "helm" },
      h(
        "div",
        { class: "scale" },
        h("label", { for: "alpha" }, "Errore massimo che accetti: ", value),
        slider,
        h("div", { class: "ticks", "aria-hidden": "true" }, [5, 10, 15, 20, 25, 30].map((n) => h("span", null, `${n}%`))),
      ),
      h("div", { class: "summary" }, reading, silence),
    ),
    h(
      "div",
      { class: "legend" },
      h("span", null, icon("right"), "giusta"),
      h("span", null, icon("wrong"), "sbagliata"),
      h("span", null, s("svg", { viewBox: "0 0 14 14", "aria-hidden": "true" }, s("rect", { width: 14, height: 14, rx: 2, fill: "#dcecf6" }), mark("silent")), "non lo so"),
      h("label", { for: "reveal" }, reveal, "Mostra cosa avrebbe risposto dove tace"),
    ),
    h("div", { class: "sheet" }, zones.map((item) => item.link)),
  );
}
