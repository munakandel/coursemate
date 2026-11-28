"""
All settings in one place. Change values here, not inside the other files.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"                # uploaded PDF/PPTX files
CHROMA_DIR = DATA_DIR / "chroma"                 # vector database files
FILES_DB = DATA_DIR / "files.json"               # legacy file registry (migrated once)
DATABASE_PATH = DATA_DIR / "coursemate.db"

ALLOWED_EXTENSIONS = {".pdf", ".pptx"}
MAX_UPLOAD_MB = 50

# Where the React app runs. Used for CORS and as the only target of the OAuth popup's
# postMessage. Comma-separated override: COURSEMATE_FRONTEND_ORIGINS=http://localhost:3000
FRONTEND_ORIGINS = os.getenv("COURSEMATE_FRONTEND_ORIGINS",
                             "http://localhost:5173,http://127.0.0.1:5173").split(",")

# --- Embeddings (free, runs locally) ---
EMBED_MODEL = "all-MiniLM-L6-v2"
EMBED_LOCAL_FILES_ONLY = os.getenv("EMBED_LOCAL_FILES_ONLY", "true").lower() == "true"
COLLECTION_NAME = "coursemate_chunks"

# --- Chunking ---
# The embedding model only reads its first EMBED_MAX_TOKENS tokens; anything past that is
# invisible to search. 180 English words is about 230-250 tokens, so a chunk fits.
EMBED_MAX_TOKENS = 256       # all-MiniLM-L6-v2's max_seq_length
CHUNK_WORDS = 180
CHUNK_OVERLAP = 30           # words shared between neighbouring chunks
MIN_CHUNK_WORDS = 8          # skip near-empty slides/pages ("Thank you!")

# --- Retrieval ---
TOP_K = 5                    # how many chunks to retrieve per question
HYBRID_SEARCH = True         # fuse keyword (BM25) and vector rankings
HYBRID_CANDIDATES = 20       # candidates taken from each ranking before fusion
RRF_K = 60                   # Reciprocal Rank Fusion constant (standard value)
DUPLICATE_CONTAINMENT = 0.9  # chunks whose words are >= 90% inside another = same slide
TOPIC_MARGIN = 0.08          # topic sets: keep chunks within this of the best similarity
                             # (or that contain a distinctive topic word)
RELEVANCE_THRESHOLD = 0.35   # best cosine similarity must reach this, else refuse.
                             # Tune this in Stage 3 with in/out-of-content questions.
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
GOOGLE_CLIENT_SECRETS = Path(os.getenv("GOOGLE_CLIENT_SECRETS", BASE_DIR / "client_secret.json"))
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "http://127.0.0.1:8000/google/callback")

REFUSAL_MESSAGE = ("I can't give an answer. You need to upload content "
                   "related to this question.")
