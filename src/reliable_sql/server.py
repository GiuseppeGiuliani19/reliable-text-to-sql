"""L'app, sul proprio computer. I risultati si vedono sempre; le domande dal vivo vogliono una GPU.

    python -m reliable_sql.server

Ascolta solo su questo computer. I database caricati si aprono in sola lettura, stanno in una
cartella temporanea e spariscono alla chiusura.
"""

import argparse
import math
import os
import sqlite3
import tempfile
import threading
import uuid
import webbrowser
from contextlib import asynccontextmanager, closing
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .guarantees import OwnDatabase
from .live import MAX_QUESTION_CHARACTERS, Answerer, Settings
from .sandbox import connect
from .schema import describe, read_schema

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "app"
RESULTS = ROOT / "results"
MAX_UPLOAD = 50_000_000
MAX_DATABASES = 20
MAX_TABLES, MAX_COLUMNS = 60, 400
SQLITE_HEADER = b"SQLite format 3\x00"
DELTA = 0.10


class Ask(BaseModel):
    question: str = Field(min_length=3, max_length=MAX_QUESTION_CHARACTERS)


class Check(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARACTERS)
    confidence: float = Field(ge=0, le=1)
    wrong: bool


class Guarantee(BaseModel):
    alpha: float


class Library:
    """I database caricati e ciò che l'utente ha controllato su ognuno."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.paths: dict[str, Path] = {}
        self.names: dict[str, str] = {}
        # Per ogni database, le domande controllate: la stessa domanda conta una volta sola.
        self.checked: dict[str, dict[str, tuple[float, bool]]] = {}

    def add(self, name: str, content: bytes) -> str:
        if not content.startswith(SQLITE_HEADER):
            raise HTTPException(415, "Non è un database SQLite. Serve un file .sqlite o .db.")
        if len(self.paths) >= MAX_DATABASES:
            raise HTTPException(409, "Troppi database aperti: riavvia l'app per liberarli.")
        key = uuid.uuid4().hex
        path = self.folder / f"{key}.sqlite"
        path.write_bytes(content)
        try:
            with closing(connect(path)) as connection:
                connection.execute("select count(*) from sqlite_master").fetchone()
            tables = read_schema(path).tables
        except sqlite3.Error as error:
            path.unlink()
            raise HTTPException(422, "Il file è danneggiato o cifrato.") from error
        n_columns = sum(len(table.columns) for table in tables)
        if not tables or len(tables) > MAX_TABLES or n_columns > MAX_COLUMNS:
            path.unlink()
            raise HTTPException(
                422, f"Servono da 1 a {MAX_TABLES} tabelle e al massimo {MAX_COLUMNS} colonne."
            )
        self.paths[key], self.checked[key] = path, {}
        self.names[key] = Path(name).stem[:60] or "database"
        return key

    def __getitem__(self, key: str) -> Path:
        if key not in self.paths:
            raise HTTPException(404, "Database non trovato: caricalo di nuovo.")
        return self.paths[key]


class Engine:
    """Il modello si carica alla prima domanda e lavora su una domanda alla volta."""

    def __init__(self, settings: Settings, altered: Path):
        self.settings, self.altered = settings, altered
        self.lock, self.answerer = threading.Lock(), None

    @staticmethod
    def available() -> bool:
        import torch

        return torch.cuda.is_available()

    def __call__(self, path: Path, question: str) -> dict:
        import torch

        with self.lock:
            try:
                self.answerer = self.answerer or Answerer(self.settings, self.altered)
                return self.answerer(path, question)
            except torch.OutOfMemoryError as error:
                torch.cuda.empty_cache()
                raise HTTPException(
                    507,
                    "La memoria della scheda video non basta. Chiudi altri programmi o riprova.",
                ) from error


def create_app(engine: Engine | None = None, site: Path = SITE) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            app.state.library = Library(Path(folder))
            app.state.engine = engine or Engine(Settings.load(RESULTS), Path(folder) / "alterati")
            yield

    app = FastAPI(title="Reliable Text-to-SQL", lifespan=lifespan, docs_url=None, redoc_url=None)
    # Solo questo computer: un sito malevolo aperto nel browser non può parlare con l'app.
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )

    @app.middleware("http")
    async def headers(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method != "GET" and origin and origin.split("://")[-1] != request.url.netloc:
            return JSONResponse({"detail": "Richiesta da un altro sito."}, 403)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/api/status")
    def status() -> dict:
        return {"live": app.state.engine.available()}

    @app.post("/api/databases")
    async def upload(request: Request, name: str = "database") -> dict:
        content = bytearray()
        async for part in request.stream():
            content += part
            if len(content) > MAX_UPLOAD:
                raise HTTPException(413, "Il file supera 50 MB.")
        library = app.state.library
        key = await run_in_threadpool(library.add, name, bytes(content))
        schema = read_schema(library[key])
        return {
            "id": key,
            "name": library.names[key],
            "tables": len(schema.tables),
            "schema": describe(schema),
        }

    @app.post("/api/databases/{key}/ask")
    def ask(key: str, body: Ask) -> dict:
        path = app.state.library[key]
        if not app.state.engine.available():
            raise HTTPException(503, "Per le domande dal vivo serve una GPU NVIDIA.")
        try:
            found = app.state.engine(path, body.question)
        except sqlite3.Error as error:
            raise HTTPException(422, f"Il database non si può copiare: {error}") from error
        return found | {"database": app.state.library.names[key]}

    @app.post("/api/databases/{key}/check")
    def check(key: str, body: Check) -> dict:
        app.state.library[key]
        checked = app.state.library.checked[key]
        question = " ".join(body.question.casefold().split()).rstrip(" ?")
        repeated = question in checked
        checked[question] = (body.confidence, body.wrong)
        return {"checked": len(checked), "repeated": repeated}

    @app.post("/api/databases/{key}/guarantee")
    def guarantee(key: str, body: Guarantee) -> dict:
        """La soglia del proprio database con le risposte controllate finora."""
        app.state.library[key]
        settings = app.state.engine.settings
        if str(body.alpha) not in settings.starts:
            raise HTTPException(422, "Errore massimo non previsto.")
        start = settings.starts[str(body.alpha)]
        threshold = float(settings.thresholds[start])
        checked = app.state.library.checked[key].values()
        useful = [wrong for confidence, wrong in checked if confidence >= threshold]
        # Una sola soglia: sotto di essa l'app tace, quindi nessuno ha controllato quelle risposte.
        own = OwnDatabase(np.array([threshold]), body.alpha, DELTA, start=0)
        for wrong in useful:
            own.add(1.0, wrong)
        progress = float(own.log_capital()[0] / math.log(1 / DELTA))
        return {
            "certified": own.threshold is not None,
            "threshold": threshold,
            "checked": len(useful),
            "wrong": sum(useful),
            "progress": min(1.0, max(0.0, progress)),
        }

    app.mount("/", StaticFiles(directory=site, html=True))
    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(
        description="Apre l'app Reliable Text-to-SQL su questo computer."
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="apre anche il browser")
    args = parser.parse_args()
    os.chdir(ROOT)  # gli esempi di Spider stanno in data/, da qualunque cartella si parta
    address = f"http://localhost:{args.port}"
    print(f"Reliable Text-to-SQL: {address}", flush=True)
    if args.open:
        threading.Timer(2, webbrowser.open, [address]).start()
    uvicorn.run(create_app(), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
