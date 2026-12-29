import json
import logging
import os
import sys

# Add the project root to the python path
sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

sentry_dsn = os.getenv("SENTRY_DSN")
if sentry_dsn:
    import sentry_sdk

    sentry_sdk.init(
        dsn=sentry_dsn,
        environment=os.getenv("VERCEL_ENV"),
        release=os.getenv("VERCEL_GIT_COMMIT_SHA"),
        send_default_pii=False,
        max_request_body_size="never",
        include_local_variables=False,
    )

logger = logging.getLogger(__name__)

IMPORT_ERROR_BODY = {"status": "error", "error": "Service unavailable"}

app = None

# Try to import the app
try:
    from apps.api.app.main import app as imported_app

    app = imported_app
except Exception as e:
    if sentry_dsn:
        sentry_sdk.capture_exception(e)
    # Details go to the function log and Sentry only: this response is public.
    logger.exception("API import failed")

    # Try creating a minimal FastAPI app
    try:
        from fastapi import FastAPI
        from fastapi.responses import JSONResponse

        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        @app.get("/")
        @app.get("/health")
        @app.get("/{path:path}")
        async def unavailable(path: str = ""):
            return JSONResponse(status_code=500, content=IMPORT_ERROR_BODY)

    except Exception:
        # Even FastAPI failed - create raw ASGI app
        logger.exception("Fallback app failed")

        async def app(scope, receive, send):
            if scope["type"] == "http":
                await send(
                    {
                        "type": "http.response.start",
                        "status": 500,
                        "headers": [[b"content-type", b"application/json"]],
                    }
                )
                body = json.dumps(IMPORT_ERROR_BODY).encode()
                await send({"type": "http.response.body", "body": body})
