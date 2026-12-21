"""
Rate limiting dependency using Redis.
Implements a fixed window algorithm.
"""

import logging

from fastapi import HTTPException, Request, status

from apps.api.app.config import get_settings
from packages.core.cache import get_redis_client

logger = logging.getLogger(__name__)


def get_client_ip(request: Request) -> str:
    """
    Get the client IP the rate limiter buckets on.

    Behind a proxy (Vercel, Railway, nginx) the socket address is the proxy, so
    proxy headers are read when TRUST_PROXY_HEADERS is on, preferring values a
    client cannot choose.
    """
    settings = get_settings()

    if settings.TRUST_PROXY_HEADERS:
        # Vercel sets this itself and clients cannot override it.
        vercel_ip = request.headers.get("x-vercel-forwarded-for")
        if vercel_ip:
            return vercel_ip.split(",")[0].strip()

        # X-Forwarded-For is "client-supplied..., added-by-our-proxy". Only the
        # rightmost entry was written by infrastructure we trust; anything to
        # its left is whatever the client sent and can be forged.
        forwarded_for = request.headers.get("X-Forwarded-For")
        if forwarded_for:
            client_ip = forwarded_for.split(",")[-1].strip()
            if client_ip:
                return client_ip

        # Fallback to X-Real-IP (used by some proxies)
        real_ip = request.headers.get("X-Real-IP")
        if real_ip:
            return real_ip.strip()

    # Direct connection IP (or fallback)
    return request.client.host if request.client else "unknown"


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
            # Fixed window: the expiry is set only when the window opens, so
            # steady traffic cannot keep pushing it back.
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, self.seconds)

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
