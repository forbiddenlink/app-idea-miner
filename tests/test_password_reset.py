"""Password reset by email: tokens, endpoints, limits, and message content."""

import asyncio
import json
import logging
import re
import time
from contextlib import asynccontextmanager
from datetime import timedelta
from html import unescape
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from apps.api.app.config import get_settings
from apps.api.app.core import auth, rate_limit
from apps.api.app.core.auth import (
    ACCESS_TOKEN_COOKIE_NAME,
    create_access_token,
    create_password_reset_token,
    create_session_token,
    decode_access_token,
    decode_password_reset_token,
    get_password_hash,
    password_fingerprint,
    verify_password,
)
from apps.api.app.services import password_reset_service
from apps.api.app.services.email_templates import (
    password_changed_email,
    password_reset_email,
)
from packages.core.models import User

FORGOT = "/api/v1/auth/forgot-password"
RESET = "/api/v1/auth/reset-password"
USER_ID = "11111111-1111-1111-1111-111111111111"
OLD_PASSWORD = "old-password"
NEW_PASSWORD = "new-password"


class FakeResend:
    """Stands in for the network: records requests, answers with `status`."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.status = 200
        self.error: Exception | None = None

    async def handle(self, _transport, request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.resend.com/emails"
        await request.aread()
        self.requests.append(request)
        if self.error:
            raise self.error
        return httpx.Response(self.status, json={"id": "x"}, request=request)

    @property
    def emails(self) -> list[dict]:
        return [json.loads(r.content) for r in self.requests]


@pytest.fixture(autouse=True)
def resend(monkeypatch):
    """No test in this file can reach the real network."""
    fake = FakeResend()
    monkeypatch.setattr(
        httpx.AsyncHTTPTransport,
        "handle_async_request",
        lambda transport, request: fake.handle(transport, request),
    )
    settings = get_settings()
    monkeypatch.setattr(settings, "RESEND_API_KEY", "test-key")
    monkeypatch.setattr(settings, "APP_BASE_URL", "https://app.example.com/")
    return fake


@pytest.fixture
def background_db(monkeypatch, db_session):
    """Point the background task's own session at the test transaction."""

    @asynccontextmanager
    async def session():
        yield db_session

    monkeypatch.setattr(password_reset_service, "AsyncSessionLocal", session)


async def _add_user(db_session, email: str, *, active: bool = True) -> User:
    user = User(
        email=email, hashed_password=get_password_hash(OLD_PASSWORD), is_active=active
    )
    db_session.add(user)
    await db_session.commit()
    return user


def _reset_token(user: User) -> str:
    return create_password_reset_token(str(user.id), str(user.hashed_password))


# --- Tokens ----------------------------------------------------------------


def test_reset_token_round_trip_does_not_contain_the_hash():
    hashed = get_password_hash(OLD_PASSWORD)
    token = create_password_reset_token(USER_ID, hashed)
    assert decode_password_reset_token(token) == (USER_ID, password_fingerprint(hashed))
    claims = auth.jwt.decode(token, options={"verify_signature": False})
    assert hashed not in json.dumps(claims)
    assert 0 < claims["exp"] - time.time() <= 30 * 60


def test_reset_token_is_not_a_session_token():
    token = create_password_reset_token(USER_ID, "hash")
    with pytest.raises(HTTPException) as exc:
        decode_access_token(token)
    assert exc.value.status_code == 401


def test_session_token_is_not_a_reset_token():
    assert decode_password_reset_token(create_access_token({"sub": USER_ID})) is None


def test_session_token_with_reset_claims_but_other_audience_is_rejected():
    token = create_access_token({"sub": USER_ID, "pwd": "x", "aud": "something-else"})
    assert decode_password_reset_token(token) is None


def test_expired_and_tampered_reset_tokens_are_rejected():
    expired = create_password_reset_token(USER_ID, "hash", timedelta(seconds=-1))
    assert decode_password_reset_token(expired) is None
    header, body, signature = create_password_reset_token(USER_ID, "hash").split(".")
    assert decode_password_reset_token(f"{header}.{body}.{signature[::-1]}") is None
    assert decode_password_reset_token("not-a-token") is None


# --- Per-address limit -----------------------------------------------------


class FakeRedis:
    def __init__(self):
        self.values: dict[str, int] = {}

    async def incr(self, key):
        self.values[key] = self.values.get(key, 0) + 1
        return self.values[key]

    async def expire(self, key, seconds, nx=False):
        return True


