"""Сборка FastAPI-приложения: подключение модулей и обработка ошибок."""

from __future__ import annotations

import mimetypes

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import (
    config,
    connect,
    db,
    docskills,
    documents,
    errors,
    icons,
    knowledge,
    orgcard,
    scheduler,
    secrets,
    tools,
)
from . import (
    routes_backup,
    routes_charts,
    routes_chats,
    routes_commands,
    routes_custom_tools,
    routes_connect,
    routes_diag,
    routes_docs,
    routes_export,
    routes_guide,
    routes_images,
    routes_keys,
    routes_kb,
    routes_mail,
    routes_models,
    routes_memory,
    routes_ocr,
    routes_org,
    routes_report,
    routes_rostender,
    routes_search,
    routes_setup,
    
    routes_staff,
    routes_stamps,
    routes_stream,
    routes_system,
    routes_templates,
    routes_tender_letters,
    routes_uploads,
    routes_voice,
    routes_warehouse,
    routes_web,
    routes_watches,
    routes_zip,
)


class NoStoreStatic(StaticFiles):
    """Статика без кэша: после обновления программы браузер берёт новые файлы.

    Без этого окно или телефон могут показать старую версию интерфейса
    из своего кэша.
    """

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        return response


NO_STORE = {"Cache-Control": "no-store, must-revalidate", "Pragma": "no-cache"}


def create_app() -> FastAPI:
    """Создаёт приложение и поднимает данные при старте процесса."""
    mimetypes.add_type("application/manifest+json", ".webmanifest")
    config.ensure_dirs()
    errors.install_global_handlers()
    db.init_db()
    documents.ensure_document_rule()
    docskills.ensure_skills()
    knowledge.ensure_index()
    orgcard.ensure_table()
    imported = secrets.bootstrap()
    scheduler.ensure_table()
    scheduler.ensure_watch_table()
    scheduler.ensure_watch_chat_depth()
    scheduler.start()
    icons.ensure_icons()
    connect.ensure_pin()
    app = FastAPI(title="TARS", version=config.APP_VERSION)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(routes_connect.PinGuard)
    for router in (
        routes_system.router,
        routes_backup.router,
        routes_setup.router,
        routes_models.router,
        routes_memory.router,
        routes_commands.router,
        routes_custom_tools.router,
        routes_export.router,
        routes_chats.router,
        routes_stream.router,
        routes_connect.router,
        routes_diag.router,
        routes_guide.router,
        routes_keys.router,
        routes_report.router,
        routes_org.router,
        routes_staff.router,
        routes_stamps.router,
        routes_ocr.router,
        routes_kb.router,
        routes_docs.router,
        routes_templates.router,
        routes_charts.router,
        routes_images.router,
        routes_zip.router,
        routes_rostender.router,
        routes_search.router,
        routes_uploads.router,
        routes_warehouse.router,
        routes_mail.router,
        routes_web.router,
        routes_voice.router,
        routes_watches.router,

        routes_tender_letters.router,
    ):
        app.include_router(router, prefix="/api")

    @app.exception_handler(errors.TarsError)
    async def tars_error_handler(request: Request, exc: errors.TarsError):
        return JSONResponse(
            status_code=400,
            content={"ok": False, "message": errors.handle(exc, exc.step)},
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception):
        message = errors.handle(exc, f"{request.method} {request.url.path}")
        return JSONResponse(status_code=500, content={"ok": False, "message": message})

    if config.STATIC_DIR.exists():
        prefix = config.STATIC_PREFIX

        @app.get("/", include_in_schema=False)
        @app.get("/index.html", include_in_schema=False)
        async def index_page() -> HTMLResponse:
            html = (config.STATIC_DIR / "index.html").read_text(encoding="utf-8")
            html = html.replace("__STATIC__", prefix)
            return HTMLResponse(html, headers=NO_STORE)

        app.mount(prefix, NoStoreStatic(directory=str(config.STATIC_DIR), html=True))
        app.mount("/", NoStoreStatic(directory=str(config.STATIC_DIR), html=False))
    return app


app = create_app()