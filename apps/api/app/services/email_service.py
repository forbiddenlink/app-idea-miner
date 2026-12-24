"""
Transactional email through the Resend HTTP API.
"""

import logging

import httpx

from apps.api.app.config import get_settings
from apps.api.app.services.email_templates import EmailContent

logger = logging.getLogger(__name__)

RESEND_URL = "https://api.resend.com/emails"
REQUEST_TIMEOUT = 10.0


async def send_email(to: str, content: EmailContent, idempotency_key: str) -> bool:
    """
    Send one email. Returns True if Resend accepted it.

    Never raises for a delivery problem, and never logs the recipient, the
    content, or the provider's response body (which can repeat both).
    """
    settings = get_settings()
    api_key = settings.RESEND_API_KEY.strip()
    if not api_key:
        logger.error("RESEND_API_KEY is not set. Email not sent.")
        return False

    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            response = await client.post(
                RESEND_URL,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Idempotency-Key": idempotency_key,
                },
                json={
                    "from": settings.EMAIL_FROM,
                    "to": [to],
                    "subject": content.subject,
                    "html": content.html,
                    "text": content.text,
                },
            )
    except Exception as e:
        # Type only: the message can quote a header value.
        logger.error(f"Resend request failed: {type(e).__name__}")
        return False

    if response.status_code == 409:
        # This idempotency key was already used, so an email already went out.
        logger.info("Resend skipped a duplicate email")
        return False
    if not response.is_success:
        logger.error(f"Resend rejected an email: HTTP {response.status_code}")
        return False
    return True
