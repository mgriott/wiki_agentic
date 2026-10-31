"""Chat por HTTP/SSE con el contenedor real (aceptación E6.4)."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage

from tests.fakes.docling_server import FakeDoclingState, ScriptedConversion, create_fake_docling
from tests.fakes.llm import ScriptedChatModel, call
from tests.fixtures import generators as gen
from wiki_agentica.adapters.inbound.http.app import create_http_app
from wiki_agentica.adapters.outbound.docling_serve.client import DoclingServeConverter
from wiki_agentica.application.ports import DocumentConverter
from wiki_agentica.bootstrap.container import Container
from wiki_agentica.bootstrap.settings import Settings

MD = f"## Resultados\n\n{gen.INFORME_P1}\n"


class _TestContainer(Container):
    model: BaseChatModel | None = None

    def docling_converter(self) -> DocumentConverter:
        one_page = {"texts": [], "pages": {"1": {"page_no": 1}}}
        state = FakeDoclingState(default=ScriptedConversion(MD, json_content=one_page))
        transport = httpx.ASGITransport(app=create_fake_docling(state))
        return DoclingServeConverter(
            "http://d.test", self.clock, poll_interval_s=0.01, transport=transport
        )

    def chat_model(self) -> BaseChatModel | None:
        return self.model


def _client(tmp_path: Path, model: BaseChatModel | None) -> Iterator[TestClient]:
    container = _TestContainer(Settings(data_dir=tmp_path / "data"))
    container.model = model
    container.prepare_storage()
    with TestClient(create_http_app(lambda: [], container.http_context)) as client:
        yield client


def _publish(client: TestClient, tmp_path: Path) -> None:
    pdf = gen.make_pdf(tmp_path / "informe.pdf", (gen.INFORME_P1,))
    with pdf.open("rb") as handle:
        job = client.post(
            "/api/v1/workspaces/default/documents",
            files={"file": ("informe.pdf", handle, "application/pdf")},
        ).json()
    deadline = time.monotonic() + 10
    while client.get(f"/api/v1/jobs/{job['job_id']}").json()["state"] != "PUBLISHED":
        assert time.monotonic() < deadline
        time.sleep(0.02)


def _sse(client: TestClient, body: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    with client.stream("POST", "/api/v1/workspaces/default/chat", json=body) as resp:
        assert resp.status_code == 200
        name = ""
        for line in resp.iter_lines():
            if line.startswith("event: "):
                name = line[7:].strip()
            elif line.startswith("data: ") and name:
                events.append((name, json.loads(line[6:])))
    return events


@pytest.fixture
def scripted(tmp_path: Path) -> Iterator[TestClient]:
    model = ScriptedChatModel(
        script=[  # la 1.ª pregunta (corpus vacío) no llega al modelo
            call("search_knowledge", query="facturación"),
            AIMessage("Se facturaron 1250 millones [DOC-000001@v1#c0000]."),
        ]
    )
    yield from _client(tmp_path, model)


def test_chat_stream_with_citations_and_history(scripted: TestClient, tmp_path: Path) -> None:
    empty = _sse(scripted, {"message": "¿Hay algo?"})
    assert "No hay documentos publicados" in dict(empty)["final"]["answer"]
    _publish(scripted, tmp_path)
    events = _sse(scripted, {"message": "¿Cuánto se facturó?"})
    names = [n for n, _ in events]
    assert names[0] == "thread" and names[-1] == "final"
    assert "tool_call" in names and "tool_result" in names
    final = events[-1][1]
    assert final["citations"][0]["chunk_id"] == "DOC-000001@v1#c0000"
    assert final["citations"][0]["locator"]["kind"] == "pages"
    thread_id = events[0][1]["thread_id"]
    history = scripted.get(f"/api/v1/workspaces/default/chat/{thread_id}").json()
    assert [m["role"] for m in history["messages"]] == ["user", "assistant"]
    assert scripted.get("/api/v1/workspaces/default/chat/THR-NOPE").status_code == 404


def test_chat_without_llm(tmp_path: Path) -> None:
    for client in _client(tmp_path, None):
        _publish(client, tmp_path)
        final = dict(_sse(client, {"message": "margen operativo"}))["final"]
        assert "Modo sin LLM" in final["answer"]
        assert final["citations"]
        assert client.post("/api/v1/workspaces/nope/chat", json={"message": "x"}).status_code == 404