@pytest.mark.asyncio
@pytest.mark.parametrize("fail_closed", [True, False])
async def test_allow_hit_follows_the_fail_closed_setting(monkeypatch, fail_closed):
    monkeypatch.setattr(get_settings(), "RATE_LIMITER_FAIL_CLOSED", fail_closed)
    monkeypatch.setattr(rate_limit, "get_redis_client", lambda: None)
    assert await rate_limit.allow_hit("k", 1, 60) is not fail_closed

    broken = AsyncMock()
    broken.incr.side_effect = ConnectionError
    monkeypatch.setattr(rate_limit, "get_redis_client", lambda: broken)
    assert await rate_limit.allow_hit("k", 1, 60) is not fail_closed


@pytest.mark.asyncio
@pytest.mark.requires_db
async def test_one_address_cannot_be_flooded(
    monkeypatch, db_session, background_db, resend
):
    redis = FakeRedis()
    monkeypatch.setattr(rate_limit, "get_redis_client", lambda: redis)
    await _add_user(db_session, "flood@example.com")
    for _ in range(5):
        await password_reset_service.send_reset_link("flood@example.com")
    assert len(resend.requests) == password_reset_service.EMAIL_LIMIT_TIMES
    assert "flood" not in "".join(redis.values)
    # Without Redis, the shared key makes Resend send only the first.
    keys = {r.headers["Idempotency-Key"] for r in resend.requests}
    assert len(keys) <= 2  # 2 only if the run crosses a window boundary


# --- Forgot password -------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.requires_db
async def test_forgot_password_answers_the_same_for_every_address(
    client, db_session, background_db, resend, caplog
):
    caplog.set_level(logging.INFO)
    await _add_user(db_session, "known@example.com")
    await _add_user(db_session, "inactive@example.com", active=False)

    async def ask(email):
        response = await client.post(
            FORGOT, json={"email": email}, headers={"Host": "evil.example"}
        )
        headers = {k: v for k, v in response.headers.items() if k != "x-request-id"}
        return response.status_code, response.content, headers

    known = await ask("Known@example.com")
    assert known[0] == 202
    assert len(resend.requests) == 1
    assert await ask("unknown@example.com") == known
    assert await ask("inactive@example.com") == known
    assert len(resend.requests) == 1

    resend.status = 500
    assert await ask("known@example.com") == known
    resend.error = httpx.ConnectError("known@example.com")
    assert await ask("known@example.com") == known
    get_settings().RESEND_API_KEY = ""
    sent = len(resend.requests)
    assert await ask("known@example.com") == known
    assert len(resend.requests) == sent

    request, email = resend.requests[0], resend.emails[0]
    assert request.headers["Authorization"] == "Bearer test-key"
    assert request.headers["Idempotency-Key"].startswith("password-reset/")
    assert email["to"] == ["known@example.com"]
    (link,) = re.findall(r"https://\S+", email["text"])
    assert link.startswith("https://app.example.com/reset-password#token=")
    assert "evil.example" not in json.dumps(email)

    token = link.split("token=")[1]
    assert "HTTP 500" in caplog.text
    assert "ConnectError" in caplog.text
    assert "RESEND_API_KEY" in caplog.text
    for secret in (token, "known@example.com", "test-key"):
        assert secret not in caplog.text


