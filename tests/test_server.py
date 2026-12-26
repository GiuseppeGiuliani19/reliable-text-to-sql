import sqlite3
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from reliable_sql.server import MAX_UPLOAD, create_app


class FakeEngine:
    settings = SimpleNamespace(thresholds=np.array([0.2, 0.6, 0.9]), starts={"0.1": 2})
    live = True

    def available(self):
        return self.live

    def __call__(self, path, question):
        return {"question": question, "sql": "select 1", "confidence": 0.95}


@pytest.fixture
def client(tmp_path):
    (tmp_path / "index.html").write_text("<h1>Reliable Text-to-SQL</h1>", "utf-8")
    with TestClient(create_app(FakeEngine(), site=tmp_path)) as client:
        yield client


@pytest.fixture
def key(client, shop):
    answer = client.post("/api/databases?name=negozio.sqlite", content=shop.read_bytes())
    assert answer.status_code == 200, answer.text
    return answer.json()["id"]


def test_upload_reads_the_schema(client, shop):
    found = client.post("/api/databases?name=negozio.sqlite", content=shop.read_bytes()).json()
    assert found["name"] == "negozio" and found["tables"] == 2 and "clienti(" in found["schema"]


@pytest.mark.parametrize(
    ("content", "status"),
    [
        (b"<script>alert(1)</script>", 415),
        (b"SQLite format 3\x00" + b"spazzatura" * 200, 422),
        (b"SQLite format 3\x00" + b"0" * MAX_UPLOAD, 413),
    ],
)
def test_upload_refuses_what_is_not_a_small_database(client, content, status):
    assert client.post("/api/databases", content=content).status_code == status


def test_names_never_become_paths(client, shop):
    answer = client.post("/api/databases?name=../../../evil.sqlite", content=shop.read_bytes())
    assert answer.json()["name"] == "evil"
    library = client.app.state.library
    assert all(path.parent == library.folder for path in library.paths.values())


def test_question_needs_a_known_database_and_a_gpu(client, key):
    body = {"question": "Quanti clienti ci sono?"}
    assert client.post(f"/api/databases/{key}/ask", json=body).json()["database"] == "negozio"
    assert client.post("/api/databases/nessuno/ask", json=body).status_code == 404
    assert client.post(f"/api/databases/{key}/ask", json={"question": "x" * 501}).status_code == 422
    client.app.state.engine.live = False
    try:
        assert client.post(f"/api/databases/{key}/ask", json=body).status_code == 503
    finally:
        del client.app.state.engine.live


def test_broken_databases_get_an_explanation(client, key, monkeypatch):
    def broken(self, path, question):
        raise sqlite3.OperationalError("no such module: x")

    monkeypatch.setattr(FakeEngine, "__call__", broken)
    answer = client.post(f"/api/databases/{key}/ask", json={"question": "Quanti sono?"})
    assert answer.status_code == 422 and "no such module" in answer.json()["detail"]


def test_guarantee_opens_after_enough_checked_answers(client, key):
    def guarantee():
        return client.post(f"/api/databases/{key}/guarantee", json={"alpha": 0.1}).json()

    assert guarantee() == {
        "certified": False, "threshold": 0.9, "checked": 0, "wrong": 0, "progress": 0.0,
    }  # fmt: skip

    def check(question, confidence=0.95, wrong=False):
        body = {"question": question, "confidence": confidence, "wrong": wrong}
        return client.post(f"/api/databases/{key}/check", json=body).json()

    check("Quanti ordini?", 0.3, wrong=True)
    assert guarantee()["checked"] == 0  # sotto la soglia di partenza non conta
    for text in ["Quanti clienti ci sono?", " quanti CLIENTI  ci sono"] * 20:
        last = check(text)
    assert last["repeated"] and guarantee()["checked"] == 1  # la stessa domanda conta una volta
    for i in range(40):
        check(f"Domanda {i}")
    final = guarantee()
    assert final["certified"] and final["threshold"] == 0.9 and final["progress"] == 1
    assert client.post(f"/api/databases/{key}/guarantee", json={"alpha": 0.5}).status_code == 422


def test_other_sites_cannot_talk_to_the_app(client, key):
    body = {"question": "Quanti clienti?", "confidence": 0.9, "wrong": False}
    url = f"/api/databases/{key}/check"
    assert client.post(url, json=body, headers={"origin": "https://male.it"}).status_code == 403
    assert client.post(url, json=body, headers={"origin": "http://testserver"}).status_code == 200
    assert client.get("/", headers={"host": "male.it"}).status_code == 400


def test_pages_carry_a_strict_policy(client):
    page = client.get("/")
    assert "Reliable Text-to-SQL" in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]
