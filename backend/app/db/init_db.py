from __future__ import annotations

from backend.app.db.models import ImportTask, VocCleanedData  # noqa: F401
from backend.app.db.session import Base, engine


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
