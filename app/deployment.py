"""Admission gate shared by HTTP, database writes and background startup."""
import os
from contextvars import ContextVar
from pathlib import Path
from app.config import DATA_DIR

schema_initialization = ContextVar('schema_initialization', default=False)


def admission_closed():
    return Path(os.environ.get('ADMISSION_GATE', str(DATA_DIR / '.deployment-gate'))).exists()