@pytest.mark.asyncio
async def test_forgot_password_responds_before_the_background_work(monkeypatch):
    """The lookup and send cannot delay the response, so timing reveals nothing."""
    from apps.api.app.main import app

    events = []

    async def lookup(*_args):
        events.append("background")
        raise RuntimeError("known@example.com")

    monkeypatch.setattr(password_reset_service, "allow_hit", lookup)
    body = b'{"email":"known@example.com"}'

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        done = message["type"] == "http.response.body" and not message.get("more_body")
        events.append("response complete" if done else message["type"])

    await app(
        {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "https",
            "path": FORGOT,
            "raw_path": FORGOT.encode(),
            "root_path": "",
            "query_string": b"",
            "headers": [
                (b"host", b"test"),
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
            "client": ("127.0.0.1", 1),
            "server": ("test", 443),
        },
        receive,
        send,
    )
    assert events[0] == "http.response.start"
    assert events[-2:] == ["response complete", "background"]


# --- Reset password --------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.requires_db
async def test_reset_changes_the_password_once_and_sends_a_notice(
    client, db_session, resend
):
    user = await _add_user(db_session, "reset@example.com")
    token = _reset_token(user)

    response = await client.post(RESET, json={"token": token, "password": NEW_PASSWORD})
    assert response.status_code == 200
    assert "set-cookie" not in response.headers
    assert "access_token" not in response.text

    again = await client.post(
        RESET, json={"token": token, "password": "another-password"}
    )
    assert again.status_code == 400

    for password, status in ((OLD_PASSWORD, 401), (NEW_PASSWORD, 200)):
        login = await client.post(
            "/api/v1/auth/login",
            json={"email": "reset@example.com", "password": password},
        )
        assert login.status_code == status

    assert [e["subject"] for e in resend.emails] == [
        "Your App-Idea Miner password was changed"
    ]
    assert resend.emails[0]["to"] == ["reset@example.com"]
    assert "token=" not in resend.emails[0]["html"]


@pytest.mark.asyncio
@pytest.mark.requires_db
async def test_reset_succeeds_when_the_notice_cannot_be_sent(
    client, db_session, resend
):
    resend.status = 500
    user = await _add_user(db_session, "no-notice@example.com")
    response = await client.post(
        RESET, json={"token": _reset_token(user), "password": NEW_PASSWORD}
    )
    assert response.status_code == 200


@pytest.mark.asyncio
@pytest.mark.requires_db
async def test_reset_rejects_bad_tokens_alike(client, db_session, resend):
    user = await _add_user(db_session, "bad-token@example.com")
    inactive = await _add_user(db_session, "bad-inactive@example.com", active=False)
    hashed = str(user.hashed_password)
    tokens = [
        "nonsense",
        create_access_token({"sub": str(user.id)}),
        create_password_reset_token(str(user.id), hashed, timedelta(seconds=-1)),
        create_password_reset_token(str(user.id), "an older hash"),
        create_password_reset_token(str(uuid4()), hashed),
        _reset_token(inactive),
    ]
    responses = [
        await client.post(RESET, json={"token": t, "password": NEW_PASSWORD})
        for t in tokens
    ]
    assert {(r.status_code, r.text) for r in responses} == {
        (400, '{"detail":"This reset link is invalid or has expired"}')
    }
    assert resend.requests == []


@pytest.mark.asyncio
@pytest.mark.requires_db
async def test_reset_token_cannot_open_a_session(client, db_session):
    user = await _add_user(db_session, "not-session@example.com")
    token = _reset_token(user)
    me = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert me.status_code == 401


@pytest.mark.asyncio
@pytest.mark.requires_db
async def test_reset_ends_open_sessions(client, db_session, resend):
    user = await _add_user(db_session, "sessions@example.com")
    session = create_session_token(str(user.id), str(user.hashed_password))
    headers = {"Authorization": f"Bearer {session}"}
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200

    reset = await client.post(
        RESET, json={"token": _reset_token(user), "password": NEW_PASSWORD}
    )
    assert reset.status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "sessions@example.com", "password": NEW_PASSWORD},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200


@pytest.mark.asyncio
@pytest.mark.requires_db
async def test_deactivated_account_loses_its_session(client, db_session):
    user = await _add_user(db_session, "deactivated@example.com", active=False)
    session = create_session_token(str(user.id), str(user.hashed_password))
    me = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {session}"}
    )
    assert me.status_code == 401


@pytest.mark.asyncio
@pytest.mark.requires_db
async def test_session_token_without_a_password_binding_is_refused(client, db_session):
    user = await _add_user(db_session, "unbound@example.com")
    token = create_access_token({"sub": str(user.id)})
    me = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert me.status_code == 401


@pytest.mark.asyncio
@pytest.mark.requires_db
async def test_reset_uses_the_register_password_rule(client):
    reset = await client.post(RESET, json={"token": "x", "password": "short"})
    register = await client.post(
        "/api/v1/auth/register", json={"email": "a@example.com", "password": "short"}
    )
    assert reset.status_code == register.status_code == 422
    assert reset.json()["detail"][0]["msg"] == register.json()["detail"][0]["msg"]


