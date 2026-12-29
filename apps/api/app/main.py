"""
App-Idea Miner - FastAPI Application
Main application entry point with routes, middleware, and configuration.
"""

import asyncio
import logging
from contextlib import asynccontextmanager

import redis.asyncio as aioredis
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.middleware.base import BaseHTTPMiddleware

from apps.api.app.config import get_settings
from apps.api.app.core.auth import verify_csrf_token
from apps.api.app.core.browser_key import ServerSideApiKeyMiddleware
from apps.api.app.core.logging_middleware import RequestLoggingMiddleware
from apps.api.app.database import get_engine
from apps.api.app.schemas.common import HealthResponse
from packages.core.cache import set_redis_client

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan context manager.
    Handles startup and shutdown events.

    Gracefully handles missing database/redis for serverless environments.
    """
    import os

    is_serverless = os.getenv("VERCEL", "") == "1"
    has_database = bool(os.getenv("DATABASE_URL"))
    # Support both standard Redis and Upstash Redis (TLS-based, for serverless)
    redis_url = os.getenv("UPSTASH_REDIS_URL") or os.getenv("REDIS_URL")
    has_redis = bool(redis_url)

    logger.info("Starting App-Idea Miner API...")
    logger.info(f"Environment: {'Vercel Serverless' if is_serverless else 'Standard'}")

    if has_database:
        logger.info(
            f"Database URL: {settings.DATABASE_URL.split('@')[-1]}"
        )  # Hide credentials
    else:
        logger.warning("DATABASE_URL not set - database features disabled")

    logger.info(f"CORS Origins: {settings.CORS_ORIGINS}")

    redis_client = None

    if has_redis:
        try:
            is_upstash = redis_url.startswith("rediss://")
            redis_client = await aioredis.from_url(
                redis_url,
                encoding="utf-8",
                decode_responses=False,  # We'll handle JSON encoding
            )
            await redis_client.ping()
            set_redis_client(redis_client)
            redis_type = "Upstash Redis (TLS)" if is_upstash else "Redis"
            logger.info(f"{redis_type} client initialized for caching")
        except Exception as e:
            logger.warning(f"Failed to connect to Redis: {e}. Caching disabled.")
    else:
        logger.warning("No Redis URL configured - caching disabled")

    yield

    logger.info("Shutting down App-Idea Miner API...")

    if has_database:
        try:
            await get_engine().dispose()
            logger.info("Database connections closed")
        except Exception as e:
            logger.warning(f"Error closing database connections: {e}")

    if redis_client:
        await redis_client.close()
        logger.info("Redis connection closed")


app = FastAPI(
    title="App-Idea Miner API",
    description="Intelligent opportunity detection platform for discovering validated app ideas",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

# GZip compression middleware (70% size reduction on JSON responses)
app.add_middleware(
    GZipMiddleware,
    minimum_size=1000,  # Only compress responses > 1KB
    compresslevel=6,  # Balanced speed/compression (1-9)
)


# Security headers middleware
class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add security headers to all responses."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)

        # Prevent MIME type sniffing
        response.headers["X-Content-Type-Options"] = "nosniff"

        # Prevent clickjacking
        response.headers["X-Frame-Options"] = "DENY"

        # XSS protection (legacy, but still useful for older browsers)
        response.headers["X-XSS-Protection"] = "1; mode=block"

        # Referrer policy
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

        # Permissions policy (formerly Feature-Policy)
        response.headers["Permissions-Policy"] = (
            "accelerometer=(), camera=(), geolocation=(), gyroscope=(), "
            "magnetometer=(), microphone=(), payment=(), usb=()"
        )

        # Content Security Policy (allow API responses, restrict everything else)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'none'; "
            "style-src 'none'; "
            "img-src 'none'; "
            "frame-ancestors 'none'"
        )

        # HSTS - enforce HTTPS (1 year, include subdomains)
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains; preload"
        )

        return response


# CSRF protection for cookie-authenticated state-changing requests. A
# global middleware, not a per-route dependency, so no future mutating
# route can accidentally ship without CSRF coverage — the exact gap a
# route-by-route opt-in would risk.
class CSRFMiddleware(BaseHTTPMiddleware):
    """
    Double-submit CSRF check for state-changing requests made with the
    httpOnly session cookie. See apps/api/app/core/auth.py for the cookie
    names and set_auth_cookies/clear_auth_cookies.

    A Bearer-token API caller has no ambient cookie for a malicious page to
    ride along on, so requests without the access-token cookie are exempt.
    Login/register are exempt too — they're what *establish* a session, so
    there's no pre-existing session to forge yet at that point.
    Forgot/reset-password are exempt because neither reads the session: the
    emailed token is the only authority, and a stale session cookie in the
    browser must not block a reset.
    """

    UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
    EXEMPT_PATHS = frozenset(
        {
            "/api/v1/auth/login",
            "/api/v1/auth/register",
            "/api/v1/auth/forgot-password",
            "/api/v1/auth/reset-password",
        }
    )

    async def dispatch(self, request: Request, call_next):
        if (
            request.method in self.UNSAFE_METHODS
            and request.url.path not in self.EXEMPT_PATHS
        ):
            try:
                verify_csrf_token(request)
            except HTTPException as exc:
                return JSONResponse(
                    status_code=exc.status_code, content={"detail": exc.detail}
                )
        return await call_next(request)


# Cache-Control middleware for GET endpoints
class CacheControlMiddleware(BaseHTTPMiddleware):
    """Set Cache-Control headers on GET responses based on path."""

    # Path prefixes → (max-age, stale-while-revalidate)
    NO_STORE_PREFIXES = ("/health", "/api/v1/jobs")
    ANALYTICS_PREFIX = "/api/v1/analytics"
    # Detail patterns: paths like /api/v1/clusters/{id} or /api/v1/ideas/{id}
    DETAIL_PREFIXES = ("/api/v1/clusters/", "/api/v1/ideas/")
    LIST_PREFIXES = (
        "/api/v1/clusters",
        "/api/v1/ideas",
        "/api/v1/posts",
        "/api/v1/opportunities",
    )
    PRIVATE_NO_STORE_PREFIXES = ("/api/v1/bookmarks",)

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)

        if request.method != "GET" or "cache-control" in response.headers:
            return response

        path = request.url.path

        if any(path.startswith(p) for p in self.NO_STORE_PREFIXES):
            response.headers["Cache-Control"] = "no-store"
        elif any(path.startswith(p) for p in self.PRIVATE_NO_STORE_PREFIXES):
            response.headers["Cache-Control"] = "no-store"
        elif path.startswith(self.ANALYTICS_PREFIX):
            response.headers["Cache-Control"] = (
                "public, max-age=900, stale-while-revalidate=300"
            )
        elif any(path.startswith(p) for p in self.DETAIL_PREFIXES):
            response.headers["Cache-Control"] = (
                "public, max-age=600, stale-while-revalidate=120"
            )
        elif any(path == p or path == p + "/" for p in self.LIST_PREFIXES):
            response.headers["Cache-Control"] = (
                "public, max-age=300, stale-while-revalidate=60"
            )

        return response


app.add_middleware(CacheControlMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(CSRFMiddleware)
# Attach the server-only API_KEY for same-origin browser calls (key never ships in the bundle)
app.add_middleware(ServerSideApiKeyMiddleware)

# Request logging middleware (correlation IDs, timing, structured logs)
app.add_middleware(RequestLoggingMiddleware)

# CORS Middleware — added last so FastAPI (LIFO) places it outermost, processing every request first
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Health check helpers ---


async def _check_database(has_database: bool, is_serverless: bool) -> tuple[dict, bool]:
    """Check database connectivity. Returns (service_info, is_degraded)."""
    import time

    if not has_database:
        info = {"status": "not_configured", "message": "DATABASE_URL not set"}
        return info, (not is_serverless)

    try:
        from sqlalchemy import text

        from apps.api.app.database import AsyncSessionLocal

        start_time = time.time()
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        latency_ms = round((time.time() - start_time) * 1000, 2)

        return {"status": "up", "latency_ms": latency_ms, "message": "Connected"}, False
    except Exception as e:
        logger.error(f"Database health check failed: {e}")
        return {
            "status": "down",
            "latency_ms": None,
            "error": "Connection failed",
        }, True


async def _check_redis(has_redis: bool) -> tuple[dict, bool]:
    """Check Redis connectivity. Returns (service_info, is_degraded)."""
    import time

    from packages.core.cache import get_redis_client

    if not has_redis:
        return {"status": "not_configured", "message": "REDIS_URL not set"}, False

    redis_client = get_redis_client()
    if not redis_client:
        return {"status": "not_initialized", "message": "Redis client not ready"}, False

    try:
        start_time = time.time()
        await redis_client.ping()
        latency_ms = round((time.time() - start_time) * 1000, 2)

        return {"status": "up", "latency_ms": latency_ms, "message": "Connected"}, False
    except Exception as e:
        logger.error(f"Redis health check failed: {e}")
        return {
            "status": "down",
            "latency_ms": None,
            "error": "Connection failed",
        }, True


def _check_worker_sync(has_redis: bool, is_serverless: bool) -> dict:
    """Check Celery worker status. Returns service_info dict.

    Runs the (unavoidably synchronous) Celery control-inspect call with an
    explicit short reply timeout so a cold/absent worker fleet can't stall
    this check indefinitely. Always closes the throwaway Celery app so we
    don't leak a broker connection per health check.
    """
    if is_serverless or not has_redis:
        return {
            "status": "not_applicable",
            "message": "Workers not supported in serverless",
        }

    celery_app = None
    try:
        from celery import Celery

        celery_app = Celery(
            "app-idea-miner",
            broker=settings.REDIS_URL,
            backend=settings.REDIS_URL.replace("/0", "/1"),
        )

        # Without an explicit timeout, inspect() waits on Celery's default
        # reply window (several seconds) per call when no worker answers,
        # and this function is entirely synchronous — it was blocking the
        # whole event loop for every in-flight request during that wait.
        inspect = celery_app.control.inspect(timeout=1.0)
        active_tasks = inspect.active()
        stats = inspect.stats()

        if active_tasks is not None and stats is not None:
            total_active = (
                sum(len(tasks) for tasks in active_tasks.values())
                if active_tasks
                else 0
            )
            worker_count = len(stats)
            return {
                "status": "up",
                "workers": worker_count,
                "active_tasks": total_active,
                "message": f"{worker_count} worker(s) connected",
            }

        return {
            "status": "down",
            "workers": 0,
            "active_tasks": 0,
            "error": "No workers available",
        }
    except Exception as e:
        logger.error(f"Worker health check failed: {e}")
        return {"status": "unknown", "error": "Worker check failed"}
    finally:
        if celery_app is not None:
            celery_app.close()


@app.get("/health", tags=["System"], response_model=HealthResponse)
async def health_check():
    """
    Enhanced health check endpoint.

    Returns comprehensive service status and diagnostics:
    - Database connection and latency (if configured)
    - Redis connection and latency (if configured)
    - Worker status and active tasks (if configured)

    Works in degraded mode for serverless environments without full infra.
    """
    import os
    import time

    is_serverless = os.getenv("VERCEL", "") == "1"
    has_database = bool(os.getenv("DATABASE_URL"))
    has_redis = bool(os.getenv("REDIS_URL"))

    overall_status = "healthy"

    db_info, db_degraded = await _check_database(has_database, is_serverless)
    redis_info, redis_degraded = await _check_redis(has_redis)
    # Celery's inspect API is synchronous and, over the Redis transport, its
    # own `timeout=` kwarg does not reliably cap the round trip (observed
    # 5-10s against an idle broker with no worker connected) — so on top of
    # moving it off the event loop, cap it from the outside too. Worker
    # status is enrichment only (it never flips overall_status), so a slow
    # broker should degrade this one field, not the whole health check.
    try:
        worker_info = await asyncio.wait_for(
            asyncio.to_thread(_check_worker_sync, has_redis, is_serverless),
            timeout=2.0,
        )
    except TimeoutError:
        worker_info = {
            "status": "unknown",
            "error": "Worker status check timed out",
        }

    if db_degraded or redis_degraded:
        overall_status = "degraded"

    services = {
        "database": db_info,
        "redis": redis_info,
        "worker": worker_info,
        "api": {"status": "up", "message": "Responding"},
    }

    return {
        "status": overall_status,
        "version": "1.0.0",
        "environment": "serverless" if is_serverless else "standard",
        "timestamp": time.time(),
        "services": services,
    }


@app.get("/metrics", tags=["System"], response_class=PlainTextResponse)
async def metrics():
    """
    Prometheus-style metrics endpoint.

    Returns basic application metrics for monitoring.
    """
    from sqlalchemy import func, select

    from apps.api.app.database import AsyncSessionLocal
    from packages.core.models import Cluster, IdeaCandidate, RawPost

    try:
        async with AsyncSessionLocal() as session:
            # Count metrics
            posts_result = await session.execute(
                select(func.count()).select_from(RawPost)
            )
            ideas_result = await session.execute(
                select(func.count())
                .select_from(IdeaCandidate)
                .where(IdeaCandidate.is_valid == True)
            )
            clusters_result = await session.execute(
                select(func.count()).select_from(Cluster)
            )

            total_posts = posts_result.scalar_one()
            total_ideas = ideas_result.scalar_one()
            total_clusters = clusters_result.scalar_one()

            # Prometheus format
            metrics_output = f"""# HELP app_posts_total Total number of posts ingested
