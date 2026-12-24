"""
Password-reset emails. Both functions run as background tasks, after the
response, so a failure here can only be logged.
"""

import hashlib
import hmac
import logging
import time

from sqlalchemy import select

from apps.api.app.config import get_settings
from apps.api.app.core.auth import (
    RESET_TOKEN_EXPIRE_MINUTES,
    create_password_reset_token,
    password_fingerprint,
)
from apps.api.app.core.rate_limit import allow_hit
from apps.api.app.database import AsyncSessionLocal
from apps.api.app.services.email_service import send_email
from apps.api.app.services.email_templates import (
    password_changed_email,
    password_reset_email,
)
from packages.core.models import User

logger = logging.getLogger(__name__)

# Per address, whatever IP the requests come from.
EMAIL_LIMIT_TIMES = 3
EMAIL_LIMIT_SECONDS = 15 * 60

# One reset email per account in each window, enforced by Resend's idempotency
# key. It still holds when Redis is down and the limit above fails open.
SEND_WINDOW_SECONDS = 5 * 60


def _app_url(path: str) -> str:
    return f"{get_settings().APP_BASE_URL.rstrip('/')}{path}"


async def send_reset_link(email: str) -> None:
    """Email a reset link if the address belongs to an active account."""
    try:
        # Keyed hash, so Redis never holds the address.
        email_key = hmac.new(
            get_settings().SECRET_KEY.encode(), email.encode(), hashlib.sha256
        ).hexdigest()
        if not await allow_hit(
            f"password-reset:{email_key}", EMAIL_LIMIT_TIMES, EMAIL_LIMIT_SECONDS
        ):
            logger.warning("Password reset email not sent: per-address limit")
            return

        async with AsyncSessionLocal() as db:
            user = await db.scalar(select(User).where(User.email == email))
        if user is None or not bool(user.is_active):
            return

        hashed_password = str(user.hashed_password)
        token = create_password_reset_token(str(user.id), hashed_password)
        window = int(time.time() // SEND_WINDOW_SECONDS)
        await send_email(
            str(user.email),
            # A fragment never reaches server logs or a Referer header.
            password_reset_email(
                _app_url(f"/reset-password#token={token}"), RESET_TOKEN_EXPIRE_MINUTES
            ),
            f"password-reset/{password_fingerprint(hashed_password)}/{window}",
        )
    except Exception as e:
        # Type only: a database error message can quote the address.
        logger.error(f"Password reset email failed: {type(e).__name__}")


async def send_password_changed_notice(user_id: str, email: str, new_hash: str) -> None:
    """Tell the account owner that the password was changed."""
    sent = await send_email(
        email,
        password_changed_email(_app_url("/forgot-password")),
        f"password-changed/{password_fingerprint(new_hash)}",
    )
    if not sent:
        logger.error(f"Password change notice not sent for user {user_id}")
