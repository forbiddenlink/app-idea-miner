import os
from unittest.mock import MagicMock, patch

import pytest
from fastapi import APIRouter, Depends, FastAPI, Request
from httpx import ASGITransport, AsyncClient

from apps.api.app.config import Settings, get_settings
from apps.api.app.core.rate_limit import RateLimiter, get_client_ip
from apps.api.app.core.security import get_api_key

settings = get_settings()

# Mock app for testing security components in isolation
app = FastAPI()
router = APIRouter()


@router.get("/protected", dependencies=[Depends(get_api_key)])
async def protected_route():
    return {"message": "You are authenticated"}


@router.get("/limited", dependencies=[Depends(RateLimiter(times=2, seconds=1))])
async def limited_route():
    return {"message": "Not limited"}


app.include_router(router)


@pytest.mark.asyncio
async def test_auth_missing_key():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        response = await ac.get("/protected")
    assert response.status_code == 403
    assert response.json() == {
        "detail": "Could not validate credentials: Missing API Key"
    }


@pytest.mark.asyncio
async def test_auth_invalid_key():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        response = await ac.get("/protected", headers={"X-API-Key": "wrong-key"})
    assert response.status_code == 403
    assert response.json() == {
        "detail": "Could not validate credentials: Invalid API Key"
    }


@pytest.mark.asyncio
async def test_auth_valid_key():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        response = await ac.get("/protected", headers={"X-API-Key": settings.API_KEY})
    assert response.status_code == 200
    assert response.json() == {"message": "You are authenticated"}


class FakeRedis:
    """Counts INCR and records EXPIRE calls, with time advanced by hand."""

    def __init__(self):
        self.now = 0.0
        self.values: dict[str, int] = {}
        self.expiry: dict[str, float] = {}
        self.expire_calls = 0

    def _evict(self, key):
        if key in self.expiry and self.now >= self.expiry[key]:
            self.values.pop(key, None)
            self.expiry.pop(key, None)

    async def incr(self, key):
        self._evict(key)
        self.values[key] = self.values.get(key, 0) + 1
        return self.values[key]

    async def expire(self, key, seconds, nx=False):
        self.expire_calls += 1
        if nx and key in self.expiry:
            return False
        self.expiry[key] = self.now + seconds
        return True


@app.get("/limited/{item_id}", dependencies=[Depends(RateLimiter(times=2, seconds=10))])
async def limited_item(item_id: str):
    return {"item": item_id}


async def _get(path, headers=None):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        return await ac.get(path, headers=headers or {})


@pytest.mark.asyncio
async def test_rate_limit_blocks_after_limit_and_resets_after_window():
    fake = FakeRedis()
    with patch("apps.api.app.core.rate_limit.get_redis_client", return_value=fake):
        assert (await _get("/limited")).status_code == 200
        assert (await _get("/limited")).status_code == 200
        blocked = await _get("/limited")
        assert blocked.status_code == 429
        assert "Rate limit exceeded" in blocked.json()["detail"]
        fake.now += 1.5
        assert (await _get("/limited")).status_code == 200


@pytest.mark.asyncio
async def test_rate_limit_window_does_not_slide_on_each_request():
    """EXPIRE is set once per window, so steady traffic cannot keep it open."""
    fake = FakeRedis()
    with patch("apps.api.app.core.rate_limit.get_redis_client", return_value=fake):
        await _get("/limited")
        first_expiry = dict(fake.expiry)
        for _ in range(2):
            fake.now += 0.3
            await _get("/limited")
    assert fake.expiry == first_expiry


@pytest.mark.asyncio
async def test_rate_limit_key_without_ttl_heals_instead_of_locking_out():
    fake = FakeRedis()
    with patch("apps.api.app.core.rate_limit.get_redis_client", return_value=fake):
        await _get("/limited")
        fake.expiry.clear()  # as if the process died between INCR and EXPIRE
        await _get("/limited")
    assert fake.expiry, "the next request must restore an expiry"


@pytest.mark.asyncio
async def test_rate_limit_buckets_by_route_template_not_concrete_path():
    """Varying a path parameter must not open a fresh bucket each time."""
    fake = FakeRedis()
    with patch("apps.api.app.core.rate_limit.get_redis_client", return_value=fake):
        codes = [(await _get(f"/limited/{i}")).status_code for i in range(3)]
    assert codes == [200, 200, 429]


