"""Who is making this request, and are they allowed?

Three ways to prove who you are, checked in this order (the first one
present is the only one used, so a bad token is never rescued by a cookie):
  1. Authorization: Bearer <token>
  2. Authorization: Basic <user:password>   (so a reviewer can use curl -u)
  3. the "session" cookie (set by POST /auth/login, HttpOnly, SameSite=Strict)

The role is read from the database on every request. Nothing the client
sends (header, cookie, body) can name a role.
"""

import asyncio
import base64
import binascii
import hashlib
import math
import secrets
from dataclasses import dataclass
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, Request

from . import audit, db
from .errors import ApiError

COOKIE = "session"
SESSION_HOURS = 8
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")

_hasher = PasswordHasher()
# argon2 uses 64 MiB per check. At most this many run at once, so a flood of logins cannot eat the memory.
_hash_slots = asyncio.Semaphore(2)
# Checked when the username does not exist, so an unknown user and a wrong
# password take equally long and cannot be told apart.
_UNKNOWN_USER_HASH = _hasher.hash("no-such-user-password")

class LoginThrottle:
    """Locks a username after too many wrong passwords in a short time.

    Plain counting, with the time passed in so it can be tested. The cost: someone
    who knows a username can keep it locked, so the real user waits. That is
    the usual trade, and it lasts only until the oldest failure is a minute old.
    """

    def __init__(self, max_failures: int = 5, window_s: float = 60.0, max_names: int = 2000):
        self.max_failures = max_failures
        self.window_s = window_s
        self.max_names = max_names
        self.failures: dict[str, deque] = defaultdict(deque)   # name -> times of recent failures

    def _recent(self, name: str, now: float) -> deque:
        times = self.failures[name]
        while times and now - times[0] >= self.window_s:
            times.popleft()
        return times

    def retry_after(self, name: str, now: float) -> float:
        """0 if this name may try now, else the seconds to wait."""
        times = self._recent(name, now)
        if len(times) < self.max_failures:
            return 0.0
        return times[0] + self.window_s - now

    def record_failure(self, name: str, now: float) -> None:
        if len(self.failures) >= self.max_names and name not in self.failures:
            # Someone is making up names. Forget the quiet ones, so memory stays bounded.
            for old in [n for n, t in self.failures.items() if not self._recent(n, now)]:
                del self.failures[old]
            if len(self.failures) >= self.max_names:
                self.failures.clear()
        self._recent(name, now).append(now)

    def give_back(self, name: str) -> None:
        """Take back the latest attempt: it never got as far as checking a password."""
        times = self.failures.get(name)
        if times:
            times.pop()

    def clear(self, name: str) -> None:
        self.failures.pop(name, None)


login_throttle = LoginThrottle()



@dataclass(frozen=True)
class User:
    id: int
    username: str
    role: str                 # "viewer" or "operator", from the database
    via: str                  # "bearer", "basic" or "cookie"
    token_hash: str | None    # None for Basic: there is no session to end


def hash_token(token: str) -> str:
    """Only this hash is stored. A copy of the database cannot be used to log in."""
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


async def password_matches(stored_hash: str, password: str) -> bool:
    """argon2 is slow on purpose, so it runs in a thread and does not stop the 250 ms check loop."""
    def check() -> bool:
        try:
            return _hasher.verify(stored_hash, password)
        except (VerificationError, InvalidHashError):
            return False
    async with _hash_slots:
        return await asyncio.to_thread(check)


def origin_allowed(origin: str | None, host: str | None) -> bool:
    """No Origin means not a browser, so allow. If there is one, it must be this very host."""
    if origin is None:
        return True
    if host is None:
        return False
    parsed = urlparse(origin)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    return parsed.netloc.lower() == host.lower()


