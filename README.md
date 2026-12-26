# Reliable Text-to-SQL

**Un LLM che traduce domande in SQL e sa quando tacere.**

Fai una domanda su un database, il sistema scrive la query e ti dà la risposta. Il problema è che un
LLM sbaglia in silenzio: la query funziona, il numero arriva, ma risponde a un'altra domanda. Qui il
sistema risponde solo se l'errore è sotto un massimo che scegli tu. Altrimenti si astiene.

La domanda di tesi: **un modello da 4 miliardi di parametri, su un portatile con 4 GB di memoria
video, può rispondere su un database mai visto con un errore massimo garantito? Quanto costa in
risposte non date?**

![La mappa: ogni segno è una domanda, giusta, sbagliata o senza risposta](docs/mappa.png)

## Risultati

Il modello risponde bene al 71,1% delle 3.181 domande di prova, su 60 database mai visti. Un controllo
più semplice direbbe 79,0%: la differenza sono risposte giuste solo per caso.

Con la soglia calibrata su tutti e 60 i database e un errore massimo del 15%, il sistema risponde al
50,6% delle domande e ne sbaglia il 9,3%, in media per database.

| Domanda | Ipotesi scritta prima | Esito |
|---|---|---|
| Cosa aiuta il modello? | Il voto tra tentativi, più degli esempi simili | **Non dimostrata.** Aiuta vedere valori del database: +5,4 punti |
| Quali indizi rivelano gli errori? | L'accordo su dati alterati batte la probabilità dei token | **Confermata**, ma il numero di condizioni della query fa meglio |
| La garanzia per domanda regge su database nuovi? | No; per database sì, ma risponde meno | **Confermata** |
| Quante risposte controllare sul proprio database? | Poche decine | **Confermata**: 22, ma per trovarle servono circa 200 domande |
| E con database più difficili o in italiano? | La garanzia non si trasferisce e il sistema tace di più | **Confermata**, ma tace di più solo con soglie severe |

Quanto spesso ogni garanzia rompe la promessa, con un errore massimo del 15%. Il limite è il 10%:

| Garanzia | Promessa mancata | Risposte date | Non risponde mai |
|---|---:|---:|---:|
| Nessuna | 48,4% | 69,4% | 0,0% |
| Per domanda | 14,1% | 63,9% | 0,0% |
| Per database | 0,0% | 27,3% | 3,6% |

Fuori casa, le stesse soglie:

| Dove | Errore vero | Sbagliate | Risposte date | Risposte date su Spider |
|---|---:|---:|---:|---:|
| BIRD, massimo 10% | – | 0 su 0 | 0,0% | 12,6% |
| BIRD, massimo 15% | 100,0% | 1 su 1 | 0,2% | 50,6% |
| BIRD, massimo 20% | 100,0% | 2 su 2 | 0,5% | 68,0% |
| BIRD, massimo 25% | 79,3% | 20 su 27 | 6,7% | 84,2% |
| BIRD, massimo 30% | 93,2% | 329 su 352 | 70,9% | 98,6% |
| Termite, massimo 10% | – | 0 su 0 | 0,0% | 12,6% |
| Termite, massimo 15% | 17,3% | 6 su 34 | 19,1% | 50,6% |
| Termite, massimo 20% | 18,0% | 12 su 56 | 30,4% | 68,0% |
| Termite, massimo 25% | 32,5% | 28 su 98 | 55,8% | 84,2% |
| Termite, massimo 30% | 46,1% | 79 su 175 | 97,6% | 98,6% |

I verdetti seguono regole scritte prima di vedere i risultati ([specifica](docs/specifica.md)), tranne
il primo, che era già misurato.
Spiegazioni e intervalli sono nella pagina Risultati dell'app.

## Come funziona

1. **Legge il database:** tabelle, colonne, chiavi ed esempi di valori.
2. **Scrive nove tentativi:** uno deterministico e otto casuali.
3. **Li esegue in sola lettura** e li mette ai voti. Due query votano insieme se danno lo stesso
   risultato anche su dieci copie del database con i dati cambiati.
4. **Misura la fiducia** con pochi indizi leggibili: accordo tra i tentativi, sicurezza del modello
   mentre scrive, una rilettura della query, la forma della query.
5. **Decide:** risponde solo sopra la soglia garantita.

### La garanzia

Le garanzie più usate trattano ogni domanda come indipendente. Ma le domande sullo stesso database si
somigliano: se il modello fraintende una colonna, sbaglia tutte quelle che la usano. Chi porta un
database nuovo rischia più di quanto gli è stato promesso.

Qui l'unità è il **database**: per ognuno si calcola la quota di risposte sbagliate, e un test
statistico controlla che la media resti sotto il massimo scelto. Per il *tuo* database c'è una
garanzia a parte, che si costruisce mentre controlli le risposte e vale in qualunque momento ti fermi.

### Quando una risposta è giusta

Confrontare il risultato con quello di riferimento non basta: una query sbagliata può dare il numero
giusto per caso. Il **giudice severo** confronta le due query anche su 20 versioni alterate del
database. Per sapere se funziona gli sono state date query sbagliate apposta:

| Query data al giudice | Prove | Accettata dal confronto semplice | Accettata dal giudice severo |
|---|---:|---:|---:|
| Query giusta scritta in altro modo | 1171 | 99,9% | 99,9% |
| Funzione scambiata | 146 | 15,1% | 7,5% |
| Condizione persa | 536 | 11,6% | 1,5% |
| Ordine invertito | 277 | 4,3% | 1,8% |
| Confronto invertito | 521 | 5,2% | 1,0% |
| Maggiore invece di maggiore o uguale | 225 | 54,2% | 14,7% |
| E scambiato con o | 89 | 18,0% | 3,4% |
| Filtro sui gruppi perso | 92 | 14,1% | 6,5% |

