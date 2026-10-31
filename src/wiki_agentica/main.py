"""ASGI: ``uv run uvicorn wiki_agentica.main:app --reload``."""

from wiki_agentica.bootstrap.entrypoints import create_app

app = create_app()
