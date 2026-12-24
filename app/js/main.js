import { h, hideTip, load } from "./dom.js";
import { guarantees } from "./guarantees.js";
import { map } from "./map.js";
import { own } from "./own.js";
import { question } from "./question.js";
import { results } from "./results.js";

const VIEWS = { mappa: map, domanda: question, garanzie: guarantees, tuo: own, risultati: results };
const main = document.getElementById("content");
let turn = 0;
let shown = null;

async function show() {
  const [view, ...rest] = location.hash.replace(/^#\/?/, "").split("/");
  const name = view in VIEWS ? view : "mappa";
  const mine = ++turn;
  hideTip();
  for (const link of document.querySelectorAll(".top nav a")) {
    if (link.hash === `#/${name}`) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  try {
    const content = await VIEWS[name](await load("data/overview.json"), rest);
    if (mine !== turn) return; // nel frattempo si è cambiata pagina
    const position = main.querySelector(".picker ol")?.scrollTop;
    main.replaceChildren(content);
    if (position && shown === name) main.querySelector(".picker ol").scrollTop = position;
  } catch (error) {
    if (mine === turn) main.replaceChildren(h("p", { class: "notice bad", role: "alert" }, `${error.message} Ricarica la pagina per riprovare.`));
  }
  if (shown !== name) {
    scrollTo(0, 0);
    if (shown) main.focus({ preventScroll: true });
  }
  shown = name;
}

addEventListener("hashchange", show);
addEventListener("scroll", hideTip, { passive: true });
show();
