"""A cap on how big a request body can be.

nginx already refuses more than 1 MB on port 8080, but the API is also published on
port 8000, and reading a body of any size means memory of any size. The largest real
request is a batch of 500 readings, about 100 KB, so 1 MB is generous.
"""

from .errors import ApiError, error_response

MAX_BODY_BYTES = 1_000_000


def _too_big() -> ApiError:
    return ApiError(413, "payload_too_large", f"The request body is larger than the {MAX_BODY_BYTES // 1000} KB allowed.")


class BodyLimit:
    """ASGI middleware. Two checks: the declared size, and (for chunked bodies with no declared
    size) a running count while the body is read."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            err = _too_big()
            await error_response(err.status, err.code, err.message)(scope, receive, send)
            return

        seen = 0

        async def counting_receive():
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > MAX_BODY_BYTES:
                    raise _too_big()    # raised inside the route's body read, so the usual handler answers
            return message

        await self.app(scope, counting_receive, send)
