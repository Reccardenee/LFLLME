from app.db.session import get_engine, get_session_factory

_engine = None
_SessionLocal = None


def get_db():
    global _engine, _SessionLocal
    if _engine is None:
        _engine = get_engine()
        _SessionLocal = get_session_factory(_engine)
    db = _SessionLocal()
    try:
        yield db
    finally:
        db.close()
