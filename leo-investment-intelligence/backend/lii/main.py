"""FastAPI application entrypoint: ``uvicorn --factory lii.main:create_app``."""

from __future__ import annotations

import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .api import routes_business, routes_security
from .config import Settings
from .platform import Platform


def create_app(settings: Settings | None = None, platform: Platform | None = None) -> FastAPI:
    logging.basicConfig(level=os.getenv("LII_LOG_LEVEL", "INFO"))
    app = FastAPI(title="Leo Investment Intelligence API", version=__version__,
                  description="AI detection and response reference implementation (NIST AI RMF / CSF 2.0 aligned).")
    app.state.platform = platform or Platform(settings)
    origins = [o for o in os.getenv("LII_CORS_ORIGINS", "http://localhost:5173").split(",") if o]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"])
    app.include_router(routes_business.router)
    app.include_router(routes_security.router)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/readyz")
    def readyz() -> dict[str, object]:
        p: Platform = app.state.platform
        return {"status": "ready", "ledger_valid": p.audit.verify()["valid"]}

    return app
