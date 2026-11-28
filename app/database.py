import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker


load_dotenv()


def _database_url() -> str:
    url = os.getenv("DATABASE_URL", "sqlite:///./folio_pulse.db")
    # Neon supplies a standard PostgreSQL URL. This project uses psycopg v3,
    # so make SQLAlchemy select that driver explicitly.
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url.removeprefix("postgres://")
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url.removeprefix("postgresql://")

    if os.getenv("APP_ENV", "development").lower() in {"production", "prod"} and url.startswith("sqlite"):
        raise RuntimeError("DATABASE_URL must point to PostgreSQL in production; SQLite storage is ephemeral on Render.")
    return url


DATABASE_URL = _database_url()
engine_options = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
if not DATABASE_URL.startswith("sqlite"):
    engine_options = {"connect_timeout": 10}
    engine = create_engine(
        DATABASE_URL,
        connect_args=engine_options,
        pool_pre_ping=True,
        pool_size=3,
        max_overflow=2,
        pool_recycle=300,
    )
else:
    engine = create_engine(DATABASE_URL, connect_args=engine_options, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
