"""POST /auth/login, POST /auth/logout, GET /auth/me."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import audit, auth, db
from .errors import ApiError

router = APIRouter()


class LoginBody(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


@router.post("/auth/login")
async def login(body: LoginBody):
    try:
        user = await auth.check_credentials(body.username, body.password)
        if user is None:
            await audit.record(body.username, "login", None, "failed", {"method": "password"})
            # The same answer for a wrong password and an unknown user
            raise ApiError(401, "invalid_login", "Wrong username or password.")

        token = auth.new_token()
        expires_at = datetime.now(timezone.utc) + timedelta(hours=auth.SESSION_HOURS)
        pool = await db.get_pool()
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute("DELETE FROM sessions WHERE expires_at < now()")   # tidy up old ones
            await conn.execute(
                "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES ($1, $2, $3)",
                auth.hash_token(token), user["id"], expires_at)
            await audit.record(user["username"], "login", None, "ok", {"method": "password"}, conn=conn)
    except db.DB_DOWN:
        raise ApiError(503, "database_unavailable", "The database is not available right now.")

    response = JSONResponse({
        "token": token,
        "expires_at": expires_at.isoformat(),
        "user": {"username": user["username"], "role": user["role"]},
    })
    response.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_HOURS * 3600,
                        httponly=True, samesite="strict", path="/")
    return response


@router.post("/auth/logout")
async def logout(user: auth.User = Depends(auth.current_user)):
    """Ends this session for good. The token stops working at once, whichever way it is sent."""
    try:
        if user.token_hash is not None:
            pool = await db.get_pool()
            await pool.execute("DELETE FROM sessions WHERE token_hash = $1", user.token_hash, timeout=5)
        await audit.record(user.username, "logout", None, "ok")
    except db.DB_DOWN:
        raise ApiError(503, "database_unavailable", "The database is not available right now.")
    response = JSONResponse({"status": "logged_out"})
    response.delete_cookie(auth.COOKIE, path="/", httponly=True, samesite="strict")
    return response


@router.get("/auth/me")
async def me(user: auth.User = Depends(auth.current_user)):
    return {"username": user.username, "role": user.role}
