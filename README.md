# CourseMate

A local RAG-based teaching assistant. Upload course PDFs and PPTX files (or paste a webpage link), ask questions, and study generated question/answer flashcards. Every card cites the page, slide or webpage section it came from. Conversations, messages, file attachments, and flashcard progress are saved in SQLite.

**Try it online:** [munakandel.github.io/coursemate](https://munakandel.github.io/coursemate/). The online demo runs entirely in your browser: files, chats and cards stay on your computer, and the language model (Qwen 2.5 3B by default) runs on your graphics chip through WebLLM. It needs a recent Chrome or Edge on a computer (or Safari 26 on a Mac) and downloads the model once (about 1.7 GB). Three sample AI lectures are ready to try. Webpages and Google Drive import need the local version.

How the demo is built: `frontend/src/lib/browser/` ports the backend's pipeline to JavaScript (same request parser, hybrid search, prompts and card checks), and `COURSEMATE_BROWSER=1 npm run build` swaps it in for `src/lib/api.js`. `.github/workflows/pages.yml` publishes it on every push to `main`. The local app is unchanged.

The application stack is free and open source and runs locally. The only outside requests are the webpages you choose to add (and Google Drive, if you connect it).

## Folder structure

```
coursemate/
├── backend/
│   ├── coursemate/             the backend package
│   │   ├── main.py             FastAPI app: routers, error handling, startup
│   │   ├── config.py           all settings (models, chunking, thresholds...)
│   │   ├── errors.py           UserError: messages meant for the student
│   │   ├── api/                HTTP routes only: chat, library, cards, llm (models)
│   │   ├── services/           sources (add files/webpages/Drive), pipeline (the ask
│   │   │                       flow), reindex (rebuild the search index)
│   │   ├── rag/                ingest (PDF/PPTX -> chunks), webpage, retriever (hybrid
│   │   │                       search), understand (what is being asked)
│   │   ├── llm/                generator (prompts + Ollama), cards (checking cards),
│   │   │                       catalog (which models exist / are installed)
│   │   ├── storage/            database (SQLite + migrations)
│   │   └── integrations/       google_drive, mcp_server
│   ├── main.py                 keeps `uvicorn main:app` working
│   ├── check_setup.py          verifies your installation
│   ├── tests/                  pytest suite
│   ├── requirements.txt        core packages
│   ├── requirements-optional.txt   MCP server
│   └── requirements-dev.txt    pytest
├── frontend/                   React + Vite + Swiper
│   └── src/
│       ├── App.jsx             layout: wires the hooks to the panels
│       ├── hooks/              useChats, useLibrary, useDeck (all app state)
│       ├── components/         FilesPanel, FlashcardDeck, ChatPanel, ModelPicker
│       └── lib/                api.js (backend calls), googlePicker.js
├── eval/
│   ├── test_questions.csv      original course question set
│   ├── demo_questions.csv      22 in-content + 12 off-topic questions for demo_files/
│   ├── compare_embeddings.py   compares embedding models on the demo set
│   ├── tune_threshold.py       picks the best relevance threshold
│   ├── run_eval.py             full evaluation (accuracy, F1, source hit rate)
│   ├── benchmark.py            answer quality: search vs. the exact pages, per model
│   └── benchmark_questions.json  15 questions with the pages and key points each needs
├── demo_files/                 small AI lecture files for testing
└── docs/API_CONTRACT.md        agreed request/response formats
```

## Run it (after setup)

Terminal 1 - backend:
```bash
cd backend
Set-ExecutionPolicy -Scope Process Bypass      # optional
venv\Scripts\activate                   # Mac: source venv/bin/activate
uvicorn main:app --reload               # or python -m uvicorn main:app --reload

```
(`uvicorn coursemate.main:app --reload` is the same app; `main:app` is kept for convenience.)

Terminal 2 - frontend:
```bash
cd frontend
npm install                  # first time only
npm run dev
```

Open http://localhost:5173, start a conversation, attach files from `demo_files/`, and ask "What is A* search?". Follow-up questions such as "Is it optimal?" work too.

## First-time setup
1. Install Python 3.11, Node.js 20 LTS, Git and Ollama (all free).
2. `ollama pull qwen2.5:7b` (the default; about 5 GB). On a laptop with less than 8 GB of RAM, `ollama pull llama3.2:3b` instead: CourseMate uses it when Qwen isn't installed. See *Choosing a model*.
3. Backend environment:
   ```bash
   cd backend
   python -m venv venv
   venv\Scripts\activate            # Mac: source venv/bin/activate
   pip install torch --index-url https://download.pytorch.org/whl/cpu
   pip install -r requirements.txt
   pip install -r requirements-optional.txt   # only for the MCP server
   python check_setup.py            # should print 7/7
   ```

See the CourseMate Build Guide (Word) for full step-by-step instructions.

## How answers are found

1. **Ingest.** PDF pages and PPTX slides are cleaned and split into chunks of about 180 words, which fits the embedding model's window. Cleaning removes headers and footers and normalises math look-alike characters, so `A∗` becomes `A*`.
2. **Retrieve.** Hybrid search runs over the files attached to the conversation: vector similarity (`BAAI/bge-small-en-v1.5`) and BM25 keyword scores are combined with Reciprocal Rank Fusion. Slide build-ups (page 29 = page 28 + one bullet) are merged so the top 5 results are distinct.
3. **Refuse or answer.** If the best similarity is below `RELEVANCE_THRESHOLD`, CourseMate refuses. Exercise slides that only pose questions are never used as evidence.
4. **Generate.** The model chosen in the top bar (default `qwen2.5:7b`) writes 2–5 cards, or exactly the number asked for, as schema-constrained JSON, citing every numbered evidence block it uses (a card comparing two lectures cites both). Citations of anything that wasn't retrieved are dropped, and so is a card left with none.

Follow-up questions are rewritten into standalone questions ("Is it optimal?" becomes "Is A* search optimal?") before searching.

After changing chunking or cleaning in `coursemate/rag/ingest.py`, rebuild the index from the stored files:

```bash
cd backend
python -m coursemate.services.reindex
```

### Embedding model

The default is `BAAI/bge-small-en-v1.5` (downloaded automatically, ~130 MB, on first start). Each embedding model has its own index and its own tuned settings in `config.EMBEDDING_PROFILES`; switching models (edit `EMBED_MODEL`, or set `COURSEMATE_EMBED_MODEL=all-MiniLM-L6-v2`) needs no manual step, because stored files are re-indexed for the new model when the backend starts.

To compare models and re-tune a refusal threshold on the demo lectures:

```bash
cd backend
python ../eval/compare_embeddings.py all-MiniLM-L6-v2 BAAI/bge-small-en-v1.5
```

On `eval/demo_questions.csv` (22 in-content, 12 off-topic questions):

| model | right lecture first | in top 5 | off-topic max / in-content min |
|---|---|---|---|
| bge-small-en-v1.5 (+ query prefix) | 22/22 | 22/22 | 0.604 / 0.658 (threshold 0.63) |
| all-MiniLM-L6-v2 | 21/22 | 22/22 | 0.325 / 0.467 (threshold 0.35) |

bge ranks slightly better; MiniLM leaves a wider gap between answerable and off-topic questions, so its refusals are more forgiving on unfamiliar material. Re-run the comparison on your own course files when you can.

### Answer-quality benchmark

`eval/benchmark.py` asks 15 questions about `demo_files/`: definitions, comparisons (some across lectures), questions whose caveat is on another page, and 3 the files can't answer. Each answerable question runs twice: with CourseMate's own search, and with the exact pages the answer needs. If answers are good with the exact pages but poor with search, retrieval is the problem; if they are poor both ways, the prompt or the model is. It indexes the demo files into `eval/.benchmark_data/` (never your app data) and needs Ollama running:

```bash
cd eval
..\backend\venv\Scripts\python benchmark.py --models llama3.2:3b qwen2.5:7b
```

Results go to `eval/results/`: scores (`.csv`), every card with its evidence (`.md`), and the raw run (`.json`; `--rescore` re-applies changed key-point patterns without calling a model). Key points are matched by simple patterns, so read the cards too.

Results on a laptop CPU (Nov 2026), with multi-source citations:

| model | evidence | right answer / refusal | needed pages found | needed pages cited | key points | avg time |
|---|---|---|---|---|---|---|
| `llama3.2:3b` | search | 12/15 | 96% | 54% | 54% | 22 s |
| `llama3.2:3b` | exact pages | 9/12 | – | 71% | 60% | 16 s |
| `qwen2.5:7b` | search | 15/15 | 96% | 92% | 79% | 43 s |
| `qwen2.5:7b` | exact pages | 12/12 | – | 100% | 81% | 27 s |

What it shows: search finds the needed pages (96%), so retrieval is not the bottleneck; the model is. `llama3.2:3b` refuses some yes/no questions even when handed the exact page ("Is A* guaranteed to find the least-cost path?"), and scores no better with the exact pages than with search. `qwen2.5:7b` answers every question it should, refuses the three it should, and cites the right pages. No model tried, including `llama3.1:8b` and `phi4` (14B), draws a conclusion the slides don't state, such as A* with h = 0 ranking paths like lowest-cost-first. Instead they repeat the nearby "when arc costs are equal" sentence, which is wrong for A*. Allowing the model to draw conclusions didn't fix that and made `llama3.2:3b` invent a Dijkstra complexity, so the prompt still says "only state what the context says". Catching cards their cited page doesn't support needs a separate check.

## Choosing a model

The **Model** menu in the top bar lists the Ollama models CourseMate knows, marks the ones installed on this computer (others are greyed out with the `ollama pull` command to get them), and saves the choice per computer. **Which model?** explains the trade-offs, measured on a laptop CPU for 5 cards:

| model | time | result |
|---|---|---|
| `qwen2.5:7b` ★ (default) | ~5 min | all cards on-topic, full sentences, correct |
| `llama3.2:3b` | ~2 min | fast; some fragment answers, occasional refusals |
| `phi4` (14B) | ~8 min | most accurate; needs 16 GB RAM |
| `llama3.1:8b` | ~4 min | correct but terse |
| `deepseek-r1:7b` | ~5 min | reasoning model; vague for flashcards |
| `gemma2:2b` | fastest | for old laptops; weakest |

## Webpages as sources

Paste a link under **Add a webpage** in the library panel. CourseMate fetches that one page and keeps its readable text. Navigation, scripts, reference lists and `[edit]`/`[12]` markers are dropped. The text is split at the page's headings and indexed like any other file in the current conversation. Cards cite `Page title, section "Heading"` and link back to the page. A link that serves a PDF, such as an arXiv paper, goes through the normal PDF pipeline.

Pages behind a login, or built entirely by JavaScript, have no readable HTML. Save those as PDF and upload them instead.

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest
```

The tests use temporary folders and a mocked LLM, so they never touch `backend/data/` and don't need Ollama running.

## Optional Google Drive import

Students pick **one file** in Google's own picker; CourseMate gets access to that file only (scope `drive.file`), downloads it once and indexes it like an upload. No CourseMate login is needed, nothing is stored, and the app can never browse the rest of their Drive. Google Docs are exported to PDF and Google Slides to PPTX.

One-time setup in [Google Cloud Console](https://console.cloud.google.com/) (free):

1. In the project, enable the **Google Picker API** and the **Google Drive API** (APIs & Services → Library).
2. **OAuth consent screen**: user type *External*, scope `.../auth/drive.file`; while in *Testing*, add each teammate's Google account under *Test users*.
3. **Credentials → OAuth client ID**, type *Web application*, with authorized JavaScript origins `http://localhost:5173` and `http://127.0.0.1:5173` (no redirect URI needed). Download the JSON into `backend/` (any `client_secret*.json` name; it is git-ignored). Only the client ID is used; browser apps don't use the secret.
4. **Credentials → API key**, restricted to the *Google Picker API* and to websites `http://localhost:5173/*` and `http://127.0.0.1:5173/*`. Put it in `backend/.env` (git-ignored):
   ```
   GOOGLE_API_KEY=your-key
   ```
5. Restart the backend. **Add from Google Drive** in the library panel becomes active; until then it says what is missing.

To let anyone (not just test users) use it, publish the consent screen. `drive.file` is not a sensitive scope, so Google asks for basic app information (privacy policy, homepage), not a security assessment.

## Optional MCP server

`backend/coursemate/integrations/mcp_server.py` exposes these tools over local stdio:
- conversation-scoped course search
- adding a webpage as a source

After `pip install -r requirements-optional.txt`, an MCP host can launch it with:

```text
command: <project>/backend/venv/Scripts/python.exe
args: [-m, coursemate.integrations.mcp_server]
working directory: <project>/backend
```

The built-in Ollama flow uses the same services directly. The MCP adapter is intended for an MCP-capable host; Ollama's Python client does not become an MCP client merely because the server is running.

## Team workflow
- One branch per person: `ingestion`, `retrieval`, `ui`, `eval`.
- Merge into `main` through pull requests.
- Never commit course files, `venv/`, `node_modules/` or `backend/data/`.
