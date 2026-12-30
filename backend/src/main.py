"""
Main FastAPI application entry point for Kaleidoscope API.

This is the root API that includes all service modules:
- Query Generation (personas, questions)
- Scoring (future)
- etc.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from src.common.api.routes import providers
from src.common.auth import auth_router, get_scoped_db
from src.common.auth.utils import hash_password
from src.common.config import Settings, get_settings
from src.common.database.connection import init_db, engine, SessionLocal
from src.common.database.repositories.user_repo import UserRepository
from src.common.llm.instrumentation import setup_langfuse_instrumentation
from src.common.startup_checks import check_startup_settings

# Import routers from query generation
from src.query_generation.api.routes import targets, personas, questions, jobs, kb_documents, web_documents, answers
from src.rubric.api.routes import rubrics

# Import routers from scoring
from src.scoring.api.routes import snapshots, judges, qa_jobs, annotations, metrics

settings = get_settings()
logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("LiteLLM").setLevel(logging.ERROR)
logger = logging.getLogger(__name__)


DEV_ADMIN_USERNAME = "dev"
DEV_ADMIN_PASSWORD = "dev"


def seed_admin_user(db: Session, settings: Settings) -> None:
    """Create the first admin user on startup if it does not exist.

    SEED_ADMIN_USERNAME and SEED_ADMIN_PASSWORD create an admin with the
    operator's password. When both are unset and DEV_MODE is true, the
    function creates the local dev admin. Otherwise it creates no user.

    Args:
        db: Database session.
        settings: Application settings.
    """
    if settings.seed_admin_username and settings.seed_admin_password:
        if not UserRepository.get_by_username(db, settings.seed_admin_username):
            UserRepository.create(db, settings.seed_admin_username, hash_password(settings.seed_admin_password), is_admin=True)
            logger.info("Admin user created (username: %s)", settings.seed_admin_username)
    elif settings.seed_admin_username or settings.seed_admin_password:
        logger.warning("Both SEED_ADMIN_USERNAME and SEED_ADMIN_PASSWORD must be set to seed an admin user")
    elif settings.dev_mode:
        if not UserRepository.get_by_username(db, DEV_ADMIN_USERNAME):
            UserRepository.create(db, DEV_ADMIN_USERNAME, hash_password(DEV_ADMIN_PASSWORD), is_admin=True)
            logger.warning(
                "DEV_MODE created the dev admin user (username: %s, password: %s). "
                "Do not use DEV_MODE on a host that other people can reach.",
                DEV_ADMIN_USERNAME,
                DEV_ADMIN_PASSWORD,
            )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Lifecycle manager for FastAPI app.

    Runs on startup and shutdown.
    """
    # Startup
    logger.info("🚀 Starting Kaleidoscope API...")

    # Refuse to start with missing or published secrets (DEV_MODE allows them)
    check_startup_settings(settings)

    # Initialize database
    init_db()
    logger.info("✓ Database initialized")

    # Seed the first admin user
    db = SessionLocal()
    try:
        seed_admin_user(db, settings)
    finally:
        db.close()

    # Load connector extensions (e.g. KALEIDOSCOPE_EXTENSIONS=aibots)
    from src.extensions import load_extensions
    load_extensions()
    logger.info("✓ Extensions loaded")

    # Setup Langfuse instrumentation for LLM tracking
    langfuse_url = setup_langfuse_instrumentation()
    if langfuse_url:
        logger.info(f"✓ Langfuse instrumentation enabled: {langfuse_url}")

    logger.info("✓ API ready")

    yield

    # Shutdown
    logger.info("👋 Shutting down Kaleidoscope API...")
    engine.dispose()
    logger.info("✓ Database connections closed")


# Create FastAPI app
app = FastAPI(
    title=settings.api_title,
    version=settings.api_version,
    lifespan=lifespan
)

# Configure CORS
# Localhost defaults for dev, merged with any origins from CORS_ALLOWED_ORIGINS
# (comma-separated) so production origins can be set via env without code changes.
cors_origins = [
    "http://localhost:3000",
    "http://localhost:3001",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:3001",
    "http://0.0.0.0:3000",
    "http://0.0.0.0:3001",
    "http://127.0.2.2:3000",
]
cors_origins += [
    origin.strip()
    for origin in settings.cors_allowed_origins.split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Global exception handler for database connection errors
# This ensures CORS headers are included even on 500 errors
@app.exception_handler(OperationalError)
async def database_exception_handler(request: Request, exc: OperationalError):
    """Handle database connection errors gracefully."""
    logger.error(f"Database error: {exc}")
    return JSONResponse(
        status_code=503,
        content={
            "detail": "Database temporarily unavailable. Please try again.",
            "error_type": "database_connection"
        }
    )

# Auth router (no auth required - users need to log in)
app.include_router(auth_router, prefix=f"{settings.api_prefix}/auth", tags=["Auth"])
app.include_router(providers.router, prefix=settings.api_prefix, tags=["Providers"], dependencies=[Depends(get_scoped_db)])

# Include routers from query generation service (all require auth + user scoping)
app.include_router(targets.router, prefix=f"{settings.api_prefix}/targets", tags=["Targets"], dependencies=[Depends(get_scoped_db)])
app.include_router(rubrics.router, prefix=f"{settings.api_prefix}/targets", tags=["Rubrics"], dependencies=[Depends(get_scoped_db)])
app.include_router(personas.router, prefix=f"{settings.api_prefix}/personas", tags=["Personas"], dependencies=[Depends(get_scoped_db)])
app.include_router(questions.router, prefix=f"{settings.api_prefix}/questions", tags=["Questions"], dependencies=[Depends(get_scoped_db)])
app.include_router(jobs.router, prefix=f"{settings.api_prefix}", tags=["Jobs"], dependencies=[Depends(get_scoped_db)])
app.include_router(kb_documents.router, prefix=settings.api_prefix, tags=["Knowledge Base"], dependencies=[Depends(get_scoped_db)])
app.include_router(web_documents.router, prefix=settings.api_prefix, tags=["Web Documents"], dependencies=[Depends(get_scoped_db)])
app.include_router(answers.router, prefix=f"{settings.api_prefix}/answers", tags=["Answers"], dependencies=[Depends(get_scoped_db)])

# Include routers from scoring service (all require auth + user scoping)
app.include_router(snapshots.router, prefix=f"{settings.api_prefix}", tags=["Snapshots"], dependencies=[Depends(get_scoped_db)])
app.include_router(judges.router, prefix=f"{settings.api_prefix}", tags=["Judges"], dependencies=[Depends(get_scoped_db)])
app.include_router(qa_jobs.router, prefix=f"{settings.api_prefix}", tags=["QA Jobs"], dependencies=[Depends(get_scoped_db)])
app.include_router(annotations.router, prefix=f"{settings.api_prefix}", tags=["Annotations"], dependencies=[Depends(get_scoped_db)])
app.include_router(metrics.router, prefix=f"{settings.api_prefix}", tags=["Metrics"], dependencies=[Depends(get_scoped_db)])


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": "Kaleidoscope API",
        "version": settings.api_version,
        "services": ["query_generation", "scoring"],
        "docs": "/docs"
    }


@app.get("/health")
async def health():
    """Health check endpoint."""
    return {"status": "healthy"}


if __name__ == "__main__":
    import uvicorn

    # Configure logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
    )

    # Run server
    uvicorn.run(
        "src.main:app",
        host="0.0.0.0",
        port=8000,
        reload=True
    )
