"""Puntos de entrada: CLI ``wiki`` y aplicación ASGI."""

from __future__ import annotations

import sys

from fastapi import FastAPI

from wiki_agentica.adapters.inbound.cli.app import build_cli
from wiki_agentica.adapters.inbound.http.app import create_http_app
from wiki_agentica.bootstrap.container import build_container
from wiki_agentica.bootstrap.logging import configure_logging


def create_app() -> FastAPI:
    container = build_container()
    configure_logging(container.settings.log_level, json=container.settings.log_json)
    container.prepare_storage()
    return create_http_app(
        container.run_health, container.http_context, container.settings.frontend_dist
    )


def cli_main() -> None:
    container = build_container()
    configure_logging("WARNING", json=False, stream=sys.stderr)
    container.prepare_storage()
    build_cli(
        run_doctor=container.run_health,
        app_factory=container.wiki_app,
        add_listener=container.events.add_listener,
        default_workspace=container.settings.default_workspace,
    )()
