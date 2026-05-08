from __future__ import annotations

import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[3]
APP_NAME = os.getenv("APP_NAME", "VOC Analytics Platform")
API_HOST = os.getenv("API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("API_PORT", "8000"))
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{(BASE_DIR / 'data' / 'voc_analytics.db').as_posix()}")
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", str(BASE_DIR / "uploads")))
EXPORT_DIR = Path(os.getenv("EXPORT_DIR", str(BASE_DIR / "exports")))
TMP_DIR = Path(os.getenv("TMP_DIR", str(BASE_DIR / "tmp")))
DATA_DIR = BASE_DIR / "data"

for path in [UPLOAD_DIR, EXPORT_DIR, TMP_DIR, DATA_DIR]:
    path.mkdir(parents=True, exist_ok=True)
