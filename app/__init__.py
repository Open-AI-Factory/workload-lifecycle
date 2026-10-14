from contextlib import asynccontextmanager
import asyncio
import contextlib

from fastapi import FastAPI, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import config
from app.core.db import init_db
from app.core.exception import CustomException
from app.core.fastapi.dependencies import Logging, logger
from app.core.fastapi.middlewares import (
    SQLAlchemyMiddleware,
    AuthenticationMiddleware,
    AuthBackend,
)
from app.endpoint import router


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    from app.notebook.service import worker
    task = asyncio.create_task(worker()) if config.NOTEBOOK_NAMESPACE or config.NOTEBOOK_WORKSPACE_NAMESPACES else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


def init_routers(app: FastAPI) -> None:
    app.include_router(router)


def init_listeners(app: FastAPI) -> None:

    @app.exception_handler(CustomException)
    async def custom_exception_handler(request: Request, exc: CustomException):
        logger.warning(f"[{exc.error_code}] {exc.message}")
        return JSONResponse(
            status_code=exc.code,
            content={"code": exc.error_code, "message": exc.message},
        )
    
    @app.exception_handler(Exception)
    async def unexpected_exception_handler(request: Request, exc: Exception):
        return JSONResponse(
            status_code=500,
            content={"code": 500, "message": "INTERNAL_SERVER_ERROR"},
        )


# def on_auth_error(request: Request, exc: Exception):
#     status_code, error_code, message = 401, None, str(exc)
#     if isinstance(exc, CustomException):
#         status_code = int(exc.code)
#         error_code = exc.error_code
#         message = exc.message

#     return JSONResponse(
#         status_code=status_code,
#         content={"error_code": error_code, "message": message},
#     )


def init_middleware(app: FastAPI) -> None:
    # 3. DB session
    app.add_middleware(SQLAlchemyMiddleware)

    # 2. Authentication 설정
    # app.add_middleware(
    #     AuthenticationMiddleware,
    #     backend=AuthBackend(),
    #     on_error=on_auth_error,
    # )

    # 1. CORS 설정
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


def create_app() -> FastAPI:
    app = FastAPI(
        title="AIfactory-WLM",
        description="AI Factory Workload Manager",
        version="1.0.0",
        root_path="/wlm",
        docs_url=None if config.ENV == "prod" else "/docs",
        redoc_url=None if config.ENV == "prod" else "/redoc",
        dependencies=[Depends(Logging)],
        lifespan=lifespan,
    )
    init_routers(app=app)
    init_listeners(app=app)
    init_middleware(app=app)
    return app


app = create_app()
