"""Control server: start and stop faults over HTTP.

It runs in the simulator on its own port. The port is not published, so
only services on the compose network (the API) can reach it. That is what
lets a "dropped" data link be told to recover: this channel is separate
from the link to /ingest.
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from faults import Faults, RequestError, parse_request
from sender import Sender


def _error(status: int, code: str, message: str, details: list | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "details": details or []}},
    )


def make_app(faults: Faults, sender: Sender) -> FastAPI:
    app = FastAPI(title="Simulator control")

    @app.get("/faults")
    async def get_faults():
        return faults.snapshot()

    @app.post("/faults")
    async def post_faults(request: Request):
        try:
            body = await request.json()
        except ValueError:
            return _error(400, "invalid_json", "The request body is not valid JSON.")
        try:
            fault, action, sensor = parse_request(body)
        except RequestError as exc:
            return _error(422, "validation_error", "The fault request is not valid.",
                          [{"field": exc.field, "message": exc.message}])

        if faults.apply(fault, action, sensor):
            what = fault if sensor is None else f"{fault} {sensor}"
            print(f"fault {action}: {what}", flush=True)
        # link_drop is a switch on the sender: stop sending, keep queueing
        sender.paused = faults.link_drop
        return faults.snapshot()

    return app