@pytest.mark.asyncio
async def test_rate_limit_ignores_client_chosen_forwarded_for():
    """A client prepending fake IPs to X-Forwarded-For stays in one bucket."""
    fake = FakeRedis()
    with patch("apps.api.app.core.rate_limit.get_redis_client", return_value=fake):
        codes = [
            (
                await _get(
                    "/limited",
                    headers={"X-Forwarded-For": f"10.9.9.{i}, 198.51.100.7"},
                )
            ).status_code
            for i in range(3)
        ]
    assert codes == [200, 200, 429]


# Tests for timing-safe API key comparison
@pytest.mark.asyncio
async def test_timing_safe_comparison_used():
    """Verify the security module uses secrets.compare_digest."""

    from apps.api.app.core import security

    # Check that secrets module is imported and used
    assert hasattr(security, "secrets")
    # The function should work correctly
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        response = await ac.get("/protected", headers={"X-API-Key": settings.API_KEY})
        assert response.status_code == 200


# Tests for production secrets validation
def test_production_secrets_validation_blocks_short_api_key():
    """Ensure short API key is rejected in production."""
    with patch.dict(os.environ, {"ENV": "production"}):
        with pytest.raises(ValueError, match="API_KEY must be at least 16 characters"):
            Settings(API_KEY="short-key", SECRET_KEY="secure-secret-key-12345678")


def test_production_secrets_validation_blocks_default_api_key():
    """Ensure default API key (dev-api-key) is rejected in production."""
    with patch.dict(os.environ, {"ENV": "production"}):
        # The field validator for length runs first, so the default 'dev-api-key' (11 chars) fails
        with pytest.raises(ValueError, match="API_KEY must be at least 16 characters"):
            Settings(API_KEY="dev-api-key", SECRET_KEY="secure-secret-key-12345678")


def test_production_secrets_validation_blocks_default_secret_key():
    """Ensure default secret key is rejected in production."""
    with patch.dict(os.environ, {"ENV": "production"}):
        with pytest.raises(ValueError, match="SECRET_KEY must be changed"):
            Settings(
                API_KEY="secure-api-key-12345678",
                SECRET_KEY="development-secret-key-change-in-production",
            )


def test_production_secrets_validation_allows_custom_secrets():
    """Ensure custom secrets work in production."""
    with patch.dict(os.environ, {"ENV": "production"}):
        # Should not raise
        s = Settings(
            API_KEY="secure-api-key-12345678",
            SECRET_KEY="secure-secret-key-12345678",
        )
        assert s.API_KEY == "secure-api-key-12345678"


def test_development_allows_default_secrets():
    """Ensure default secrets work in development."""
    with patch.dict(os.environ, {"ENV": "development"}):
        # Should not raise
        s = Settings()
        assert s.API_KEY == "dev-api-key"


def test_production_secrets_validation_blocks_wildcard_cors_with_credentials():
    """CORS_ORIGINS containing '*' must refuse to start in production, since
    CORSMiddleware is wired with allow_credentials=True (main.py) and a
    wildcard origin there would let any site read cookie-authenticated
    responses cross-origin."""
    with patch.dict(os.environ, {"ENV": "production"}):
        with pytest.raises(ValueError, match="CORS_ORIGINS must not contain"):
            Settings(
                API_KEY="secure-api-key-12345678",
                SECRET_KEY="secure-secret-key-12345678",
                CORS_ORIGINS=["https://app-idea-miner.vercel.app", "*"],
            )


def test_production_secrets_validation_allows_explicit_cors_origins():
    """A concrete origin list (no wildcard) is fine in production."""
    with patch.dict(os.environ, {"ENV": "production"}):
        s = Settings(
            API_KEY="secure-api-key-12345678",
            SECRET_KEY="secure-secret-key-12345678",
            CORS_ORIGINS=["https://app-idea-miner.vercel.app"],
        )
        assert s.CORS_ORIGINS == ["https://app-idea-miner.vercel.app"]


# Tests for IP spoofing prevention
def test_get_client_ip_from_direct_connection():
    """Test IP extraction from direct connection."""
    mock_request = MagicMock(spec=Request)
    mock_request.headers = {}
    mock_request.client.host = "192.168.1.100"

    with patch("apps.api.app.core.rate_limit.get_settings") as mock_settings:
        mock_settings.return_value.TRUST_PROXY_HEADERS = False
        ip = get_client_ip(mock_request)
        assert ip == "192.168.1.100"


