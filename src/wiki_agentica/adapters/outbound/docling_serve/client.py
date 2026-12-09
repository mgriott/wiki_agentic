"""Cliente de Docling Serve (ADR-004): API asíncrona con *polling*, *fallback* síncrono.

Verificado contra el OpenAPI de docling-serve 1.37.0:
``POST /v1/convert/file/async`` → ``task_id``; ``GET /v1/status/poll/{id}?wait=s``;
``GET /v1/result/{id}`` → ``ConvertDocumentResponse`` | ``TaskFailureResult`` | zip.

No reintenta por sí mismo: clasifica los errores como transitorios o no y el nodo ``convert``
del grafo aplica la ``RetryPolicy`` (§11.3).
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from wiki_agentica.adapters.outbound.formats.signature_detector import MIME
from wiki_agentica.application.ports.conversion import (
    ConversionError,
    ConversionOptions,
    ConversionResult,
)
from wiki_agentica.application.ports.system import Clock
from wiki_agentica.domain.states import SourceFormat

ASYNC_ENDPOINT = "/v1/convert/file/async"
SYNC_ENDPOINT = "/v1/convert/file"
_TERMINAL = {"success", "partial_success", "failure", "skipped"}
_TRANSIENT_STATUS = {408, 425, 429, 500, 502, 503, 504}


def options_to_form(options: ConversionOptions) -> list[tuple[str, str]]:
    """Campos multipart. Las listas se envían como campos repetidos."""
    form: list[tuple[str, str]] = [("to_formats", fmt) for fmt in options.to_formats]
    form += [
        ("do_ocr", str(options.do_ocr).lower()),
        ("force_ocr", str(options.force_ocr).lower()),
        ("table_mode", options.table_mode),
        ("image_export_mode", options.image_export_mode),
        ("do_pdf_heading_hierarchy", str(options.do_pdf_heading_hierarchy).lower()),
        ("abort_on_error", "false"),
    ]
    if options.page_break_placeholder:
        form.append(("md_page_break_placeholder", options.page_break_placeholder))
    form += [("ocr_lang", lang) for lang in options.ocr_lang]
    for key, value in options.extra.items():
        values = value if isinstance(value, list | tuple) else [value]
        form += [(key, str(v).lower() if isinstance(v, bool) else str(v)) for v in values]
    return form


class DoclingServeConverter:
    """Implementa ``DocumentConverter``."""

    def __init__(
        self,
        base_url: str,
        clock: Clock,
        *,
        api_key: str | None = None,
        timeout_s: float = 600.0,
        poll_interval_s: float = 2.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.clock = clock
        self.timeout_s = timeout_s
        self.poll_interval_s = poll_interval_s
        self._headers = {"X-Api-Key": api_key} if api_key else {}
        self._transport = transport
        self._server_version: str | None = None

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url,
            headers=self._headers,
            timeout=httpx.Timeout(60.0, connect=10.0),
            transport=self._transport,
        )

    async def convert(
        self, path: Path, *, source_format: SourceFormat, options: ConversionOptions
    ) -> ConversionResult:
        async with self._client() as client:
            version = await self._version(client)
            form = options_to_form(options)
            submitted_at = self.clock.now()
            try:
                payload, endpoint, task_id = await self._run_async(
                    client, path, source_format, form
                )
            except _AsyncUnavailableError:
                payload, endpoint, task_id = await self._run_sync(client, path, source_format, form)
            converted_at = self.clock.now()
        return self._to_result(
            payload, endpoint, task_id, options, submitted_at, converted_at, version
        )

    # -------------------------------------------------------------- flujo async

    async def _run_async(
        self, client: httpx.AsyncClient, path: Path, fmt: SourceFormat, form: list[tuple[str, str]]
    ) -> tuple[dict[str, Any], str, str]:
        response = await self._post(client, ASYNC_ENDPOINT, path, fmt, form)
        if response.status_code in (404, 405):
            raise _AsyncUnavailableError
        task_id = str(_json(response)["task_id"])
        deadline = time.monotonic() + self.timeout_s
        while True:
            status = await self._get(
                client, f"/v1/status/poll/{task_id}", params={"wait": self.poll_interval_s}
            )
            body = _json(status)
            state = body.get("task_status")
            if state in _TERMINAL:
                break
            if time.monotonic() > deadline:
                # No es transitorio: reenviar el archivo lo pondría otra vez al final de la cola
                # (la tarea anterior sigue en el servidor) y triplicaría el trabajo de Docling.
                raise ConversionError(
                    f"Docling no terminó en {self.timeout_s:.0f} s (task {task_id}, {state}); "
                    "súbase WIKI_DOCLING_TIMEOUT_S o revise la carga del servidor",
                    transient=False,
                )
            await asyncio.sleep(self.poll_interval_s if not body.get("task_position") else 0.5)
        if state == "failure" and body.get("failure"):
            raise _failure_error(body["failure"], body.get("error_message"))
        result = await self._get(client, f"/v1/result/{task_id}")
        return _json(result), ASYNC_ENDPOINT, task_id

    async def _run_sync(
        self, client: httpx.AsyncClient, path: Path, fmt: SourceFormat, form: list[tuple[str, str]]
    ) -> tuple[dict[str, Any], str, str]:
        response = await self._post(
            client, SYNC_ENDPOINT, path, fmt, form, request_timeout_s=self.timeout_s
        )
        return _json(response), SYNC_ENDPOINT, ""

    # -------------------------------------------------------------- HTTP

    async def _post(
        self,
        client: httpx.AsyncClient,
        url: str,
        path: Path,
        fmt: SourceFormat,
        form: list[tuple[str, str]],
        request_timeout_s: float | None = None,
    ) -> httpx.Response:
        try:
            with path.open("rb") as handle:
                files = {"files": (path.name, handle, MIME.get(fmt, "application/octet-stream"))}
                kwargs: dict[str, Any] = {"data": _form_dict(form), "files": files}
                if request_timeout_s is not None:
                    kwargs["timeout"] = request_timeout_s
                response = await client.post(url, **kwargs)
        except httpx.TransportError as exc:
            raise ConversionError(f"Docling no disponible: {exc!r}", transient=True) from exc
        if response.status_code in (404, 405):
            return response
        _raise_for_status(response)
        return response

    async def _get(
        self, client: httpx.AsyncClient, url: str, params: dict[str, Any] | None = None
    ) -> httpx.Response:
        try:
            response = await client.get(url, params=params)
        except httpx.TransportError as exc:
            raise ConversionError(f"Docling no disponible: {exc!r}", transient=True) from exc
        _raise_for_status(response)
        return response

    async def _version(self, client: httpx.AsyncClient) -> str | None:
        if self._server_version is None:
            try:
                response = await client.get("/version")
                if response.status_code == 200:
                    self._server_version = str(response.json().get("docling-serve"))
            except (httpx.HTTPError, ValueError):
                return None
        return self._server_version

    # -------------------------------------------------------------- respuesta

    @staticmethod
    def _to_result(
        payload: dict[str, Any],
        endpoint: str,
        task_id: str,
        options: ConversionOptions,
        submitted_at: datetime,
        converted_at: datetime,
        version: str | None,
    ) -> ConversionResult:
        if payload.get("kind") == "TaskFailureResult" or (
            "failure" in payload and "document" not in payload
        ):
            raise _failure_error(payload.get("failure") or {}, None)
        status = payload.get("status")
        errors = tuple(_error_text(e) for e in payload.get("errors") or [])
        if status in ("failure", "skipped"):
            detail = "; ".join(errors) or "sin detalle"
            raise ConversionError(f"Docling devolvió '{status}': {detail}", transient=False)
        if status not in ("success", "partial_success"):
            raise ConversionError(f"estado de Docling desconocido: {status!r}", transient=False)
        document = payload.get("document") or {}
        markdown = document.get("md_content")
        if markdown is None:
            raise ConversionError("la respuesta no trae md_content", transient=False)
        return ConversionResult(
            status=status,
            markdown=markdown,
            docling_json=document.get("json_content"),
            endpoint=endpoint,
            options=options,
            submitted_at=submitted_at,
            converted_at=converted_at,
            processing_time_s=payload.get("processing_time"),
            task_id=task_id or None,
            errors=errors,
            server_version=version,
        )


class _AsyncUnavailableError(Exception):
    pass


def _form_dict(form: list[tuple[str, str]]) -> dict[str, str | list[str]]:
    out: dict[str, str | list[str]] = {}
    for key, value in form:
        if key in out:
            current = out[key]
            out[key] = [*current, value] if isinstance(current, list) else [current, value]
        else:
            out[key] = value
    return out


def _json(response: httpx.Response) -> dict[str, Any]:
    content_type = response.headers.get("content-type", "")
    if "zip" in content_type:
        raise ConversionError(
            "Docling respondió un zip: se envía un archivo por solicitud", transient=False
        )
    try:
        body = response.json()
    except ValueError as exc:
        raise ConversionError(f"respuesta no JSON de Docling: {exc}", transient=False) from exc
    if not isinstance(body, dict):
        raise ConversionError("respuesta JSON inesperada de Docling", transient=False)
    return body


def _raise_for_status(response: httpx.Response) -> None:
    if response.is_success:
        return
    transient = response.status_code in _TRANSIENT_STATUS
    raise ConversionError(
        f"Docling HTTP {response.status_code}: {response.text[:300]}", transient=transient
    )


def _failure_error(failure: dict[str, Any], message: str | None) -> ConversionError:
    text = failure.get("message") or message or "fallo sin detalle"
    category = failure.get("category")
    detail = f"Docling falló ({category}): {text}" if category else f"Docling falló: {text}"
    return ConversionError(detail, transient=bool(failure.get("retryable")))


def _error_text(error: Any) -> str:
    if isinstance(error, dict):
        return str(error.get("error_message") or error.get("message") or error)
    return str(error)