La prima riga deve essere vicina al 100%, le altre vicine allo zero.

## Provarlo

Serve Python 3.12 o successivo. Per prima cosa scarica il progetto:

```
git clone https://github.com/GiuseppeGiuliani19/reliable-text-to-sql
cd reliable-text-to-sql
```

L'app con tutti i risultati si apre in qualunque browser, senza scheda video e senza installare altro.
Dopo questo comando vai su <http://localhost:8000>:

```
python -m http.server 8000 --directory app
```

Per le domande dal vivo sul proprio database serve una scheda NVIDIA con almeno 4 GB:

```
python -m venv .venv
.venv\Scripts\activate
pip install torch --index-url https://download.pytorch.org/whl/cu132
pip install -e ".[app]"
python -m reliable_sql.server --open
```

Dopo la prima volta basta un doppio clic su `Avvia Reliable Text-to-SQL.cmd`. La prima domanda scarica il
modello (circa 8 GB) e gli esempi di Spider (circa 500 MB). Al modello servono circa 3,6 GB liberi
nella scheda video: chiudi i giochi e le altre app che la usano.

L'app ascolta solo su questo computer. I database caricati si aprono in sola lettura e spariscono
alla chiusura.

## Rifare gli esperimenti

Servono circa sei ore su una RTX 3050 da 4 GB. Spider si scarica da solo. Le altre due prove no:

- **BIRD Mini-Dev:** le domande da [Hugging Face](https://huggingface.co/datasets/birdsql/bird_mini_dev)
  in `data/bird/data/`; i database da
  [questo archivio](https://bird-bench.oss-cn-beijing.aliyuncs.com/minidev.zip) in
  `data/bird/databases/`.
- **Termite:** `Termite.zip` da [GitHub](https://github.com/nexus126/CALAMITA_Text-to-SQL), da aprire
  in `data/termite/extracted/` con la password scritta nel suo README. Gli autori lo cifrano perché
  non finisca nei dati di addestramento: non ripubblicarlo in chiaro.

```
python -m reliable_sql.study judge
python -m reliable_sql.study tuning
python -m reliable_sql.study choose
python -m reliable_sql.study generate
python -m reliable_sql.study evaluate
python -m reliable_sql.study second-look
python -m reliable_sql.study report
```

Ogni passo riprende da dove era rimasto. I test: `pip install -e ".[app,dev]"` e poi `pytest`.

## Com'è fatto

| Dove | Cosa |
|---|---|
| [docs/specifica.md](docs/specifica.md) | Domande, ipotesi e regole, scritte prima dei risultati |
| [src/reliable_sql/llm.py](src/reliable_sql/llm.py) | Il modello: legge la domanda una volta e scrive nove tentativi insieme |
| [src/reliable_sql/sandbox.py](src/reliable_sql/sandbox.py) | Esecuzione delle query senza fidarsene |
| [src/reliable_sql/instances.py](src/reliable_sql/instances.py) | Le copie del database con i dati cambiati |
| [src/reliable_sql/guarantees.py](src/reliable_sql/guarantees.py) | Le garanzie a confronto |
| [src/reliable_sql/analysis.py](src/reliable_sql/analysis.py) | Le risposte alle cinque domande |
| [results/](results/) | Tutti i numeri |
| [app/](app/) | L'app: HTML, CSS e JavaScript senza framework |

## Limiti

- Spider è pubblico dal 2018 e il modello può averne visto una parte. Su Termite, più recente e in italiano, le risposte giuste scendono dal 71% al 53%: quanto dipenda dalla lingua e quanto dalla memoria, qui non si può dire.
- La garanzia vale in media su database simili a quelli di Spider, che sono piccoli e ordinati. Non dice nulla su un singolo database, e fuori da lì non regge.
- C'è un solo modello, piccolo. Con uno più grande cambierebbero le risposte giuste e forse anche gli indizi migliori.
- Anche il giudice severo sbaglia: se una query scambia "maggiore" con "maggiore o uguale", la accetta ancora nel 15% dei casi.
- Le prove sulle garanzie pescano sempre dagli stessi 60 database: dicono cosa succede in quella popolazione, non in tutte.
- Le query più lunghe di 200 token vengono troncate. Su BIRD succede al 7% dei tentativi.
- Il ricontrollo della quarta domanda e i confronti con la probabilità dell'intera query e il numero di condizioni sono stati aggiunti dopo aver visto i risultati.

## Fonti

- Modello: [Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507). Embedding:
  [bge-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5).
- Dati: [Spider](https://yale-lily.github.io/spider) (CC BY-SA 4.0),
  [BIRD Mini-Dev](https://huggingface.co/datasets/birdsql/bird_mini_dev) (CC BY-SA 4.0),
  [Termite](https://github.com/nexus126/CALAMITA_Text-to-SQL) (GPL-3.0). I file in `app/data/`
  contengono domande, query e valori di Spider, con le risposte del modello aggiunte: restano sotto
  [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.it).
- Lavori vicini: [Know When to Abstain](https://arxiv.org/abs/2611.31190),
  [Certified Against Which Oracle?](https://arxiv.org/abs/2609.25938),
  [What Predicts Correctness](https://arxiv.org/abs/2607.06799).
- Test con scommesse: Waudby-Smith e Ramdas,
  [Estimating means of bounded random variables by betting](https://arxiv.org/abs/2010.09686).
- Font: [Overpass](https://overpassfont.org/) ([SIL Open Font License](app/fonts/OFL.txt)).