async def _user_for_token(token: str, via: str) -> User | None:
    token_hash = hash_token(token)
    pool = await db.get_pool()
    row = await pool.fetchrow(
        "SELECT u.id, u.username, u.role FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = $1 AND s.expires_at > now()",
        token_hash, timeout=5,
    )
    if row is None:
        return None
    return User(row["id"], row["username"], row["role"], via, token_hash)


async def _user_for_basic(encoded: str) -> User | None:
    try:
        username, _, password = base64.b64decode(encoded, validate=True).decode().partition(":")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    user = await check_credentials(username, password)
    if user is None:
        await audit.record(username, "login", None, "failed", {"method": "basic"})
        return None
    return User(user["id"], user["username"], user["role"], "basic", None)


async def check_credentials(username: str, password: str) -> dict | None:
    """The user's row if the password is right, else None. Raises 429 while the name is locked."""
    wait = login_throttle.retry_after(username, time.monotonic())
    if wait > 0:
        raise ApiError(429, "too_many_attempts",
                       f"Too many wrong passwords for this username. Try again in {math.ceil(wait)} seconds.")
    # Count this attempt BEFORE checking it, and take the count back on success. If we counted
    # afterwards, many guesses sent at once would all pass the check above before any was counted.
    login_throttle.record_failure(username, time.monotonic())
    try:
        pool = await db.get_pool()
        row = await pool.fetchrow(
            "SELECT id, username, password_hash, role FROM users WHERE username = $1", username, timeout=5)
        stored = row["password_hash"] if row else _UNKNOWN_USER_HASH
        matches = await password_matches(stored, password)
    except BaseException:
        # The database (or the request) failed before any password was judged. That is not a wrong guess.
        login_throttle.give_back(username)
        raise
    if row and matches:
        login_throttle.clear(username)
        return dict(row)
    return None


async def authenticate(headers, cookies) -> User | None:
    """The logged-in user, or None. Raises ApiError 503 if the database is down."""
    try:
        header = headers.get("authorization")
        if header:
            scheme, _, value = header.partition(" ")
            if scheme.lower() == "bearer":
                return await _user_for_token(value.strip(), "bearer")
            if scheme.lower() == "basic":
                return await _user_for_basic(value.strip())
            return None
        token = cookies.get(COOKIE)
        if token:
            return await _user_for_token(token, "cookie")
        return None
    except db.DB_DOWN:
        raise ApiError(503, "database_unavailable", "The database is not available right now.")


async def session_is_alive(token_hash: str) -> bool:
    """For WS /live: has this session been ended (logout) or expired? A database outage is not an end."""
    try:
        pool = await db.get_pool()
        found = await pool.fetchval(
            "SELECT 1 FROM sessions WHERE token_hash = $1 AND expires_at > now()", token_hash, timeout=2)
        return found is not None
    except db.DB_DOWN:
        return True


async def current_user(request: Request) -> User:
    """Dependency: any logged-in user, else 401."""
    user = await authenticate(request.headers, request.cookies)
    if user is None:
        raise ApiError(
            401, "unauthorized",
            "You are not logged in. POST /auth/login with a username and password, "
            "or send HTTP Basic credentials (curl -u user:password).")
    # A cookie is sent by the browser on its own, so changing things with one needs a
    # same-host Origin. (SameSite=Strict already stops other sites; this is a second lock.)
    if user.via == "cookie" and request.method not in SAFE_METHODS:
        if not origin_allowed(request.headers.get("origin"), request.headers.get("host")):
            raise ApiError(403, "forbidden_origin", "This request came from another site and was refused.")
    return user


def require_operator(action: str):
    """Dependency factory: operator only. Anyone else gets 403 and the refusal goes in the audit log."""
    async def dependency(request: Request, user: User = Depends(current_user)) -> User:
        if user.role != "operator":
            await audit.record(
                user.username, action, request.path_params.get("alert_id"), "refused",
                {"role": user.role, "method": request.method, "path": request.url.path})
            raise ApiError(403, "forbidden",
                           f"Your role ({user.role}) is not allowed to do this. Ask an operator.")
        return user
    return dependency
