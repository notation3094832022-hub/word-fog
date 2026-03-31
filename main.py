"""Word Fog — Hardened FastAPI application entry point.

Security controls applied:
- Bearer token authentication (OWASP A07 — Identification & Auth Failures)
- Rate limiting via slowapi (OWASP A04 — Insecure Design)
- Global exception handler — never leaks internal details (OWASP A09)
- CORS middleware — default-deny (fail-closed)
- Structured logging — no print(), no secret leakage
- /health endpoint sanitized — no internal IDs exposed
"""

import logging
import secrets
from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Security
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

import fog_generator
import notion_service
import synonym_linker
from config import settings
from models import CaptureRequest, CaptureResponse

# ── Logging ─────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
)
log = logging.getLogger(__name__)


# ── Rate Limiter (slowapi — mature community library) ───────────
# Ref: https://github.com/laurentS/slowapi
limiter = Limiter(key_func=get_remote_address)


# ── Authentication ──────────────────────────────────────────────
# Bearer token scheme — iOS Shortcut sends "Authorization: Bearer <token>"
# Ref: OWASP A07:2021 — All API endpoints must be authenticated.
_bearer_scheme = HTTPBearer()


async def _verify_bearer_token(
    credentials: HTTPAuthorizationCredentials = Security(_bearer_scheme),
) -> str:
    """Validate the Bearer token using constant-time comparison.

    Uses ``secrets.compare_digest`` to prevent timing side-channel attacks.
    Ref: https://docs.python.org/3/library/secrets.html#secrets.compare_digest
    """
    # constant-time comparison — prevents timing attack on token value
    if not secrets.compare_digest(credentials.credentials, settings.api_bearer_token):
        log.warning("Rejected request with invalid bearer token")
        raise HTTPException(status_code=401, detail="Invalid authentication token")
    return credentials.credentials


# ── Lifespan ────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("🚀 Word Fog starting up …")
    try:
        db_id = await notion_service.ensure_database()
    except Exception:
        log.critical("Failed to initialize Notion database — aborting startup")
        raise
    app.state.db_id = db_id
    log.info("✅ Database ready")
    yield
    log.info("👋 Word Fog shutting down")


app = FastAPI(
    title="Word Fog 单词迷雾",
    description="Capture vocabulary → LLM fog hints → Notion review cards",
    version="1.0.0",
    lifespan=lifespan,
    # Disable /docs and /redoc in production if desired:
    # docs_url=None, redoc_url=None,
)

# ── Middleware: CORS (fail-closed — deny all by default) ────────
# Only open origins explicitly if a web frontend is added later.
# Ref: OWASP A05:2021 — Security Misconfiguration.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[],  # fail-closed: no origins allowed by default
    allow_methods=["POST", "GET"],
    allow_headers=["Authorization", "Content-Type"],
)

# ── Middleware: Rate Limiting ───────────────────────────────────
app.state.limiter = limiter


@app.exception_handler(RateLimitExceeded)
async def _rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    log.warning("Rate limit exceeded for %s", get_remote_address(request))
    return JSONResponse(
        status_code=429,
        content={"detail": "Rate limit exceeded. Please slow down."},
    )


# ── Global Exception Handler — NEVER leak internals ────────────
# Ref: OWASP A09:2021 — Security Logging and Monitoring Failures
@app.exception_handler(Exception)
async def _global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Catch-all: log the real error, return a generic message to the client."""
    log.error(
        "Unhandled exception on %s %s",
        request.method,
        request.url.path,
        exc_info=True,
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


# ── Health (sanitized — no internal IDs) ────────────────────────
@app.get("/health")
@app.head("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


# ── Core endpoint (authenticated + rate-limited) ────────────────
@app.post("/capture", response_model=CaptureResponse)
@limiter.limit(settings.rate_limit)
async def capture_word(
    request: Request,  # required by slowapi
    req: CaptureRequest,
    _token: str = Depends(_verify_bearer_token),
) -> CaptureResponse:
    """Capture a new vocabulary word and create a fog review card in Notion."""
    word: str = req.word.strip().lower()
    guess: str = req.guess.strip()
    context: str = req.context.strip()
    recalled_synonyms: str = req.recalled_synonyms.strip()
    db_id: str = app.state.db_id

    log.info("📝 Capturing: '%s'", word)

    # 1️⃣ Check for duplicates
    existing: dict[str, Any] | None = await notion_service.find_word_page(db_id, word)
    if existing:
        log.info("Word '%s' already exists — returning existing page", word)
        return CaptureResponse(
            status="duplicate",
            word=word,
            guess_accuracy="—",
            notion_url=existing["url"],
        )

    # 2️⃣ LLM: generate fog + synonyms
    try:
        fog = await fog_generator.generate_fog(word, guess, context, recalled_synonyms)
    except Exception:
        # Internal details already logged by fog_generator;
        # return opaque error to client (OWASP A09).
        log.error("Fog generation failed for '%s'", word, exc_info=True)
        raise HTTPException(
            status_code=502, detail="Failed to generate vocabulary hints"
        )

    # 3️⃣ Create Notion page
    try:
        page = await notion_service.create_word_page(
            db_id,
            word=word,
            guess=guess,
            level_1=fog.level_1,
            level_2=fog.level_2,
            level_3=fog.level_3,
            guess_accuracy=fog.guess_accuracy,
            synonym_feedback=fog.synonym_feedback,
            context=context,
        )
    except Exception:
        log.error("Notion page creation failed for '%s'", word, exc_info=True)
        raise HTTPException(
            status_code=502, detail="Failed to create review card"
        )

    # 4️⃣ Link synonyms (fault-tolerant — does not block response)
    linked, unlinked = await synonym_linker.link_synonyms_for_page(
        db_id, page["id"], fog.synonyms
    )

    log.info("✅ Captured '%s' → %s", word, page["url"])

    return CaptureResponse(
        status="ok",
        word=word,
        guess_accuracy=fog.guess_accuracy,
        synonym_feedback=fog.synonym_feedback,
        notion_url=page["url"],
        synonyms_linked=linked,
        synonyms_unlinked=unlinked,
    )


# ── Run directly ────────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        reload=True,
    )
