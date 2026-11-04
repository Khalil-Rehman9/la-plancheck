"""FastAPI application factory.

``uvicorn lapc_api.main:app`` serves the module-level ``app``; tests call :func:`create_app` with
their own :class:`Settings`. The store, geocoder, rule pack, summary writers, application database
(migrated at startup), storage, job runner and Clerk verifier are created once in the lifespan and
shared through ``app.state.ctx``. Observability (Sentry) is initialised only when configured.
"""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .jobs.runner import InlineRunner
from .observability import init_observability
from .routers.account import router as account_router
from .routers.billing import router as billing_router
from .routers.feasibility import router
from .routers.plancheck import router as plancheck_router
from .services.feasibility import ReportContext
from .settings import Settings, get_settings

log = logging.getLogger("lapc_api")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application for ``settings`` (default: from the environment)."""
    resolved = settings or get_settings()
    logging.basicConfig(level=resolved.log_level.upper())
    init_observability(resolved)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.settings = resolved
        application.state.ctx = ReportContext.from_settings(resolved)
        yield
        runner = application.state.ctx.runner
        if isinstance(runner, InlineRunner):
            runner.shutdown(wait=True)
        application.state.ctx = None

    application = FastAPI(
        title="la-plancheck API",
        version=__version__,
        description=(
            "Site feasibility and plan pre-check for City of Los Angeles residential parcels. "
            "Pre-check, not approval."
        ),
        lifespan=lifespan,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def log_requests(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - started) * 1000
        log.info(
            "%s %s -> %s (%.1f ms)",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        return response

    application.include_router(router)
    application.include_router(plancheck_router)
    application.include_router(account_router)
    application.include_router(billing_router)
    return application


app = create_app()
