# CourseMate

A local RAG-based teaching assistant. Upload course PDFs and PPTX files (or paste a webpage link), ask questions, and study generated question/answer flashcards. Every card cites the page, slide or webpage section it came from. Conversations, messages, file attachments, and flashcard progress are saved in SQLite.

The application stack is free and open source and runs locally. The only outside requests are the webpages you choose to add (and Google Drive, if you connect it).

## Folder structure

```
coursemate/
├── backend/                    Python API (FastAPI)
│   ├── config.py               all settings (model, chunk size, threshold...)
│   ├── ingest.py               PDF/PPTX -> text -> clean -> chunks
│   ├── webpage.py              pasted URL -> readable text split at headings
│   ├── retriever.py            embeddings + ChromaDB + hybrid (BM25 + vector) search
│   ├── generator.py            local LLM (Ollama) -> flashcards (JSON)
│   ├── database.py             SQLite storage and schema migrations
│   ├── main.py                 API: /upload /webpages /files /ask /conversations
│   ├── reindex.py              rebuilds the search index from stored files
│   ├── mcp_server.py           optional MCP tools
│   ├── check_setup.py          verifies your installation
│   ├── tests/                  pytest suite
│   ├── requirements.txt        core packages
│   ├── requirements-optional.txt   Google Drive + MCP
│   └── requirements-dev.txt    pytest
├── frontend/                   React + Vite + Swiper
│   ├── src/                    app code
│   └── mock/                   fake API responses
├── eval/
│   ├── test_questions.csv      in-content and out-of-content questions
│   ├── tune_threshold.py       picks the best relevance threshold
│   └── run_eval.py             full evaluation (accuracy, F1, source hit rate)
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

Terminal 2 - frontend:
```bash
cd frontend
npm install                  # first time only
npm run dev
```

Open http://localhost:5173, start a conversation, attach files from `demo_files/`, and ask "What is A* search?". Follow-up questions such as "Is it optimal?" work too.

## First-time setup
1. Install Python 3.11, Node.js 20 LTS, Git and Ollama (all free).
2. `ollama pull llama3.2:3b`
3. Backend environment:
   ```bash
   cd backend
   python -m venv venv
   venv\Scripts\activate            # Mac: source venv/bin/activate
   pip install torch --index-url https://download.pytorch.org/whl/cpu
   pip install -r requirements.txt
   pip install -r requirements-optional.txt   # only for Google Drive / MCP
   python check_setup.py            # should print 7/7
   ```

See the CourseMate Build Guide (Word) for full step-by-step instructions.

## How answers are found

1. **Ingest.** PDF pages and PPTX slides are cleaned and split into chunks of about 180 words, which fits the embedding model's 256-token window. Cleaning removes headers and footers and normalises math look-alike characters, so `A∗` becomes `A*`.
2. **Retrieve.** Hybrid search runs over the files attached to the conversation: vector similarity (`all-MiniLM-L6-v2`) and BM25 keyword scores are combined with Reciprocal Rank Fusion. Slide build-ups (page 29 = page 28 + one bullet) are merged so the top 5 results are distinct.
3. **Refuse or answer.** If the best similarity is below `RELEVANCE_THRESHOLD`, CourseMate refuses. Exercise slides that only pose questions are never used as evidence.
4. **Generate.** `llama3.2:3b` writes 2–5 cards as schema-constrained JSON, citing the numbered evidence block. Cards citing anything that wasn't retrieved are dropped.

Follow-up questions are rewritten into standalone questions ("Is it optimal?" becomes "Is A* search optimal?") before searching.

After changing chunking or the embedding model in `config.py`, rebuild the index from the stored files, then re-tune the threshold:

```bash
cd backend
python reindex.py
python ../eval/tune_threshold.py
```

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

Google Drive is connected directly through its OAuth and Drive APIs. You don't need it for local uploads or webpages.

1. In Google Cloud Console, enable the Google Drive API and create an OAuth client of type **Web application**.
2. Add `http://127.0.0.1:8000/google/callback` as an authorized redirect URI.
3. Download the OAuth client JSON as `backend/client_secret.json`. This file is ignored by Git.
4. Run `pip install -r requirements-optional.txt` and restart FastAPI.
5. Use **Connect Google Drive** in the CourseMate library panel, then import a PDF, PPTX, Google Doc, or Google Slides file.

The local file browser requests read-only Drive access so it can list files. Native Docs export to PDF and Slides export to PPTX before entering the normal CourseMate ingestion pipeline. For a public multi-user deployment, replace the broad read-only browser with Google Picker and the narrower `drive.file` scope, and encrypt stored refresh tokens.

## Optional MCP server

`backend/mcp_server.py` exposes these tools over local stdio:
- conversation-scoped course search
- adding a webpage as a source
- Drive listing
- Drive import

After `pip install -r requirements-optional.txt`, an MCP host can launch it with:

```text
command: <project>/backend/venv/Scripts/python.exe
args: [<project>/backend/mcp_server.py]
working directory: <project>/backend
```

The built-in Ollama flow uses the same services directly. The MCP adapter is intended for an MCP-capable host; Ollama's Python client does not become an MCP client merely because the server is running.

## Team workflow
- One branch per person: `ingestion`, `retrieval`, `ui`, `eval`.
- Merge into `main` through pull requests.
- Never commit course files, `venv/`, `node_modules/` or `backend/data/`.
