from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import DATABASE_URL

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False, "timeout": 30} if DATABASE_URL.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


SUBMISSION_COLUMNS = {
    "chapter": "TEXT",
    "max_marks": "FLOAT",
    "evaluation_json": "TEXT",
    "error_message": "TEXT",
    "ocr_confidence": "FLOAT",
    "ocr_method": "TEXT",
    "teacher_marks": "FLOAT",
    "teacher_comment": "TEXT",
    "reviewed_at": "DATETIME",
    "reviewed_by": "TEXT",
    "model_choice": "TEXT",
    "default_max_marks": "FLOAT",
}


def migrate_legacy_schema():
    """Add columns introduced after a database was first created (no Alembic needed for the demo)."""
    if "submissions" not in inspect(engine).get_table_names():
        return
    existing = {column["name"] for column in inspect(engine).get_columns("submissions")}
    with engine.begin() as connection:
        for column, sql_type in SUBMISSION_COLUMNS.items():
            if column not in existing:
                connection.exec_driver_sql(f"ALTER TABLE submissions ADD COLUMN {column} {sql_type}")
