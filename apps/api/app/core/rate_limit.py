"""
Rate limiting dependency using Redis.
Implements a fixed window algorithm.
"""

import ipaddress
import logging
import os

from fastapi import HTTPException, Request, status
from redis.asyncio import Redis

from apps.api.app.config import get_settings
from packages.core.cache import get_redis_client

logger = logging.getLogger(__name__)


def _valid_ip(value: str | None) -> str | None:
    """The value as an IP string, or None if it is not one."""
    if not value:
        return None
    candidate = value.split(",")[0].strip()
    try:
        ipaddress.ip_address(candidate)
    except ValueError:
        return None
    return candidate


def get_client_ip(request: Request) -> str:
    """
    Get the client IP the rate limiter buckets on.

    Behind a proxy (Vercel, Railway, nginx) the socket address is the proxy, so
    proxy headers are read when TRUST_PROXY_HEADERS is on, preferring values a
    client cannot choose.
    """
    settings = get_settings()

    if settings.TRUST_PROXY_HEADERS:
        # Vercel sets this itself and clients cannot override it, but only on
        # Vercel: anywhere else it is just a header the client chose.
        if os.getenv("VERCEL"):
            vercel_ip = _valid_ip(request.headers.get("x-vercel-forwarded-for"))
            if vercel_ip:
                return vercel_ip

        # X-Forwarded-For is "client-supplied..., added-by-our-proxy". Behind
        # one proxy hop only the rightmost entry was written by infrastructure
        # we trust; anything to its left can be forged.
        forwarded_for = request.headers.get("X-Forwarded-For")
        if forwarded_for:
            client_ip = _valid_ip(forwarded_for.split(",")[-1])
            if client_ip:
                return client_ip

        # Fallback to X-Real-IP (used by some proxies)
        real_ip = _valid_ip(request.headers.get("X-Real-IP"))
        if real_ip:
            return real_ip

    # Direct connection IP (or fallback)
    return request.client.host if request.client else "unknown"


async def _count_hit(redis: Redis, key: str, seconds: int) -> int:
    """Count one hit on key in a fixed window and return the running total."""
    # EXPIRE NX sets the expiry only when the key has none, so steady traffic
    # cannot push it back, and a key left without a TTL (a crash between the
    # two calls) heals on the next request instead of locking the client out
    # for good.
    count = await redis.incr(key)
    await redis.expire(key, seconds, nx=True)
    return int(count)


async def allow_hit(key: str, times: int, seconds: int) -> bool:
    """
    Count one hit on an arbitrary key and say whether it is within the limit.

    For limits that must not show in the response. Follows
    RATE_LIMITER_FAIL_CLOSED when Redis is unavailable, like RateLimiter.
    """
    fail_open = not get_settings().RATE_LIMITER_FAIL_CLOSED
    redis = get_redis_client()
    if not redis:
        logger.warning("Redis not available for rate limiting.")
        return fail_open
    try:
        return await _count_hit(redis, f"rate_limit:{key}", seconds) <= times
    except Exception as e:
        logger.error(f"Rate limiting error: {e}")
        return fail_open


class RateLimiter:
    """
    Dependency for rate limiting requests based on client IP.
    Uses Redis to track request counts.
    """

    def __init__(self, times: int = 100, seconds: int = 60):
        self.times = times
        self.seconds = seconds

    async def __call__(self, request: Request):
        settings = get_settings()
        redis = get_redis_client()
        if not redis:
            if settings.RATE_LIMITER_FAIL_CLOSED:
                # Fail closed: deny requests when Redis is unavailable
                logger.error("Redis not available for rate limiting. Denying request.")
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Rate limiting service unavailable",
                )
            else:
                # Fail open: allow requests when Redis is unavailable
                logger.warning(
                    "Redis not available for rate limiting. Allowing request."
                )
                return

        client_ip = get_client_ip(request)
        # Bucket on the route template (/clusters/{cluster_id}), not the
        # concrete path, so changing a path parameter does not reset the count.
        route = request.scope.get("route")
        route_path = getattr(route, "path", request.url.path)
        key = f"rate_limit:{client_ip}:{route_path}"

        try:
            count = await _count_hit(redis, key, self.seconds)

            if count > self.times:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Rate limit exceeded: {self.times} requests per {self.seconds} seconds",
                )

            # Optional: Add headers to response (requires Response object which isn't easy in Dependency)
            # Middleware is better for headers, but Dependency is easier for per-route application.

        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Rate limiting error: {e}")
            if settings.RATE_LIMITER_FAIL_CLOSED:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Rate limiting service unavailable",
                )
            # Fail open on error (default)
            return
