from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import config, database, queue_activity, queue_database
from app.errors import ApiError, api_error_handler, http_error_handler, validation_error_handler
from app.routers import auth, notifications, history, profile, queues, reports, services, assistant
from app.ui import mount_ui


@asynccontextmanager
async def lifespan(app: FastAPI):
    database.init_db()  # creates the tables and the demo accounts
    queue_database.restore_store()
    queue_activity.recover_interrupted_visits()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="QueueSmart API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.CORS_ORIGINS,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Content-Disposition"],  # lets the admin Reports page name downloaded files
    )
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)
    app.include_router(auth.router)
    app.include_router(profile.router)
    app.include_router(notifications.router)
    app.include_router(history.router)
    app.include_router(services.router)
    app.include_router(queues.router)
    app.include_router(reports.router)
    app.include_router(assistant.router)

    @app.get("/health", tags=["meta"])
    def health():
        return {"status": "ok"}

    mount_ui(app)
    return app


app = create_app()
