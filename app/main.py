from contextlib import asynccontextmanager
import logging
from pathlib import Path
import re
import sqlite3
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import (
    DEFAULT_DB_PATH,
    MAX_BODY_BYTES,
    MAX_SQLITE_INT,
    MAX_TRACKED_IPS,
    RATE_LIMIT_REQUESTS,
    RATE_LIMIT_WINDOW_SECONDS,
    STATIC_DIR,
    TEMPLATES_DIR,
)
from app.database import MovieRepository
from app.schemas import MovieCreate, MovieRatingUpdate
from app.security import (
    APISecurityMiddleware,
    InMemoryRateLimiter,
    RateLimitMiddleware,
    RequestSizeLimitMiddleware,
    SecurityHeadersMiddleware,
)

logger = logging.getLogger("organizador_filmes")

_POSITIVE_INT_RE = re.compile(r"^[1-9]\d{0,18}$")


def parse_movie_id(raw_id: str) -> int:
    if not _POSITIVE_INT_RE.fullmatch(raw_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="ID do filme inválido. Informe um número inteiro positivo.",
        )

    parsed = int(raw_id)
    if parsed < 1 or parsed > MAX_SQLITE_INT:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="ID do filme inválido. Informe um número inteiro positivo.",
        )
    return parsed


def _format_validation_details(exc: RequestValidationError) -> list[dict[str, str]]:
    details: list[dict[str, str]] = []
    for err in exc.errors():
        loc = err.get("loc", ())
        field = ".".join(str(part) for part in loc if part != "body") or "body"
        err_type = err.get("type", "")

        if err_type == "extra_forbidden":
            message = "Campo não permitido."
        elif err_type == "missing":
            message = "Campo obrigatório ausente."
        elif err_type == "value_error":
            raw_msg = str(err.get("msg", "Valor inválido."))
            message = raw_msg.removeprefix("Value error, ").strip() or "Valor inválido."
        else:
            message = "Valor inválido para este campo."

        details.append({"field": field, "message": message})
    return details


def create_app(
    db_path: Path | None = None,
    rate_limit_requests: int = RATE_LIMIT_REQUESTS,
    rate_limit_window_seconds: int = RATE_LIMIT_WINDOW_SECONDS,
    max_body_bytes: int = MAX_BODY_BYTES,
) -> FastAPI:
    resolved_db_path = (Path(db_path) if db_path is not None else DEFAULT_DB_PATH).resolve()
    repository = MovieRepository(resolved_db_path)
    repository.init_db()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        repository.init_db()
        yield

    application = FastAPI(
        title="Organizador de Filmes",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    application.state.repository = repository

    application.mount(
        "/static",
        StaticFiles(directory=str(STATIC_DIR)),
        name="static",
    )

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        if any(err.get("type") == "json_invalid" for err in exc.errors()):
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={"error": "JSON malformado na requisição."},
            )

        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "error": "Dados de entrada inválidos.",
                "details": _format_validation_details(exc),
            },
        )

    @application.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        if exc.status_code == status.HTTP_404_NOT_FOUND and exc.detail == "Not Found":
            safe_message = "Recurso não encontrado."
        elif (
            exc.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
            and exc.detail == "Method Not Allowed"
        ):
            safe_message = "Método HTTP não permitido."
        elif isinstance(exc.detail, str) and exc.detail.strip():
            safe_message = exc.detail
        else:
            safe_message = "Requisição inválida."

        return JSONResponse(
            status_code=exc.status_code,
            content={"error": safe_message},
        )

    @application.exception_handler(sqlite3.Error)
    async def sqlite_exception_handler(_request: Request, _exc: sqlite3.Error) -> JSONResponse:
        logger.exception("Erro interno no banco de dados SQLite.")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"error": "Erro interno do servidor. Tente novamente mais tarde."},
        )

    @application.exception_handler(Exception)
    async def generic_exception_handler(_request: Request, _exc: Exception) -> JSONResponse:
        logger.exception("Erro interno inesperado na aplicação.")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"error": "Erro interno do servidor. Tente novamente mais tarde."},
        )

    @application.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(
            TEMPLATES_DIR / "index.html",
            media_type="text/html; charset=utf-8",
        )

    @application.get("/api/movies")
    async def list_movies(request: Request) -> dict[str, Any]:
        repo: MovieRepository = request.app.state.repository
        movies = repo.list_movies()
        return {"movies": movies, "total": len(movies)}

    @application.post("/api/movies", status_code=status.HTTP_201_CREATED)
    async def create_movie(payload: MovieCreate, request: Request) -> dict[str, Any]:
        repo: MovieRepository = request.app.state.repository
        movie = repo.create_movie(title=payload.title, rating=payload.rating)
        return {"movie": movie}

    async def _update_movie_rating_handler(
        movie_id: str, payload: MovieRatingUpdate, request: Request
    ) -> dict[str, Any]:
        parsed_id = parse_movie_id(movie_id)
        repo: MovieRepository = request.app.state.repository
        movie = repo.update_rating(movie_id=parsed_id, rating=payload.rating)
        if movie is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Filme não encontrado.",
            )
        return {"movie": movie}

    @application.patch("/api/movies/{movie_id}")
    async def update_movie_rating(
        movie_id: str, payload: MovieRatingUpdate, request: Request
    ) -> dict[str, Any]:
        return await _update_movie_rating_handler(movie_id, payload, request)

    @application.put("/api/movies/{movie_id}")
    async def replace_movie_rating(
        movie_id: str, payload: MovieRatingUpdate, request: Request
    ) -> dict[str, Any]:
        return await _update_movie_rating_handler(movie_id, payload, request)

    @application.delete("/api/movies/{movie_id}")
    async def delete_movie(movie_id: str, request: Request) -> dict[str, Any]:
        parsed_id = parse_movie_id(movie_id)
        repo: MovieRepository = request.app.state.repository
        deleted = repo.delete_movie(movie_id=parsed_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Filme não encontrado.",
            )
        return {"deleted": True, "id": parsed_id}

    limiter = InMemoryRateLimiter(
        max_requests=rate_limit_requests,
        window_seconds=rate_limit_window_seconds,
        max_tracked_ips=MAX_TRACKED_IPS,
    )

    application.add_middleware(RateLimitMiddleware, limiter=limiter)
    application.add_middleware(APISecurityMiddleware)
    application.add_middleware(RequestSizeLimitMiddleware, max_body_bytes=max_body_bytes)
    application.add_middleware(SecurityHeadersMiddleware)

    return application


app = create_app()
