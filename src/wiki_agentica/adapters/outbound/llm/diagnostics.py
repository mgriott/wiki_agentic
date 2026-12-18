"""Chequeo del proveedor LLM configurado (ADR-009). Sin LLM ⇒ modo solo recuperación.

Además de la configuración, verifica que el proveedor **responde** y que el modelo existe
(T1). Para Ollama revisa también la ventana de contexto y si el modelo cabe en memoria: un
modelo que no cabe hace que el kernel mate a Ollama (OOM) y el chat ve un "Connection error".
"""

from __future__ import annotations

import importlib.util
import os
import re
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx

from wiki_agentica.adapters.outbound.llm.provider import ANTHROPIC_URL, GROQ_URL, OLLAMA_URL
from wiki_agentica.application.diagnostics import CheckResult, CheckStatus

_PACKAGES = {
    "groq": ("langchain_openai", "GROQ_API_KEY", "llm-openai"),  # API compatible con OpenAI
    "anthropic": ("langchain_anthropic", "ANTHROPIC_API_KEY", "llm-anthropic"),
    "openai": ("langchain_openai", "OPENAI_API_KEY", "llm-openai"),
    "azure_openai": ("langchain_openai", "AZURE_OPENAI_API_KEY", "llm-openai"),
    "ollama": ("langchain_openai", None, "llm-openai"),
}
_GB = 1024**3
_KV_MARGIN = 1.15  # el modelo cargado ocupa más que el archivo (caché KV, búferes)


def check_llm(
    provider: str,
    model: str,
    api_key: str | None = None,
    base_url: str | None = None,
    num_ctx: int | None = None,
    timeout_s: float = 5.0,
) -> CheckResult:
    name = "llm"
    if provider == "none":
        return CheckResult(
            name, CheckStatus.WARN, "sin LLM: el chat funcionará en modo solo recuperación"
        )
    module, env_key, extra = _PACKAGES[provider]
    if importlib.util.find_spec(module) is None:
        return CheckResult(name, CheckStatus.ERROR, f"falta {module}: uv sync --extra {extra}")
    if not model:
        return CheckResult(name, CheckStatus.ERROR, f"proveedor {provider} sin WIKI_LLM_MODEL")
    key = api_key or (os.environ.get(env_key) if env_key else None)
    if env_key and not key:
        return CheckResult(name, CheckStatus.ERROR, f"proveedor {provider}: falta {env_key}")
    label = f"{provider}:{model}"
    try:
        if provider == "ollama":
            status, detail = _probe_ollama(base_url or OLLAMA_URL, model, num_ctx, timeout_s)
        elif provider in ("groq", "openai"):
            url = base_url or (GROQ_URL if provider == "groq" else "https://api.openai.com/v1")
            status, detail = _probe_openai_compatible(url, model, key or "", timeout_s)
        elif provider == "anthropic":
            status, detail = _probe_anthropic(ANTHROPIC_URL, model, key or "", timeout_s)
        else:
            return CheckResult(name, CheckStatus.OK, f"{label} (configurado; sin sondeo)")
    except httpx.HTTPError as exc:
        return CheckResult(name, CheckStatus.ERROR, f"{label}: el proveedor no responde ({exc})")
    return CheckResult(name, status, f"{label} · {detail}")


def _probe_anthropic(
    base_url: str, model: str, key: str, timeout_s: float
) -> tuple[CheckStatus, str]:
    """``GET /v1/models/{model}``: metadatos gratuitos, no consume tokens. La clave solo viaja
    en el encabezado ``x-api-key``; nunca se incluye en el detalle."""
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    with httpx.Client(base_url=base_url, headers=headers, timeout=timeout_s) as client:
        response = client.get(f"/v1/models/{quote(model, safe='')}")
    if response.status_code in (401, 403):
        return CheckStatus.ERROR, "clave rechazada por el proveedor"
    if response.status_code == 404:
        return CheckStatus.ERROR, f"el proveedor no ofrece el modelo {model!r}"
    response.raise_for_status()
    return CheckStatus.OK, "responde y el modelo está disponible"


