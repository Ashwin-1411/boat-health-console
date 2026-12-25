"""One error shape for the whole API:

    {"error": {"code": "...", "message": "plain sentence", "details": [...]}}

This covers validation errors, 404s and unexpected failures too.
Stack traces are logged, never sent to the client.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import db

log = logging.getLogger("api")


class ApiError(Exception):
    """Raise this from a route to send a standard error response."""

    def __init__(self, status: int, code: str, message: str, details: list | None = None):
        self.status = status
        self.code = code
        self.message = message
        self.details = details or []


def error_response(status: int, code: str, message: str, details: list | None = None) -> JSONResponse:
    body = {"error": {"code": code, "message": message, "details": details or []}}
    return JSONResponse(status_code=status, content=body)


_HTTP_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    429: "too_many_requests",
}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, exc: ApiError):
        return error_response(exc.status, exc.code, exc.message, exc.details)

    @app.exception_handler(RecursionError)
    async def handle_too_deep(request: Request, exc: RecursionError):
        # json.loads gives up on absurdly deep nesting such as 100,000 brackets. That is a bad request.
        return error_response(400, "invalid_json", "The request body is nested too deeply to be valid.")

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError):
        details = [
            {"field": ".".join(str(part) for part in e["loc"]), "message": e["msg"]}
            for e in exc.errors()
        ]
        return error_response(422, "validation_error", "The request is not valid.", details)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404:
            message = "Nothing exists at this address."
        else:
            message = str(exc.detail)
        code = _HTTP_CODES.get(exc.status_code, "error")
        return error_response(exc.status_code, code, message)

    async def handle_db_down(request: Request, exc: Exception):
        return error_response(503, "database_unavailable", "The database is not available right now.")

    # Any route that forgets to catch a database outage still answers 503, not 500
    for exc_type in db.DB_DOWN:
        app.add_exception_handler(exc_type, handle_db_down)

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception):
        log.exception("Unhandled error on %s %s", request.method, request.url.path)
        return error_response(500, "internal_error", "Something went wrong on the server.")
