"""Database URL handling with no import-time side effects (safe for Alembic)."""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def _normalize_for_asyncpg(url: str) -> tuple[str, dict]:
    """
    Make a libpq-style connection string safe for the asyncpg driver.

    Neon/managed Postgres issue URLs like
    `postgresql://.../db?sslmode=require&channel_binding=require`. asyncpg does
    not accept `sslmode`/`channel_binding` as query params, and forwarding the
    raw `sslmode` value is fragile (asyncpg validates the string against a
    fixed list). So when those params are present we STRIP all SSL-related
    query params from the URL, force the `postgresql+asyncpg://` scheme, and
    request TLS unambiguously via ``connect_args={"ssl": True}`` (asyncpg's
    default verified SSL context — what Neon needs).

    Guarded: URLs without `sslmode`/`channel_binding` are returned byte-for-byte
    unchanged with no connect_args, so an already-clean URL (e.g. the working
    prod value) is untouched.
    """
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    ssl_keys = {"sslmode", "channel_binding", "ssl"}
    if not (ssl_keys & {key for key, _ in query}):
        return url, {}
    scheme = (
        "postgresql+asyncpg"
        if parts.scheme in ("postgres", "postgresql")
        else parts.scheme
    )
    pairs = [(key, value) for key, value in query if key not in ssl_keys]
    clean = urlunsplit(
        (scheme, parts.netloc, parts.path, urlencode(pairs), parts.fragment)
    )
    return clean, {"ssl": True}
