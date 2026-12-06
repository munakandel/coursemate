// Settings for the in-browser version of CourseMate (the online demo).
// Mirrors backend/coursemate/config.py; values that differ say why.

export const CDN = {
  transformers: 'https://cdn.jsdelivr.net/npm/@huggingface/transformers@3.8.1',
  webllm: 'https://cdn.jsdelivr.net/npm/@mlc-ai/web-llm@0.2.89/+esm',
  pdfjs: 'https://cdn.jsdelivr.net/npm/pdfjs-dist@6.5.438/build/pdf.min.mjs',
  pdfWorker: 'https://cdn.jsdelivr.net/npm/pdfjs-dist@6.5.438/build/pdf.worker.min.mjs',
  jszip: 'https://cdn.jsdelivr.net/npm/jszip@3.10.2/+esm',
}

// Same embedding model as the backend (bge-small), as an ONNX copy that runs in the browser.
export const EMBED_MODEL = 'Xenova/bge-small-en-v1.5'
export const EMBED_QUERY_PREFIX = 'Represent this sentence for searching relevant passages: '
export const RELEVANCE_THRESHOLD = 0.63
export const TOPIC_MARGIN = 0.04

export const ALLOWED_EXTENSIONS = ['.pdf', '.pptx']
export const MAX_UPLOAD_MB = 50

export const CHUNK_WORDS = 180
export const CHUNK_OVERLAP = 30
export const MIN_CHUNK_WORDS = 8

export const TOP_K = 5
export const HYBRID_CANDIDATES = 20
export const RRF_K = 60
export const DUPLICATE_CONTAINMENT = 0.9
export const BROAD_CHUNKS_PER_FILE = 4
export const BROAD_MAX_CHUNKS = 12
export const WHOLE_FILE_CONTEXT = true
export const CONTEXT_MAX_FILES = 3
// The backend sends up to 3000 words. Browser models get an 8k-token window (set in
// llm.worker.js), so the evidence is kept to about 2.2k tokens to leave room for the
// prompt and the answer.
export const CONTEXT_WORD_BUDGET = 1600
export const CONTEXT_NEIGHBOURS = 2

export const LLM_TEMPERATURE = 0.2
export const LLM_CONTEXT_WINDOW = 8192
export const HISTORY_QUESTIONS = 4
export const MIN_CARDS = 2
export const MAX_CARDS = 5
export const MAX_REQUESTED_CARDS = 10
export const TOP_UP_ROUNDS = 2
export const MAX_CARD_WORDS = 60
export const EXPLAIN_FIRST = true
export const EXPLANATION_WORDS = 150
export const CHECK_SUPPORT = true

// Models that run in the browser with WebGPU (WebLLM). Sizes are approximate downloads.
export const MODELS = [
  { name: 'Qwen2.5-3B-Instruct-q4f16_1-MLC', label: 'Qwen 2.5 3B', tier: 'Default, good balance', speed: 'medium',
    recommended: true, size_gb: 1.7, time: 'about 1 to 2 min per answer on a laptop',
    best_for: 'The same model family the team uses locally, at a size most laptops with a graphics chip can run.' },
  { name: 'Qwen2.5-1.5B-Instruct-q4f16_1-MLC', label: 'Qwen 2.5 1.5B', tier: 'Faster, weaker', speed: 'fast',
    size_gb: 0.9, time: 'under a minute per answer',
    best_for: 'For older laptops or a quick try. Cards are shorter and it misses more details.' },
  { name: 'Llama-3.2-3B-Instruct-q4f16_1-MLC', label: 'Llama 3.2 3B', tier: 'Alternative', speed: 'medium',
    size_gb: 1.8, time: 'about 1 to 2 min per answer',
    best_for: 'Fine for definitions; in the team’s tests its answers were terser than Qwen’s.' },
  { name: 'Qwen2.5-7B-Instruct-q4f16_1-MLC', label: 'Qwen 2.5 7B', tier: 'Best quality, needs a strong GPU', speed: 'slow',
    size_gb: 4.3, time: 'several minutes on most laptops',
    best_for: 'The team’s default model. Needs about 5 GB of graphics memory; use it on a desktop GPU or recent Mac.' },
]
export const DEFAULT_MODEL = MODELS[0].name

// Demo lectures prepared at build time (public/demo/index.json); these are attached to the first chat.
export const DEMO_ATTACH = ['03_Uninformed_Search.pdf', '04_Heuristic_Search_Astar.pdf', '11_Neural_Networks.pdf']
