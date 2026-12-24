// L'errore massimo scelto vale in tutta l'app e resta anche dopo aver ricaricato la pagina.
const KEY = "errore-massimo";
let percent = Number(sessionStorage.getItem(KEY)) || 20;

export const chosenPercent = () => percent;
export function choosePercent(value) {
  percent = value;
  sessionStorage.setItem(KEY, value);
}

export const threshold = (overview) => overview.certificates[percent].threshold;

// [id, confidenza, giusta per il giudice severo, giusta per quello semplice]
export function outcome([, confidence, right], limit) {
  if (limit !== null && confidence >= limit) return right ? "right" : "wrong";
  return "silent";
}
