"""
Transactional email content: HTML plus a plain-text part.

Colours are the web app's theme tokens (apps/web/src/index.css) as hex, because
email clients do not support CSS variables. Light values are inline; the dark
values are in a media query for clients that support one.
"""

from dataclasses import dataclass
from html import escape

FONT = "'DM Sans','Avenir Next','Segoe UI',Helvetica,Arial,sans-serif"


@dataclass(frozen=True)
class EmailContent:
    subject: str
    html: str
    text: str


def _render(
    *,
    subject: str,
    preheader: str,
    heading: str,
    intro: list[str],
    button_label: str,
    url: str,
    outro: list[str],
) -> EmailContent:
    """Lay out one message with one button. Every argument is plain text."""

    def paragraphs(items: list[str]) -> str:
        return "\n".join(
            '<p class="fg" style="margin:0 0 16px;font-size:16px;line-height:24px;'
            f'color:#241127;">{escape(item)}</p>'
            for item in items
        )

    safe_url = escape(url)
    html = f"""<!DOCTYPE html>
<html lang="en" dir="ltr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="supported-color-schemes" content="light dark">
<title>{escape(subject)}</title>
<style>
:root {{ color-scheme: light dark; supported-color-schemes: light dark; }}
@media (prefers-color-scheme: dark) {{
  .bg {{ background-color: #160c18 !important; }}
  .card {{ background-color: #221424 !important; border-color: #423144 !important; }}
  .fg {{ color: #f3ecf3 !important; }}
  .muted {{ color: #c0aec2 !important; }}
  .link {{ color: #fc8e40 !important; }}
  .btn {{ background-color: #fc8e40 !important; }}
  .btn-label {{ color: #1a0c1d !important; }}
}}
</style>
</head>
<body class="bg" style="margin:0;padding:0;background-color:#f6f3f7;font-family:{FONT};">
<div style="display:none;max-height:0;overflow:hidden;">{escape(preheader)}{"&#8199;&#847;" * 60}</div>
<table role="presentation" class="bg" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#f6f3f7" style="background-color:#f6f3f7;">
<tr><td align="center" style="padding:32px 16px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:600px;font-family:{FONT};">
<tr><td class="fg" align="center" style="padding:0 0 24px;font-size:20px;line-height:28px;font-weight:700;color:#241127;"><span aria-hidden="true">&#128161;</span> App-Idea Miner</td></tr>
<tr><td class="card" bgcolor="#fdfcfd" style="padding:32px 24px;background-color:#fdfcfd;border:1px solid #d6cad8;border-radius:8px;">
<h1 class="fg" style="margin:0 0 16px;font-size:24px;line-height:32px;font-weight:700;color:#241127;">{escape(heading)}</h1>
{paragraphs(intro)}
<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:8px 0 24px;">
<tr><td class="btn" align="center" bgcolor="#9d3407" style="background-color:#9d3407;border-radius:6px;"><a class="btn-label" href="{safe_url}" style="display:inline-block;padding:12px 24px;font-size:16px;line-height:24px;font-weight:600;color:#ffffff;text-decoration:none;">{escape(button_label)}</a></td></tr>
</table>
{paragraphs(outro)}
<p class="muted" style="margin:0;font-size:14px;line-height:20px;color:#583c5d;">If the button does not work, copy this link into your browser:<br><a class="link" href="{safe_url}" style="color:#9d3407;word-break:break-all;">{safe_url}</a></p>
</td></tr>
</table>
</td></tr>
</table>
</body>
</html>
"""
    text = "\n\n".join(
        ["App-Idea Miner", heading, *intro, f"{button_label}:\n{url}", *outro]
    )
    return EmailContent(subject=subject, html=html, text=text + "\n")


def password_reset_email(reset_url: str, expires_minutes: int) -> EmailContent:
    return _render(
        subject="Reset your App-Idea Miner password",
        preheader=f"Choose a new password. The link expires in {expires_minutes} minutes.",
        heading="Reset your password",
        intro=[
            "We received a request to reset the password for your App-Idea Miner account."
        ],
        button_label="Choose a new password",
        url=reset_url,
        outro=[
            f"This link expires in {expires_minutes} minutes and works once.",
            "If you did not ask for this, ignore this email. Your password stays the same.",
        ],
    )


def password_changed_email(forgot_url: str) -> EmailContent:
    return _render(
        subject="Your App-Idea Miner password was changed",
        preheader="If this was not you, reset your password now.",
        heading="Your password was changed",
        intro=[
            "The password for your App-Idea Miner account was just changed.",
            "If this was you, there is nothing more to do.",
            "If this was not you, reset your password now.",
        ],
        button_label="Reset your password",
        url=forgot_url,
        outro=[
            "Devices that were already signed in can stay signed in for up to 24 hours."
        ],
    )