@pytest.mark.asyncio
@pytest.mark.requires_db
async def test_reset_endpoints_ignore_a_stale_session_cookie(client, background_db):
    """No CSRF header: a leftover cookie must not block someone locked out."""
    client.cookies.set(ACCESS_TOKEN_COOKIE_NAME, "stale")
    forgot = await client.post(FORGOT, json={"email": "nobody@example.com"})
    assert forgot.status_code == 202
    reset = await client.post(RESET, json={"token": "x", "password": NEW_PASSWORD})
    assert reset.status_code == 400
    # The exemption is only for the listed paths.
    logout = await client.post("/api/v1/auth/logout")
    assert logout.status_code == 403


@pytest.mark.asyncio
@pytest.mark.requires_db
async def test_two_simultaneous_resets_cannot_both_succeed(db_engine, monkeypatch):
    """Real, separate connections, with both requests past the token check."""
    from apps.api.app.database import get_db
    from apps.api.app.main import app
    from apps.api.app.routers import auth as auth_router

    sessions = async_sessionmaker(db_engine, expire_on_commit=False)

    async def real_get_db():
        async with sessions() as session, session.begin():
            yield session

    # Hashing sits between the check and the update. Holding both requests
    # there until each has passed the check makes the race happen every run.
    barrier = asyncio.Barrier(2)

    async def hash_together(func, *args):
        await barrier.wait()
        return func(*args)

    async with sessions() as session:
        user = await _add_user(session, "race@example.com")

    monkeypatch.setattr(auth_router.asyncio, "to_thread", hash_together)
    app.dependency_overrides[get_db] = real_get_db
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://test"
        ) as client:
            passwords = ["first-password", "second-password"]
            responses = await asyncio.wait_for(
                asyncio.gather(
                    *(
                        client.post(
                            RESET, json={"token": _reset_token(user), "password": p}
                        )
                        for p in passwords
                    )
                ),
                timeout=20,
            )
        codes = [r.status_code for r in responses]
        assert sorted(codes) == [200, 400]
        async with sessions() as session:
            stored = await session.scalar(
                select(User.hashed_password).where(User.id == user.id)
            )
        assert verify_password(passwords[codes.index(200)], str(stored))
    finally:
        app.dependency_overrides.clear()
        async with sessions() as session, session.begin():
            await session.execute(delete(User).where(User.id == user.id))


# --- Email content ---------------------------------------------------------

URL = "https://app.example.com/reset-password#token=abc.def.ghi"


@pytest.mark.parametrize(
    "email", [password_reset_email(URL, 30), password_changed_email(URL)]
)
def test_email_structure(email):
    assert '<html lang="en"' in email.html
    assert f"<title>{email.subject}</title>" in email.html
    assert email.html.count('class="btn-label"') == 1
    assert email.html.count(f'href="{URL}"') == 2  # button and printed link
    assert f">{URL}</a>" in email.html
    assert URL in email.text
    assert "<" not in email.text
    assert "max-width:600px" in email.html
    assert "prefers-color-scheme: dark" in email.html
    assert "<img" not in email.html
    assert "\u2014" not in unescape(email.html) + email.text
    # Invisible filler after the preheader reads as hidden text to spam filters.
    assert not re.search("[\u034f\u2007\u200b-\u200d]", unescape(email.html))


def test_reset_email_says_when_it_expires_and_what_to_do_if_unexpected():
    email = password_reset_email(URL, 30)
    for part in (email.html, email.text):
        assert "expires in 30 minutes" in part
        assert "If you did not ask for this, ignore this email" in part


def test_email_escapes_the_url():
    email = password_reset_email('https://x.test/"><script>alert(1)</script>', 30)
    assert "<script" not in email.html


def _contrast(a: str, b: str) -> float:
    def luminance(color: str) -> float:
        channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (
            c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
            for c in channels
        )
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize(
    ("text", "background"),
    [
        # light: heading on page, body, muted and link on card, button label
        ("#241127", "#f6f3f7"),
        ("#241127", "#fdfcfd"),
        ("#583c5d", "#fdfcfd"),
        ("#9d3407", "#fdfcfd"),
        ("#ffffff", "#9d3407"),
        # dark: the same pairs
        ("#f3ecf3", "#160c18"),
        ("#f3ecf3", "#221424"),
        ("#c0aec2", "#221424"),
        ("#fc8e40", "#221424"),
        ("#1a0c1d", "#fc8e40"),
    ],
)
def test_email_colours_meet_contrast(text, background):
    html = password_reset_email(URL, 30).html
    assert text in html and background in html
    assert _contrast(text, background) >= 4.5
