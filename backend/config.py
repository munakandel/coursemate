"""
All settings in one place. Change values here, not inside the other files.
"""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "data" / "uploads"      # uploaded PDF/PPTX files
CHROMA_DIR = BASE_DIR / "data" / "chroma"       # vector database files
FILES_DB = BASE_DIR / "data" / "files.json"     # list of uploaded files

ALLOWED_EXTENSIONS = {".pdf", ".pptx"}

# --- Embeddings (free, runs locally) ---
EMBED_MODEL = "all-MiniLM-L6-v2"
COLLECTION_NAME = "coursemate_chunks"

# --- Chunking ---
PDF_CHUNK_WORDS = 350        # about 450-500 tokens
PDF_CHUNK_OVERLAP = 50       # words shared between neighbouring chunks
MIN_CHUNK_WORDS = 8          # skip near-empty slides/pages ("Thank you!")

# --- Retrieval ---
TOP_K = 5                    # how many chunks to retrieve per question
RELEVANCE_THRESHOLD = 0.35   # best cosine similarity must reach this, else refuse.
                             # Tune this in Stage 3 with in/out-of-content questions.

# --- LLM (free, local via Ollama) ---
LLM_MODEL = "llama3.2:3b"
LLM_TEMPERATURE = 0.2        # low = more factual, less creative
MIN_CARDS, MAX_CARDS = 2, 5
MAX_CARD_WORDS = 60

REFUSAL_MESSAGE = ("I can't give an answer. You need to upload content "
                   "related to this question.")


# --- "More cards" button ---
MORE_TOP_K = 10              # look at more chunks, so there is new material
MORE_MIN_CARDS, MORE_MAX_CARDS = 2, 3
NO_MORE_MESSAGE = "No new flashcards: the uploaded files don't say more about this question."