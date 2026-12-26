import { answerBox, route } from "./question.js";
import { count, h, percent, resultTable, sql } from "./dom.js";

const EXAMPLE = "bookshop.sqlite";
const SUGGESTIONS = [
  "How many books are there?",
  "How many customers live in Naples?",
  "Which author has sold the most copies?",
  "What are the titles of the books published after 2015?", // l'anno non c'è: deve tacere
];
const session = { database: null, alpha: 0.2, checked: 0, answer: null };

async function send(path, body, binary) {
  const answer = await fetch(path, { method: "POST", headers: { "Content-Type": binary ? "application/octet-stream" : "application/json" }, body: binary ? body : JSON.stringify(body) }).catch(() => null);
  if (!answer) throw new Error("L'app non risponde: controlla che sia ancora aperta nel terminale.");
  const content = await answer.json().catch(() => ({}));
  if (!answer.ok) throw new Error(typeof content.detail === "string" ? content.detail : "Richiesta non valida.");
  return content;
}

const offline = () => h("div", { class: "stack" },
  h("h1", null, "Prova con il tuo database"),
  h("p", { class: "lead" }, "Per questa parte il modello deve girare davvero: serve un computer con una scheda NVIDIA da almeno 4 GB. Il resto dell'app funziona anche qui."),
  h("p", null, "Scarica il progetto, installalo come spiega il README e avvia:"),
  h("pre", null, "python -m reliable_sql.server"));

