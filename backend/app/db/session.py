import datetime
import logging
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from sqlalchemy.pool import StaticPool
from app.config import settings

logger = logging.getLogger(__name__)


def utc_now() -> datetime.datetime:
    """Timezone-aware UTC now — replaces deprecated datetime.utcnow()."""
    return datetime.datetime.now(datetime.timezone.utc)


class Base(DeclarativeBase):
    pass


# Cached default engine — ensures startup create_all and request sessions share same DB
# (crucial for sqlite file/memory). Overridden in tests via dependency override.
_default_engine = None  # type: ignore


def get_engine(url: str | None = None):
    global _default_engine
    db_url = url or settings.database_url

    # If caller asks for default URL and we have a cached engine, reuse it
    if url is None and _default_engine is not None:
        return _default_engine

    connect_args: dict = {}
    pool_kwargs: dict = {}

    if db_url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
        # In-memory sqlite needs StaticPool so all connections share same DB
        if ":memory:" in db_url:
            pool_kwargs["poolclass"] = StaticPool

    try:
        engine = create_engine(db_url, connect_args=connect_args, future=True, **pool_kwargs)
    except (ImportError, ModuleNotFoundError) as e:
        if settings.env != "production" and ("postgresql" in db_url or "postgres" in db_url):
            logger.warning("PostgreSQL driver missing (%s); falling back to SQLite for local dev", e)
            db_url = "sqlite+pysqlite:///./lfllme.db"
            connect_args = {"check_same_thread": False}
            engine = create_engine(db_url, connect_args=connect_args, future=True)
        else:
            raise

    # Cache only the default engine
    if url is None:
        _default_engine = engine

    return engine


def get_session_factory(engine=None):
    engine = engine or get_engine()
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def detect_pgvector(engine) -> bool:
    """Probe postgres for pgvector extension availability."""
    try:
        db_url = str(engine.url)
        if "postgresql" not in db_url and "postgres" not in db_url:
            return False
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
            has = result.fetchone() is not None
            if has:
                logger.info("pgvector extension detected — vector search enabled")
            else:
                logger.info("pgvector extension not found — using keyword fallback")
            return has
    except Exception as e:
        logger.warning("pgvector auto-detect failed: %s — fallback to keyword search", e)
        return False


def reset_engine_cache():
    """For tests to reset global cache."""
    global _default_engine
    _default_engine = None
