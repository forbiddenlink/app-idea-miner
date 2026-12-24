"""
Authentication endpoints: register, login, password reset, and current-user.
"""

import asyncio
import hmac
import logging
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Response,
    status,
)
from pydantic import AfterValidator, BaseModel, EmailStr
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.core.auth import (
    clear_auth_cookies,
    create_session_token,
    decode_password_reset_token,
    get_current_user_id,
    get_password_hash,
    password_fingerprint,
    set_auth_cookies,
    verify_password,
)
from apps.api.app.core.rate_limit import RateLimiter
from apps.api.app.database import get_db
from apps.api.app.services.password_reset_service import (
    send_password_changed_notice,
    send_reset_link,
)
from packages.core.models import User

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Auth"])

# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------


def password_strength(v: str) -> str:
    if len(v) < 8:
        raise ValueError("Password must be at least 8 characters")
    return v


NewPassword = Annotated[str, AfterValidator(password_strength)]


class RegisterRequest(BaseModel):
    email: EmailStr
    password: NewPassword


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    password: NewPassword


class MessageResponse(BaseModel):
    message: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserResponse(BaseModel):
    id: UUID
    email: str
    is_active: bool
    is_admin: bool

    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED
)
async def register(
    body: RegisterRequest,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db, scope="function")],
    _: Annotated[None, Depends(RateLimiter(times=5, seconds=60))],
):
    """
    Register a new user, set the session as an httpOnly cookie, and also
    return it in the response body for non-browser (Bearer-token) callers.
    """
    normalized_email = body.email.lower().strip()
    existing = await db.scalar(select(User).where(User.email == normalized_email))
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email address already registered",
        )
    user = User(
        email=normalized_email,
        hashed_password=await asyncio.to_thread(get_password_hash, body.password),
    )
    db.add(user)
    await db.flush()
    token = create_session_token(str(user.id), str(user.hashed_password))
    set_auth_cookies(response, token)
    return TokenResponse(access_token=token)


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db, scope="function")],
    _: Annotated[None, Depends(RateLimiter(times=10, seconds=60))],
):
    """
    Authenticate with email/password, set the session as an httpOnly
    cookie, and also return it in the response body for non-browser
    (Bearer-token) callers.
    """
    normalized_email = body.email.lower().strip()
    user = await db.scalar(select(User).where(User.email == normalized_email))
    # bcrypt takes ~100 ms of CPU; a thread keeps other requests moving.
    if not user or not await asyncio.to_thread(
        verify_password, body.password, str(user.hashed_password)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not bool(user.is_active):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated",
        )
    token = create_session_token(str(user.id), str(user.hashed_password))
    set_auth_cookies(response, token)
    return TokenResponse(access_token=token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(response: Response) -> None:
    """
    Clear the session and CSRF cookies. Always succeeds (idempotent) even
    if there was no active cookie session, since a Bearer-token caller has
    nothing here to clear and that's not an error.
    """
    clear_auth_cookies(response)


@router.post(
    "/forgot-password",
    response_model=MessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def forgot_password(
    body: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    _: Annotated[None, Depends(RateLimiter(times=5, seconds=60))],
):
    """
    Email a password-reset link if the address has an active account.

    The account lookup and the send both run after the response, so neither
    its content nor its timing shows whether the account exists.
    """
    background_tasks.add_task(send_reset_link, body.email.lower().strip())
    return MessageResponse(
        message="If that address has an account, a reset link is on its way."
    )


@router.post("/reset-password", response_model=MessageResponse)
async def reset_password(
    body: ResetPasswordRequest,
    background_tasks: BackgroundTasks,
    db: Annotated[AsyncSession, Depends(get_db, scope="function")],
    _: Annotated[None, Depends(RateLimiter(times=10, seconds=60))],
):
    """Set a new password from an emailed token. Does not start a session."""
    invalid_link = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="This reset link is invalid or has expired",
    )
    claims = decode_password_reset_token(body.token)
    if claims is None:
        raise invalid_link
    user_id, fingerprint = claims

    user = await db.scalar(select(User).where(User.id == user_id))
    if user is None or not bool(user.is_active):
        raise invalid_link
    old_hash = str(user.hashed_password)
    if not hmac.compare_digest(password_fingerprint(old_hash), fingerprint):
        raise invalid_link

    new_hash = await asyncio.to_thread(get_password_hash, body.password)
    # Conditional on the old hash: of two requests racing on one token, the
    # second matches no row.
    updated_id = await db.scalar(
        update(User)
        .where(
            User.id == user.id,
            User.hashed_password == old_hash,
            User.is_active.is_(True),
        )
        .values(hashed_password=new_hash)
        .returning(User.id)
    )
    if updated_id is None:
        raise invalid_link

    background_tasks.add_task(
        send_password_changed_notice, user_id, str(user.email), new_hash
    )
    return MessageResponse(message="Your password was changed.")


@router.get("/me", response_model=UserResponse)
async def me(
    user_id: Annotated[str, Depends(get_current_user_id)],
    db: Annotated[AsyncSession, Depends(get_db, scope="function")],
):
    """Return the currently authenticated user."""
    user = await db.scalar(select(User).where(User.id == user_id))
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    return user
