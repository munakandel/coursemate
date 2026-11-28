"""Keeps the old command working: `uvicorn main:app --reload` (run from backend/).

The application lives in the coursemate package: `uvicorn coursemate.main:app --reload`.
"""
from coursemate.main import app  # noqa: F401
