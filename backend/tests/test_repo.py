"""Repository-wide checks."""
import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = sorted(p for folder in ("backend", "eval") for p in (ROOT / folder).rglob("*.py")
                 if "venv" not in p.parts and "__pycache__" not in p.parts)


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: str(p.relative_to(ROOT)))
def test_every_python_file_parses(path):
    # Scripts the tests never import (eval/) would otherwise break unnoticed.
    ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_old_run_command_still_works(client):
    # `uvicorn main:app` (run from backend/) must keep serving the packaged app.
    import main
    from coursemate import main as packaged
    assert main.app is packaged.app
