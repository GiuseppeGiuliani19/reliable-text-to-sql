# Reliable Text-to-SQL: un LLM per SQL che sa quando tacere

Specifica scritta il 23 dicembre 2026, prima di generare o guardare qualunque risultato sulle
domande di prova. Le modifiche successive vanno nella sezione "Deviazioni", con data e motivo.

## Il problema

Un LLM che traduce domande in SQL sbaglia quasi sempre **in silenzio**: la query funziona, il numero
arriva, ma risponde a un'altra domanda. Chi non sa leggere l'SQL non può accorgersene.

La soluzione studiata nel 2026 è l'astensione: il sistema risponde solo se la sua confidenza supera
una soglia, scelta su domande di calibrazione in modo da garantire un errore massimo. Però:

- [Know When to Abstain](https://arxiv.org/abs/2611.31190) garantisce l'errore quando le nuove
  domande sono simili a quelle di calibrazione, e avverte che su altri database la garanzia non vale;
- [Certified Against Which Oracle?](https://arxiv.org/abs/2609.25938) prova anche a separare i
  database, ma precisa che è una prova empirica e non un certificato, e mostra che le etichette
  prese da un solo database piccolo sono troppo generose;
- [What Predicts Correctness](https://arxiv.org/abs/2607.06799) trova che i verificatori addestrati
  peggiorano su schemi mai visti.

Chi usa un sistema così, però, lo collega al **proprio** database, che è nuovo per definizione.

## Domanda di tesi

**Un LLM da 4 miliardi di parametri, su un portatile con 4 GB di memoria video, può rispondere su un
database mai visto con un errore massimo garantito? Quanto costa in risposte non date?**

| | Domanda | Ipotesi |
|---|---|---|
| D1 | Cosa migliora il modello: esempi recuperati, valori del database, voto tra più tentativi? | Il voto tra i risultati aiuta più degli esempi |
| D2 | Quali segnali prevedono l'errore? | L'accordo su più versioni dei dati batte la probabilità dei token |
| D3 | Una garanzia calcolata per domanda regge su database nuovi? | No: supera l'errore promesso più spesso del consentito. Una calcolata per database regge, ma risponde meno |
| D4 | Quante risposte bisogna controllare a mano sul proprio database prima di fidarsi? | Poche decine |
| D5 | Cosa succede con database più difficili (BIRD) e domande in italiano (Termite)? | La garanzia non si trasferisce e il sistema deve accorgersene |

## Dati

| Ruolo | Fonte | Uso |
|---|---|---|
| Esempi e stima della confidenza | Spider, train (database "spider", senza `formula_1`) | mai per giudicare |
| Scelta della configurazione | 40 database di train, tenuti fuori dalla stima | solo D1 |
| **Arena** | Spider, validazione + test: 60 database, 3.181 domande | D2, D3, D4 |
| Spostamento 1 | BIRD Mini-Dev, versione 2026: 11 database, 500 domande | D5 |
| Spostamento 2 | Termite: 10 database, domande in italiano | D5 |

Nessun database compare in due ruoli.

## Sistema

1. **Schema:** tabelle, colonne, chiavi ed esempi di valori, letti dal database.
2. **Retrieval:** domande simili già risolte su altri database, e valori del database citati nella
   domanda.
3. **Generazione:** una risposta deterministica e più tentativi casuali.
4. **Esecuzione** in sola lettura, con limiti di tempo, righe e memoria.
5. **Voto:** i tentativi si raggruppano per risultato, non per testo.
6. **Confidenza:** segnali combinati da una regressione logistica stimata solo su train.
7. **Decisione:** risponde se la confidenza supera la soglia garantita, altrimenti si astiene.

## Quando una risposta è giusta

- **Giudice semplice:** stesso risultato della query di riferimento sul database distribuito.
- **Giudice severo (principale):** stesso risultato anche su versioni alterate dello stesso
  database, che rispettano chiavi e collegamenti. Una query giusta per caso qui viene scoperta.

Si riportano sempre entrambi. Anche il giudice severo può sbagliare, in tutte e due le direzioni.

## Garanzie confrontate

`n` database di calibrazione; il rischio è l'errore **tra le risposte date**; `alfa` l'errore massimo,
`delta` la probabilità che la garanzia fallisca.

- **G0, nessuna:** la soglia che sui dati di calibrazione rispetta `alfa`.
- **G1, per domanda:** test binomiale su tutte le domande insieme, come se fossero indipendenti.
- **G2, per database:** l'unità è il database. Test con scommesse (capitale di Waudby-Smith e Ramdas)
  sulle medie di ogni database.
- **G3, per il tuo database:** sequenziale, valida a ogni passo, sulle risposte che l'utente conferma
  o corregge.

## Verifica della garanzia

I 60 database dell'arena fanno da popolazione, di cui l'errore vero è noto. Si estraggono 2.000 volte
`n` database con reinserimento, si calibra e si controlla quante volte l'errore vero supera `alfa`.
Una garanzia è valida se succede in non più di `delta` dei casi, a meno dell'errore di simulazione.
La stessa prova si ripete su dati simulati, dove la risposta giusta si conosce per costruzione.

Valori principali, fissati ora: `alfa` = 0,10 e 0,15, `delta` = 0,10, `n` = 40.
Curve: `alfa` da 0,05 a 0,30, `n` da 10 a 60.

## Regole

- La configurazione si sceglie solo sui 40 database di train dedicati, prima di toccare l'arena.
- Ogni differenza ha un intervallo al 95% ottenuto ricampionando i **database**, non le domande.
- Se un'ipotesi risulta falsa si scrive che è falsa.
- Limite noto in partenza: Spider è pubblico da anni e il modello può averne visto una parte.

## Quando un'ipotesi è confermata

Regole scritte il 24 dicembre 2026 alle 2 di notte, quando le risposte dell'arena, di BIRD e di
Termite non erano ancora state generate. D1 era già misurata: per lei vale il testo dell'ipotesi.

- **D2:** confermata se l'AUROC dell'accordo sui dati alterati supera quella della probabilità dei
  token con tutto l'intervallo al 95% sopra lo zero; smentita se è tutto sotto; altrimenti i due
  segnali non si distinguono.
- **D3:** confermata se, per `alfa` 0,10 o 0,15, G1 viene meno in più di `delta` delle prove; se G2
  non lo fa in nessuno dei due casi; e se G2 dà meno risposte di G1. Si tollera l'errore di
  simulazione: due errori standard su 2.000 prove, cioè 1,3 punti.
- **D4:** confermata se, per `alfa` 0,15, almeno metà dei database ottiene la garanzia e la mediana
  delle risposte controllate non supera 50.
- **D5:** ha due parti. *Non si trasferisce*: con le soglie dell'arena per `alfa` 0,10 e 0,15, o con
  la più bassa disponibile se mancano entrambe, l'errore supera `alfa` sia su BIRD sia su Termite.
  *Se ne accorge*: con le stesse soglie il sistema risponde a meno della metà delle domande rispetto
  all'arena. Se ne vale una sola, l'ipotesi è vera a metà.

## App

Serve a vedere tutto: una domanda seguita passo per passo, il cursore dell'errore massimo con le sue
conseguenze, le garanzie che reggono e quelle che non reggono, e ogni domanda dell'arena con la
risposta giusta accanto. La parte con i risultati deve funzionare anche senza GPU.

## Deviazioni

Tutte del 24 dicembre 2026, decise prima di generare le risposte dell'arena. Fanno eccezione le ultime
cinque: due riguardano solo l'esecuzione, tre sono successive ai risultati e non cambiano i verdetti.

- **Rischio, definizione esatta.** Per ogni database che riceve almeno una risposta si calcola la
  quota di risposte sbagliate; il rischio è la media di queste quote. La prima versione divideva per
  tutte le domande, anche quelle senza risposta: non rilevava mai nulla e taceva sempre.
- **Giudice severo rinforzato.** Le versioni alterate per giudicare sono 20 invece di 10 e
  contengono anche i valori citati dalle query di riferimento, e quelli subito prima e dopo. Senza,
  uno scambio tra "maggiore" e "maggiore o uguale" passava quasi una volta su due. Il voto del
  sistema usa versioni separate, che non sanno nulla dei riferimenti.
- **Chiavi rilanciate.** Nelle versioni alterate una parte dei collegamenti punta a righe diverse,
  sempre esistenti: altrimenti alcune unioni sbagliate non cambiavano risultato.
- **Scelta della configurazione.** Vince quella con più risposte giuste dopo il voto, secondo il
  giudice severo. "Esempi a caso" è solo un termine di confronto e non si può scegliere.
- **Database vuoto.** `music_2` (train) non ha righe: ogni query sembrerebbe giusta. Escluso.
- **BIRD:** 499 domande su 500. La query di riferimento della numero 40 supera il tempo massimo.
- **Termite:** 180 domande su 202. Le altre usano funzioni di MySQL che SQLite non ha o hanno
  riferimenti che non funzionano. I database sono stati convertiti da MySQL.
- **Schemi molto larghi.** Oltre 100 colonne gli esempi di valori si tolgono, perché non entrano in
  memoria. Riguarda alcuni database di BIRD.
- **Copie dei database.** Alle 2:20, con la generazione dell'arena appena iniziata, è stata corretta
  la copia dei database con colonne calcolate, che falliva. Sugli 81 database degli esperimenti le
  copie sono identiche a prima.
- **Riavvio.** Alla stessa ora la generazione è stata interrotta dopo 48 domande dell'arena e ripresa
  da lì, perché parte del modello era uscita dalla memoria video. I tentativi del blocco interrotto
  non erano stati salvati né guardati.
- **D4 ricontrollata, dopo i risultati.** La prova prevista prende per vero l'errore osservato in ogni
  database. Ma sopra la soglia di partenza metà dei database ha 5 risposte o meno: se sono tutte
  giuste, ripescarle porta sempre alla garanzia. Il ricontrollo stima come varia l'errore tra i
  database (beta-binomiale) e ripete la prova su database estratti da quella stima. Il verdetto resta
  quello della regola. Si riporta anche quante domande servono per trovare le risposte da controllare,
  un costo che la regola non contava.
- **D2, confronti in più, dopo i risultati.** La regola confronta l'accordo con la probabilità media
  dei token. Si riportano anche la probabilità dell'intera query e il numero di condizioni e di
  tabelle, che da soli fanno uguale o meglio.
- **D5, tutte le soglie, dopo i risultati.** Con `alfa` 0,10 e 0,15 le risposte fuori casa sono
  pochissime (su BIRD 0 e 1). Si riportano anche le soglie più larghe e il numero di risposte.
