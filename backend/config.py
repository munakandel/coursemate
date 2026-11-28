"""
All settings in one place. Change values here, not inside the other files.
"""
import os
from pathlib import Path


def _load_env_file(path):
    """KEY=VALUE lines from backend/.env (git-ignored) become environment variables,
    unless already set. Keeps per-machine secrets such as GOOGLE_API_KEY out of git."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file(Path(__file__).resolve().parent / ".env")

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"                # uploaded PDF/PPTX files
CHROMA_DIR = DATA_DIR / "chroma"                 # vector database files
FILES_DB = DATA_DIR / "files.json"               # legacy file registry (migrated once)
DATABASE_PATH = DATA_DIR / "coursemate.db"

ALLOWED_EXTENSIONS = {".pdf", ".pptx"}
MAX_UPLOAD_MB = 50

# Where the React app runs (used for CORS).
# Comma-separated override: COURSEMATE_FRONTEND_ORIGINS=http://localhost:3000
FRONTEND_ORIGINS = os.getenv("COURSEMATE_FRONTEND_ORIGINS",
                             "http://localhost:5173,http://127.0.0.1:5173").split(",")

# --- Embeddings (free, runs locally) ---
# Each model has its own settings: similarity scores live on different scales, so the
# refusal threshold must be tuned per model (python ../eval/compare_embeddings.py).
# Switching models gives it a fresh index; main.py re-indexes stored files on start.
EMBEDDING_PROFILES = {
    # 22/22 lectures ranked first on eval/demo_questions.csv; off-topic <= 0.604,
    # in-content >= 0.658, so the threshold sits in the middle of that gap.
    "BAAI/bge-small-en-v1.5": {
        "query_prefix": "Represent this sentence for searching relevant passages: ",
        "threshold": 0.63, "topic_margin": 0.04, "max_tokens": 512},
    # 21/22 ranked first; off-topic <= 0.325, in-content >= 0.467 (a wider gap).
    "all-MiniLM-L6-v2": {
        "query_prefix": "", "threshold": 0.35, "topic_margin": 0.08, "max_tokens": 256},
}
EMBED_MODEL = os.getenv("COURSEMATE_EMBED_MODEL", "BAAI/bge-small-en-v1.5")
_EMBED = EMBEDDING_PROFILES[EMBED_MODEL]
EMBED_QUERY_PREFIX = _EMBED["query_prefix"]   # instruction the model wants in front of queries
COLLECTION_NAME = "coursemate_chunks"         # + model suffix, see retriever.collection_name()

# --- Chunking ---
# The embedding model only reads its first EMBED_MAX_TOKENS tokens; anything past that is
# invisible to search. 180 English words is about 230-250 tokens, so a chunk fits either
# model (and small chunks keep citations precise).
EMBED_MAX_TOKENS = _EMBED["max_tokens"]
CHUNK_WORDS = 180
CHUNK_OVERLAP = 30           # words shared between neighbouring chunks
MIN_CHUNK_WORDS = 8          # skip near-empty slides/pages ("Thank you!")

# --- Retrieval ---
TOP_K = 5                    # how many chunks to retrieve per question
HYBRID_SEARCH = True         # fuse keyword (BM25) and vector rankings
HYBRID_CANDIDATES = 20       # candidates taken from each ranking before fusion
RRF_K = 60                   # Reciprocal Rank Fusion constant (standard value)
DUPLICATE_CONTAINMENT = 0.9  # chunks whose words are >= 90% inside another = same slide
TOPIC_MARGIN = _EMBED["topic_margin"]      # topic sets: keep chunks within this of the best
                                           # similarity (or containing every topic word)
RELEVANCE_THRESHOLD = _EMBED["threshold"]  # best cosine similarity must reach this, else refuse
BROAD_CHUNKS_PER_FILE = 4    # balanced coverage for "generate flashcards" requests
BROAD_MAX_CHUNKS = 12

# --- LLM (free, local via Ollama) ---
LLM_MODEL = "llama3.2:3b"
LLM_TEMPERATURE = 0.2        # low = more factual, less creative
LLM_NUM_CTX = 8192           # context window; a 12-chunk study set needs ~4-5k tokens
HISTORY_QUESTIONS = 4        # earlier student questions given to the model
MIN_CARDS, MAX_CARDS = 2, 5  # when the student doesn't say how many
MAX_REQUESTED_CARDS = 10     # "make 50 flashcards" is capped (a 3B model on CPU is slow)
TOP_UP_ROUNDS = 2            # extra calls when the model returns fewer cards than asked
MAX_CARD_WORDS = 60

# --- Webpages pasted as sources ---
WEBPAGE_TIMEOUT = 15             # seconds
WEBPAGE_MAX_BYTES = 5_000_000    # refuse pages (or linked PDFs) larger than this

# --- Optional Google Drive import ---
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")     # set it in backend/.env


def google_client_file():
    """The OAuth client JSON downloaded from Google Cloud Console (any client_secret*.json
    in backend/, or the path in GOOGLE_CLIENT_SECRETS). Git-ignored."""
    explicit = os.getenv("GOOGLE_CLIENT_SECRETS")
    if explicit:
        return Path(explicit) if Path(explicit).exists() else None
    return next(iter(sorted(BASE_DIR.glob("client_secret*.json"))), None)

REFUSAL_MESSAGE = ("I can't give an answer. You need to upload content "
                   "related to this question.")
