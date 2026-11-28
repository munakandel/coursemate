"""Shared test setup. Run from backend/:  python -m pytest

Every test uses throwaway data directories, never backend/data.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from coursemate import config  # noqa: E402


@pytest.fixture(scope="session")
def data_dir(tmp_path_factory):
    """Point all storage at a temp folder BEFORE main.py is imported (it initialises the DB)."""
    root = tmp_path_factory.mktemp("coursemate-data")
    config.DATA_DIR = root
    config.UPLOAD_DIR = root / "uploads"
    config.CHROMA_DIR = root / "chroma"
    config.DATABASE_PATH = root / "coursemate.db"
    config.FILES_DB = root / "files.json"
    config.COLLECTION_NAME = "test_chunks"
    return root


@pytest.fixture(scope="session")
def client(data_dir):
    from fastapi.testclient import TestClient
    from coursemate import main
    return TestClient(main.app)


@pytest.fixture
def conversation(client):
    return client.post("/conversations", json={"title": "test"}).json()["id"]


def make_pdf(pages):
    """A real PDF with one page per string, built in memory."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(fitz.Rect(50, 50, 550, 800), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


LECTURE = [
    "A* Search\nA* search uses both path cost and heuristic values. f(p) = cost(p) + h(p) "
    "estimates the total path cost of going from a start node to a goal via p.",
    "Admissibility of A*\nIf there is a solution, A* always finds an optimal solution when the "
    "branching factor is finite, arc costs are bounded above zero and h is admissible.",
]


@pytest.fixture
def lecture(client, conversation):
    response = client.post("/upload", data={"conversation_id": conversation},
                           files={"file": ("Search.pdf", make_pdf(LECTURE), "application/pdf")})
    assert response.status_code == 200, response.text
    return response.json()