def _probe_openai_compatible(
    base_url: str, model: str, key: str, timeout_s: float
) -> tuple[CheckStatus, str]:
    headers = {"Authorization": f"Bearer {key}"}
    with httpx.Client(base_url=base_url, headers=headers, timeout=timeout_s) as client:
        response = client.get("/models")
    if response.status_code in (401, 403):
        return CheckStatus.ERROR, "clave rechazada por el proveedor"
    response.raise_for_status()
    ids = {item.get("id") for item in response.json().get("data", [])}
    if ids and model not in ids:
        return CheckStatus.ERROR, f"el proveedor no ofrece el modelo {model!r}"
    return CheckStatus.OK, "responde y el modelo está disponible"


def _probe_ollama(
    base_url: str, model: str, num_ctx: int | None, timeout_s: float
) -> tuple[CheckStatus, str]:
    root = re.sub(r"/v1/?$", "", base_url.rstrip("/"))
    with httpx.Client(base_url=root, timeout=timeout_s) as client:
        tags = client.get("/api/tags").json().get("models", [])
        pulled = {_canonical(m["name"]): m for m in tags}
        if _canonical(model) not in pulled:
            return CheckStatus.ERROR, f"modelo no descargado: ollama pull {model}"
        show = client.post("/api/show", json={"model": model}).json()
        loaded = {_canonical(m["name"]): m for m in client.get("/api/ps").json().get("models", [])}

    warnings: list[str] = []
    notes: list[str] = []
    thinking = show.get("thinking") or {}
    if thinking.get("values") == [True]:
        warnings.append(
            "el modelo razona siempre (no se puede desactivar): en CPU tarda minutos por llamada "
            "y el razonamiento se filtra en la respuesta; usa una variante instruct "
            "(p. ej. qwen3:4b-instruct-2507-q4_K_M)"
        )
    modelfile_ctx = _modelfile_num_ctx(str(show.get("parameters", "")))
    running = loaded.get(_canonical(model))
    effective = (running or {}).get("context_length") or modelfile_ctx
    if effective:
        notes.append(f"ventana {effective} tokens")
    if num_ctx is None and effective:
        warnings.append(f"declara WIKI_LLM_NUM_CTX={effective} para que --debug avise desbordes")
    elif num_ctx is None:
        warnings.append(
            "WIKI_LLM_NUM_CTX no declarado: Ollama usa su ventana por defecto (p. ej. 4096) "
            "y recorta el prompt sin avisar"
        )
    elif effective and int(effective) < num_ctx:
        warnings.append(f"ventana real {effective} < WIKI_LLM_NUM_CTX={num_ctx}")
    elif not effective:
        warnings.append(
            f"no se pudo confirmar num_ctx={num_ctx}: fíjalo en un Modelfile "
            "(PARAMETER num_ctx) o con OLLAMA_CONTEXT_LENGTH"
        )

    # La memoria de ESTE equipo solo importa si el modelo corre aquí (un servidor remoto, la suya).
    local = _is_local_host(root)
    available = _available_memory() if local else None
    size = int(pulled[_canonical(model)].get("size", 0))
    if not local:
        notes.append("servidor remoto: memoria no comprobada")
    if running is None and available is not None and size * _KV_MARGIN > available:
        warnings.append(
            f"no cabe en memoria: necesita ≈{size * _KV_MARGIN / _GB:.1f} GB y hay "
            f"{available / _GB:.1f} GB libres; el kernel matará a Ollama (OOM). "
            "Libera memoria o usa un modelo más chico"
        )
    if running is not None:
        notes.append("cargado")
    detail = "; ".join([*notes, *warnings]) or "responde y el modelo está descargado"
    return (CheckStatus.WARN if warnings else CheckStatus.OK), detail


def _is_local_host(url: str) -> bool:
    """``True`` si la URL apunta a este mismo equipo (loopback)."""
    host = (urlparse(url).hostname or "").lower()
    return host in {"localhost", "0.0.0.0", "::1"} or host.startswith("127.")


def _canonical(name: str) -> str:
    return name if ":" in name else f"{name}:latest"


def _modelfile_num_ctx(parameters: str) -> int | None:
    match = re.search(r"^num_ctx\s+(\d+)", parameters, re.MULTILINE)
    return int(match.group(1)) if match else None


def _available_memory(meminfo: Path = Path("/proc/meminfo")) -> int | None:
    """Memoria disponible en bytes (Linux); ``None`` si no se puede leer."""
    try:
        text = meminfo.read_text()
    except OSError:
        return None
    match = re.search(r"^MemAvailable:\s+(\d+) kB", text, re.MULTILINE)
    return int(match.group(1)) * 1024 if match else None