export async function own(overview) {
  const status = await fetch("api/status").then((answer) => (answer.ok ? answer.json() : null)).catch(() => null);
  if (!status?.live) return offline();

  const problem = h("p", { class: "notice bad", role: "alert", hidden: true });
  const fail = (error) => { problem.textContent = error.message; problem.hidden = false; };
  const stage = h("div", { class: "stack", "aria-live": "polite" });
  const guarantee = h("div", { class: "stack" });

  const alphas = Object.keys(overview.guarantees.by_alpha).map(Number).filter((alpha) => alpha >= 0.1).sort((a, b) => a - b);
  const alpha = h("select", { id: "own-alpha" }, alphas.map((value) => h("option", { value, selected: value === session.alpha }, percent(value))));
  alpha.addEventListener("change", async () => { session.alpha = Number(alpha.value); if (session.database) await refresh().catch(fail); });

  const file = h("input", { type: "file", id: "file", accept: ".sqlite,.db,.sqlite3", class: "visually-hidden" });
  const name = h("span");
  const describe = () => {
    name.textContent = session.database
      ? `${session.database.name}: ${count(session.database.tables, "tabella", "tabelle")}. Scegli un altro file per cambiarlo.`
      : "Scegli o trascina un file SQLite, massimo 50 MB. Si apre in sola lettura e resta su questo computer.";
  };
  describe();
  const drop = h("label", { class: "drop", for: "file" }, h("b", null, "Il tuo database"), h("br"), name, file);
  async function upload(chosen) {
    if (!chosen) return;
    problem.hidden = true;
    name.textContent = `Leggo ${chosen.name}…`;
    try {
      session.database = await send(`api/databases?name=${encodeURIComponent(chosen.name)}`, chosen, true);
      session.checked = 0;
      session.answer = null;
      describe();
      alpha.disabled = false;
      await refresh();
      desk();
    } catch (error) {
      describe();
      fail(error);
    } finally {
      file.value = ""; // così si può riscegliere lo stesso file
    }
  }
  file.addEventListener("change", () => upload(file.files[0]));
  const example = h("button", { type: "button", onclick: async () => {
    const answer = await fetch("example.sqlite").catch(() => null);
    if (!answer?.ok) return fail(new Error("Non trovo il database di esempio."));
    await upload(new File([await answer.blob()], EXAMPLE));
  } }, "Usa una libreria inventata");
  drop.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (event) => { event.preventDefault(); drop.classList.remove("over"); upload(event.dataTransfer.files[0]); });

  let own = null;
  async function refresh() {
    own = await send(`api/databases/${session.database.id}/guarantee`, { alpha: session.alpha });
    // L'errore massimo si sceglie prima: cambiarlo dopo aver visto i risultati falserebbe la garanzia.
    alpha.disabled = session.checked > 0;
    guarantee.replaceChildren(
      h("h2", null, own.certified ? "Garantito sul tuo database" : "Non ancora garantito"),
      h("meter", { min: 0, max: 1, value: own.progress, "aria-label": "Avanzamento della garanzia" }),
      h("p", null, `${count(own.checked, "risposta controllata", "risposte controllate")}, ${count(own.wrong, "sbagliata", "sbagliate")}. `,
        own.certified
          ? `L'errore resta sotto il ${percent(session.alpha)}, con una sicurezza del ${percent(1 - overview.delta)}.`
          : "Continua a controllare tutte le risposte, non solo le più facili: la garanzia si apre quando le prove bastano."));
  }

  function desk() {
    const text = h("input", { type: "text", id: "ask", maxlength: 500, placeholder: "How many customers are there?", autocomplete: "off" });
    const button = h("button", { class: "main", type: "submit" }, "Chiedi");
    const place = h("div", { class: "stack" });
    const ideas = session.database.name === EXAMPLE.split(".")[0] && h("p", { class: "ideas" }, "Per esempio: ",
      SUGGESTIONS.map((idea) => h("button", { type: "button", onclick: () => { text.value = idea; form.requestSubmit(button); } }, idea)));
    const form = h("form", { class: "ask", onsubmit: async (event) => {
      event.preventDefault();
      if (text.value.trim().length < 3) return text.focus();
      problem.hidden = true;
      button.disabled = true;
      place.replaceChildren(h("p", { class: "loading" }, "Scrivo nove tentativi e li confronto. La prima volta carico anche il modello: può servire un minuto."));
      try {
        session.answer = await send(`api/databases/${session.database.id}/ask`, { question: text.value });
        show(place);
      } catch (error) {
        place.replaceChildren();
        fail(error);
      } finally {
        button.disabled = false;
      }
    } }, h("label", { for: "ask" }, "La tua domanda"), text, button);
    stage.replaceChildren(...[form, ideas, h("p", { class: "quiet" }, "Scrivi in inglese: il sistema è stato calibrato così, e con le domande in italiano sbaglia di più."), h("details", null, h("summary", null, "Cosa c'è nel database"), h("pre", null, session.database.schema)), place].filter(Boolean));
    text.focus();
  }

  function show(place) {
    const item = session.answer;
    const { answers, list } = route({ ...item, id: "" }, item.schema, own.threshold);
    const check = h("div", { class: "check" });
    const judge = async (wrong) => {
      for (const button of check.querySelectorAll("button")) button.disabled = true;
      try {
        const { checked, repeated } = await send(`api/databases/${session.database.id}/check`, { question: item.question, confidence: item.confidence, wrong });
        session.checked = checked;
        await refresh();
        check.replaceChildren(h("p", { class: "quiet" }, wrong ? "Segnata come sbagliata." : "Segnata come giusta.", repeated ? " Avevi già controllato questa domanda: conta una volta sola." : ""));
      } catch (error) {
        fail(error);
      }
    };
    if (answers) check.append(h("b", null, "È giusta?"), h("button", { type: "button", onclick: () => judge(false) }, "Giusta"), h("button", { type: "button", onclick: () => judge(true) }, "Sbagliata"));
    const unsure = !answers && item.sql && h("details", null, h("summary", null, "Cosa avrebbe risposto, senza garanzia"), resultTable(item.result, "Risposta non garantita"), sql(item.sql));
    place.replaceChildren(...[h("p", { class: "asked" }, item.question), answerBox(item, answers), unsure, check, list].filter(Boolean));
  }

  if (session.database) {
    await refresh().catch(fail);
    desk();
  } else {
    stage.replaceChildren(h("p", { class: "lead" }, "Carica un database per cominciare. Poi fai domande e di' se le risposte sono giuste: dopo un po' il sistema saprà quanto puoi fidarti proprio sul tuo."));
  }
  return h("div", null,
    h("h1", null, "Prova con il tuo database"),
    h("p", { class: "lead" }, "La garanzia calcolata sui database di prova vale in media. Per il tuo ne serve una sua, e si costruisce controllando le risposte. All'inizio aspettati molte astensioni: nelle prove rispondeva a circa una domanda su nove, e per la garanzia al 20% ne servivano circa 140."),
    h("div", { class: "desk" },
      h("div", { class: "setup" }, h("div", { class: "stack" }, drop, example), h("div", null, h("label", { for: "own-alpha" }, "Errore massimo che accetti"), alpha), guarantee),
      h("div", { class: "stack" }, problem, stage)));
}
