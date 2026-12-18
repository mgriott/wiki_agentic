"""Proyectos, hilos, notas, políticas y chat de proyecto por HTTP (ADR-038/039/040)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from tests.e2e.test_chat_api import _client, _publish
from tests.fakes.llm import ScriptedChatModel, call

API = "/api/v1"
C0 = "DOC-000001@v1#c0000"


def _sse(client: TestClient, url: str, body: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    with client.stream("POST", url, json=body) as resp:
        assert resp.status_code == 200, resp.read()
        name = ""
        for line in resp.iter_lines():
            if line.startswith("event: "):
                name = line[7:].strip()
            elif line.startswith("data: ") and name:
                events.append((name, json.loads(line[6:])))
    return events


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    model = ScriptedChatModel(
        script=[
            call("search_knowledge", query="facturación"),
            AIMessage(f"Se facturaron 1250 millones [{C0}]."),
            AIMessage("Dato inventado [DOC-000009@v1#c0001]."),
            AIMessage("Dato inventado [DOC-000009@v1#c0001]."),
        ]
    )
    for c in _client(tmp_path, model):
        _publish(c, tmp_path)
        yield c


def _create(client: TestClient, **over: Any) -> dict[str, Any]:
    body = {
        "name": "Finanzas",
        "topic": "2024",
        "context": "Para el directorio",
        "doc_ids": ["DOC-000001"],
    }
    resp = client.post(f"{API}/workspaces/default/projects", json=body | over)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_project_crud_and_validation(client: TestClient) -> None:
    project = _create(client)
    assert project["doc_ids"] == ["DOC-000001"] and project["id"].startswith("PRJ-")
    base = f"{API}/workspaces/default/projects"
    assert client.get(base).json()[0]["id"] == project["id"]
    patched = client.patch(f"{base}/{project['id']}", json={"context": "Nuevo contexto"}).json()
    assert patched["context"] == "Nuevo contexto" and patched["name"] == "Finanzas"
    assert client.post(base, json={"name": "", "doc_ids": ["DOC-000001"]}).status_code == 422
    assert client.post(base, json={"name": "x", "doc_ids": []}).status_code == 422
    assert client.post(base, json={"name": "x", "doc_ids": ["DOC-000099"]}).status_code == 422
    assert client.get(f"{base}/PRJ-NOPE").status_code == 404
    assert client.get(f"{API}/workspaces/nada/projects").status_code == 404
    assert client.delete(f"{base}/{project['id']}").status_code == 204
    assert client.get(base).json() == []


def test_project_chat_saves_a_reopenable_thread(client: TestClient) -> None:
    pid = _create(client)["id"]
    url = f"{API}/workspaces/default/projects/{pid}"
    events = _sse(client, f"{url}/chat", {"message": "¿Cuánto se facturó?"})
    names = [n for n, _ in events]
    assert names[0] == "thread" and names[-1] == "final"
    thread_id = events[0][1]["thread_id"]
    assert events[-1][1]["citations"][0]["chunk_id"] == C0

    threads = client.get(f"{url}/threads").json()
    assert [t["thread_id"] for t in threads] == [thread_id]
    assert threads[0]["title"] == "¿Cuánto se facturó?"
    detail = client.get(f"{url}/threads/{thread_id}").json()
    assert detail["turns"][0]["answer"].startswith("Se facturaron")
    assert detail["turns"][0]["citations"][0]["chunk_id"] == C0  # citas clicables al reabrir

    renamed = client.patch(f"{url}/threads/{thread_id}", json={"title": "Mi hilo"}).json()
    assert renamed["title"] == "Mi hilo"
    assert client.patch(f"{url}/threads/{thread_id}", json={"title": " "}).status_code == 422
    assert client.delete(f"{url}/threads/{thread_id}").status_code == 204
    assert client.get(f"{url}/threads/{thread_id}").status_code == 404


def test_threads_cannot_cross_projects_or_leak_from_loose_chat(client: TestClient) -> None:
    a, b = _create(client)["id"], _create(client, name="Otro")["id"]
    thread_id = _sse(client, f"{API}/workspaces/default/projects/{a}/chat", {"message": "uno"})[0][
        1
    ]["thread_id"]
    resp = client.post(
        f"{API}/workspaces/default/projects/{b}/chat", json={"message": "x", "thread_id": thread_id}
    )
    assert resp.status_code == 409
    loose = _sse(client, f"{API}/workspaces/default/chat", {"message": "suelto"})[0][1]["thread_id"]
    resp = client.post(
        f"{API}/workspaces/default/projects/{a}/chat", json={"message": "x", "thread_id": loose}
    )
    assert resp.status_code == 409


def test_notes_roundtrip(client: TestClient) -> None:
    pid = _create(client)["id"]
    url = f"{API}/workspaces/default/projects/{pid}/notes"
    note = client.post(url, json={"text": "prefiere tablas", "source_thread": "THR-1"})
    assert note.status_code == 201 and note.json()["source_thread"] == "THR-1"
    assert client.post(url, json={"text": "  "}).status_code == 422
    assert [n["text"] for n in client.get(url).json()] == ["prefiere tablas"]
    assert client.delete(f"{url}/{note.json()['id']}").status_code == 204
    assert client.delete(f"{url}/NOT-NOPE").status_code == 404


def test_policies_fixed_rules_and_guardrail_switch(client: TestClient) -> None:
    fixed = client.get(f"{API}/policies/fixed").json()
    assert "only-wiki" in [r["id"] for r in fixed] and all(r["enforcement"] for r in fixed)
    pid = _create(client)["id"]
    g = client.post(f"{API}/policies", json={"title": "Tono", "text": "formal"}).json()
    p = client.post(
        f"{API}/policies",
        json={"scope": "project", "project_id": pid, "title": "Formato", "text": "listas"},
    ).json()
    assert [x["id"] for x in client.get(f"{API}/policies").json()] == [g["id"]]
    assert [
        x["id"] for x in client.get(f"{API}/policies?scope=project&project_id={pid}").json()
    ] == [p["id"]]
    assert client.get(f"{API}/policies?scope=project").status_code == 422
    assert client.post(f"{API}/policies", json={"title": "", "text": "x"}).status_code == 422
    off = client.patch(f"{API}/policies/{g['id']}", json={"enabled": False}).json()
    assert off["enabled"] is False and off["title"] == "Tono"
    assert client.delete(f"{API}/policies/{g['id']}").status_code == 204
    assert client.patch(f"{API}/policies/POL-NOPE", json={"enabled": True}).status_code == 404

    assert client.get(f"{API}/settings/guardrails").json() == {"strict_citations": True}
    assert client.put(f"{API}/settings/guardrails", json={"strict_citations": False}).json() == {
        "strict_citations": False
    }


def test_strict_guardrail_over_http(client: TestClient) -> None:
    pid = _create(client)["id"]
    url = f"{API}/workspaces/default/projects/{pid}/chat"
    _sse(client, url, {"message": "primera"})  # consume la respuesta válida del guion
    final = _sse(client, url, {"message": "segunda"})[-1][1]
    assert final["answer"].startswith("EVIDENCIA INSUFICIENTE")
    assert any("guardarraíl" in w for w in final["warnings"])


def test_deleting_a_project_removes_its_threads(client: TestClient) -> None:
    pid = _create(client)["id"]
    thread_id = _sse(client, f"{API}/workspaces/default/projects/{pid}/chat", {"message": "a"})[0][
        1
    ]["thread_id"]
    assert client.delete(f"{API}/workspaces/default/projects/{pid}").status_code == 204
    assert client.get(f"{API}/workspaces/default/chat/{thread_id}").status_code == 404  # sin estado
