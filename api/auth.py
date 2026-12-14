import hmac
import secrets
from typing import Annotated, Literal

from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field

from .db import PASSWORDS, audit, connect, digest
from .workflow import Invalid, Strict

router = APIRouter()
COOKIE = "fb_session"


class Login(Strict):
    role: Literal["viewer", "operator", "admin"]
    password: str = Field(max_length=128)


class Settings(Strict):
    timezone: Literal["UTC", "Europe/Moscow", "Europe/Berlin", "Asia/Shanghai", "America/New_York"]


def session(request: Request) -> dict:
    token = request.cookies.get(COOKIE, "")
    with connect() as conn:
        user = conn.execute(
            """SELECT s.role,s.csrf,m.timezone FROM web_session s JOIN member m USING(role)
            WHERE s.hash=%s AND expires>now()""",
            (digest(token.encode()),),
        ).fetchone()
    if not user:
        raise Invalid("Войдите в демо", 401)
    if request.method not in ("GET", "HEAD") and not hmac.compare_digest(
        user["csrf"], request.headers.get("X-CSRF-Token", "")
    ):
        raise Invalid("Обновите страницу", 403)
    return user


User = Annotated[dict, Depends(session)]


def operator(user: User) -> str:
    if user["role"] not in ("admin", "operator"):
        raise Invalid("Нужны права оператора", 403)
    return user["role"]


def admin(user: User) -> str:
    if user["role"] != "admin":
        raise Invalid("Нужны права инженера", 403)
    return user["role"]


Operator = Annotated[str, Depends(operator)]
Admin = Annotated[str, Depends(admin)]


@router.post("/session")
def login(data: Login, request: Request, response: Response) -> dict:
    if request.headers.get("X-FlowBridge") != "local":
        raise Invalid("Нужен локальный клиент", 403)
    with connect() as conn:
        member = conn.execute("SELECT hash,timezone FROM member WHERE role=%s", (data.role,)).fetchone()
        try:
            PASSWORDS.verify(member["hash"], data.password)
        except VerifyMismatchError:
            raise Invalid("Не удалось войти", 401) from None
        raw, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        old = request.cookies.get(COOKIE, "")
        conn.execute("DELETE FROM web_session WHERE hash=%s", (digest(old.encode()),))
        conn.execute(
            "INSERT INTO web_session VALUES (%s,%s,%s,now()+interval '8 hours')",
            (digest(raw.encode()), data.role, csrf),
        )
        audit(conn, data.role, "login", "northline")
        response.set_cookie(
            COOKIE,
            raw,
            max_age=28800,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
            path="/v1",
        )
        return {"role": data.role, "timezone": member["timezone"], "csrf": csrf}


@router.get("/bootstrap")
def bootstrap(request: Request) -> dict | None:
    if not request.cookies.get(COOKIE):
        return None
    try:
        return session(request)
    except Invalid:
        return None


@router.get("/session")
def current(user: User) -> dict:
    return user


@router.delete("/session")
def logout(user: User, request: Request, response: Response) -> dict:
    with connect() as conn:
        conn.execute("DELETE FROM web_session WHERE hash=%s", (digest(request.cookies[COOKIE].encode()),))
        audit(conn, user["role"], "logout", "northline")
    response.delete_cookie(COOKIE, path="/v1")
    return {"ok": True}


@router.post("/settings")
def save_timezone(user: User, data: Settings) -> dict:
    with connect() as conn:
        conn.execute("UPDATE member SET timezone=%s WHERE role=%s", (data.timezone, user["role"]))
        audit(conn, user["role"], "timezone", data.timezone)
    return {**user, "timezone": data.timezone}