# TYPE app_posts_total gauge
app_posts_total {total_posts}

# HELP app_ideas_total Total number of valid ideas extracted
# TYPE app_ideas_total gauge
app_ideas_total {total_ideas}

# HELP app_clusters_total Total number of opportunity clusters
# TYPE app_clusters_total gauge
app_clusters_total {total_clusters}

# HELP app_version Application version info
# TYPE app_version gauge
app_version{{version="1.0.0"}} 1
"""
            return metrics_output
    except Exception as e:
        logger.error(f"Metrics endpoint failed: {e}")
        return "# Error generating metrics"


@app.get("/", tags=["System"])
async def root(request: Request):
    """
    Root endpoint.
    Returns API information and links to documentation.
    """
    base_url = str(request.base_url).rstrip("/")
    return {
        "message": "Welcome to App-Idea Miner API",
        "version": "1.0.0",
        "docs": f"{base_url}/docs",
        "health": f"{base_url}/health",
    }


import os

_is_serverless = os.getenv("VERCEL", "") == "1"

from apps.api.app.routers import (
    analytics,
    auth,
    bookmarks,
    clusters,
    export,
    ideas,
    opportunities,
    posts,
    saved_searches,
)

# Data query routers - available everywhere (no heavy deps)
app.include_router(auth.router, prefix="/api/v1/auth", tags=["Auth"])
app.include_router(posts.router, prefix="/api/v1/posts", tags=["Posts"])
app.include_router(ideas.router, prefix="/api/v1/ideas", tags=["Ideas"])
app.include_router(clusters.router, prefix="/api/v1/clusters", tags=["Clusters"])
app.include_router(analytics.router, prefix="/api/v1/analytics", tags=["Analytics"])
app.include_router(
    opportunities.router, prefix="/api/v1/opportunities", tags=["Opportunities"]
)
app.include_router(bookmarks.router, prefix="/api/v1/bookmarks", tags=["Bookmarks"])
app.include_router(
    saved_searches.router,
    prefix="/api/v1/saved-searches",
    tags=["Saved Searches"],
)
app.include_router(export.router, prefix="/api/v1/export", tags=["Export"])

# Jobs router requires Celery - only available with workers
if not _is_serverless:
    from apps.api.app.routers import jobs

    app.include_router(jobs.router, prefix="/api/v1/jobs", tags=["Jobs"])
else:
    logger.info("Running in serverless mode - jobs router disabled (requires Celery)")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host=settings.API_HOST,
        port=settings.API_PORT,
        reload=True,
        log_level=settings.LOG_LEVEL.lower(),
    )