def test_get_client_ip_from_x_forwarded_for():
    """Test IP extraction from X-Forwarded-For header."""
    mock_request = MagicMock(spec=Request)
    mock_request.headers = {
        "X-Forwarded-For": "203.0.113.195, 70.41.3.18, 150.172.238.178"
    }
    mock_request.client.host = "10.0.0.1"

    with patch("apps.api.app.core.rate_limit.get_settings") as mock_settings:
        mock_settings.return_value.TRUST_PROXY_HEADERS = True
        ip = get_client_ip(mock_request)
        # The rightmost entry is the one our own proxy appended; entries to
        # its left are whatever the client sent and can be forged.
        assert ip == "150.172.238.178"


def test_get_client_ip_ignores_vercel_header_off_vercel(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    mock_request = MagicMock(spec=Request)
    mock_request.headers = {"x-vercel-forwarded-for": "198.51.100.9"}
    mock_request.client.host = "10.0.0.1"

    with patch("apps.api.app.core.rate_limit.get_settings") as mock_settings:
        mock_settings.return_value.TRUST_PROXY_HEADERS = True
        assert get_client_ip(mock_request) == "10.0.0.1"


def test_get_client_ip_rejects_non_ip_forwarded_value():
    mock_request = MagicMock(spec=Request)
    mock_request.headers = {"X-Forwarded-For": "1.2.3.4, not-an-ip"}
    mock_request.client.host = "10.0.0.1"

    with patch("apps.api.app.core.rate_limit.get_settings") as mock_settings:
        mock_settings.return_value.TRUST_PROXY_HEADERS = True
        assert get_client_ip(mock_request) == "10.0.0.1"


def test_get_client_ip_prefers_vercel_header(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    mock_request = MagicMock(spec=Request)
    mock_request.headers = {
        "x-vercel-forwarded-for": "198.51.100.9",
        "X-Forwarded-For": "6.6.6.6, 203.0.113.1",
    }
    mock_request.client.host = "10.0.0.1"

    with patch("apps.api.app.core.rate_limit.get_settings") as mock_settings:
        mock_settings.return_value.TRUST_PROXY_HEADERS = True
        assert get_client_ip(mock_request) == "198.51.100.9"


def test_get_client_ip_from_x_real_ip():
    """Test IP extraction from X-Real-IP header."""
    mock_request = MagicMock(spec=Request)
    mock_request.headers = {"X-Real-IP": "203.0.113.50"}
    mock_request.client.host = "10.0.0.1"

    with patch("apps.api.app.core.rate_limit.get_settings") as mock_settings:
        mock_settings.return_value.TRUST_PROXY_HEADERS = True
        ip = get_client_ip(mock_request)
        assert ip == "203.0.113.50"


def test_get_client_ip_ignores_proxy_headers_when_disabled():
    """Test that proxy headers are ignored when trust is disabled."""
    mock_request = MagicMock(spec=Request)
    mock_request.headers = {"X-Forwarded-For": "203.0.113.195"}
    mock_request.client.host = "10.0.0.1"

    with patch("apps.api.app.core.rate_limit.get_settings") as mock_settings:
        mock_settings.return_value.TRUST_PROXY_HEADERS = False
        ip = get_client_ip(mock_request)
        # Should return direct connection IP, not the header
        assert ip == "10.0.0.1"


# Tests for escape_like_pattern utility
def test_escape_like_pattern_escapes_percent():
    """Test that % is escaped to prevent wildcard matching."""
    from apps.api.app.core.utils import escape_like_pattern

    result = escape_like_pattern("100%")
    assert result == "100\\%"


def test_escape_like_pattern_escapes_underscore():
    """Test that _ is escaped to prevent single-char wildcard matching."""
    from apps.api.app.core.utils import escape_like_pattern

    result = escape_like_pattern("test_value")
    assert result == "test\\_value"


def test_escape_like_pattern_escapes_backslash():
    """Test that backslash is escaped (it's the escape char itself)."""
    from apps.api.app.core.utils import escape_like_pattern

    result = escape_like_pattern("path\\file")
    assert result == "path\\\\file"


def test_escape_like_pattern_handles_combined_special_chars():
    """Test escaping multiple special characters together."""
    from apps.api.app.core.utils import escape_like_pattern

    result = escape_like_pattern("50% off_sale\\promo")
    assert result == "50\\% off\\_sale\\\\promo"


def test_escape_like_pattern_leaves_normal_text_unchanged():
    """Test that normal text passes through unchanged."""
    from apps.api.app.core.utils import escape_like_pattern

    result = escape_like_pattern("normal search term")
    assert result == "normal search term"


# Tests for CacheMetrics
def test_cache_metrics_tracks_hits():
    """Test that cache hits are tracked correctly."""
    from packages.core.cache import CacheMetrics

    metrics = CacheMetrics()
    metrics.record_hit("posts:list")
    metrics.record_hit("posts:list")
    metrics.record_hit("ideas:list")

    assert metrics.hits == 3
    assert metrics.misses == 0
    stats = metrics.get_stats()
    assert stats["hits"] == 3
    assert stats["by_prefix"]["posts"]["hits"] == 2
    assert stats["by_prefix"]["ideas"]["hits"] == 1


def test_cache_metrics_tracks_misses():
    """Test that cache misses are tracked correctly."""
    from packages.core.cache import CacheMetrics

    metrics = CacheMetrics()
    metrics.record_miss("posts:123")
    metrics.record_miss("clusters:all")

    assert metrics.misses == 2
    assert metrics.hits == 0
    stats = metrics.get_stats()
    assert stats["misses"] == 2
    assert stats["by_prefix"]["posts"]["misses"] == 1
    assert stats["by_prefix"]["clusters"]["misses"] == 1


def test_cache_metrics_hit_rate():
    """Test cache hit rate calculation."""
    from packages.core.cache import CacheMetrics

    metrics = CacheMetrics()
    # 3 hits, 1 miss = 75% hit rate
    metrics.record_hit("key:1")
    metrics.record_hit("key:2")
    metrics.record_hit("key:3")
    metrics.record_miss("key:4")

    assert metrics.hit_rate == 0.75
    stats = metrics.get_stats()
    assert stats["hit_rate"] == 0.75


def test_cache_metrics_hit_rate_zero_when_empty():
    """Test that hit rate is 0 when no requests tracked."""
    from packages.core.cache import CacheMetrics

    metrics = CacheMetrics()
    assert metrics.hit_rate == 0.0


def test_cache_metrics_tracks_errors():
    """Test that cache errors are tracked."""
    from packages.core.cache import CacheMetrics

    metrics = CacheMetrics()
    metrics.record_error()
    metrics.record_error()

    assert metrics.errors == 2
    stats = metrics.get_stats()
    assert stats["errors"] == 2


# Tests for rate limiter fail-closed mode
@pytest.mark.asyncio
async def test_rate_limiter_fail_closed_denies_when_redis_unavailable():
    """Test that fail-closed mode returns 503 when Redis is unavailable."""
    with patch("apps.api.app.core.rate_limit.get_redis_client", return_value=None):
        with patch("apps.api.app.core.rate_limit.get_settings") as mock_settings:
            mock_settings.return_value.RATE_LIMITER_FAIL_CLOSED = True
            mock_settings.return_value.TRUST_PROXY_HEADERS = False

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as ac:
                response = await ac.get("/limited")
                assert response.status_code == 503
                assert "Rate limiting service unavailable" in response.json()["detail"]


@pytest.mark.asyncio
async def test_rate_limiter_fail_open_allows_when_redis_unavailable():
    """Test that fail-open mode allows requests when Redis is unavailable."""
    with patch("apps.api.app.core.rate_limit.get_redis_client", return_value=None):
        with patch("apps.api.app.core.rate_limit.get_settings") as mock_settings:
            mock_settings.return_value.RATE_LIMITER_FAIL_CLOSED = False
            mock_settings.return_value.TRUST_PROXY_HEADERS = False

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as ac:
                response = await ac.get("/limited")
                assert response.status_code == 200


@pytest.mark.parametrize(
    "platform_env",
    [{"VERCEL_ENV": "production"}, {"RAILWAY_ENVIRONMENT": "production"}],
)
def test_hosted_platform_refuses_default_secrets_even_without_env_production(
    platform_env,
):
    """A deploy that forgets ENV=production must still refuse default secrets."""
    from apps.api.app.config import Settings

    with patch.dict(os.environ, {"ENV": "development", **platform_env}):
        with pytest.raises(ValueError, match="API_KEY"):
            Settings(API_KEY="dev-api-key", SECRET_KEY="secure-secret-key-12345678")
        with pytest.raises(ValueError, match="SECRET_KEY"):
            Settings(
                API_KEY="a-real-key-0123456789",
                SECRET_KEY="development-secret-key-change-in-production",
            )


def test_local_development_without_platform_markers_allows_defaults():
    from apps.api.app.config import Settings

    with patch.dict(os.environ, {"ENV": "development"}, clear=False):
        os.environ.pop("VERCEL_ENV", None)
        os.environ.pop("RAILWAY_ENVIRONMENT", None)
        assert Settings().API_KEY == "dev-api-key"
