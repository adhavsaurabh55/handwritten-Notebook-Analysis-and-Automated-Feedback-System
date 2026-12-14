import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import models
from .auth import get_password_hash
from .config import AUTO_INDEX, CORS_ORIGINS, DEMO_USERS, PRELOAD_MODELS, SEED_DEMO_USERS
from .database import Base, SessionLocal, engine, migrate_legacy_schema
from .routes import auth, evaluate, student, syllabus, system, teacher

logger = logging.getLogger("api")
Base.metadata.create_all(bind=engine)
migrate_legacy_schema()


def seed_demo_users():
    db = SessionLocal()
    try:
        for demo in DEMO_USERS:
            if not db.query(models.User).filter(models.User.email == demo["email"]).first():
                db.add(models.User(name=demo["name"], email=demo["email"], role=demo["role"],
                                   hashed_password=get_password_hash(demo["password"])))
        db.commit()
    finally:
        db.close()


def fail_stale_submissions():
    """Anything still PROCESSING after a restart can never finish: surface that instead of spinning forever."""
    db = SessionLocal()
    try:
        stale = db.query(models.Submission).filter(models.Submission.status == "PROCESSING").all()
        for submission in stale:
            submission.status = "FAILED"
            submission.error_message = "The server restarted while this submission was processing. Please use Retry."
        db.commit()
    finally:
        db.close()


def _background_warmup():
    from . import services

    try:
        if AUTO_INDEX:
            result = services.get_retriever().index_pending()
            logger.info("Syllabus index ready: %s", result)
        if PRELOAD_MODELS:
            services.get_reader()
            evaluator = services.get_evaluator()
            if evaluator._use_llm:
                evaluator._llm.load()
    except Exception:
        logger.exception("Background warm-up failed (the app still works; indexing retries on first use).")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if SEED_DEMO_USERS:
        seed_demo_users()
    fail_stale_submissions()
    threading.Thread(target=_background_warmup, name="warmup", daemon=True).start()
    yield


app = FastAPI(title="Handwritten Notebook Analysis API", version="3.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Page-Count"],
)
for module in (auth, student, teacher, syllabus, evaluate, system):
    app.include_router(module.router)


@app.get("/")
def read_root():
    return {"message": "Handwritten Analysis API", "docs": "/docs", "status": "/system/status"}
