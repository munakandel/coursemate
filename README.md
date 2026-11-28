# CourseMate

A local RAG-based teaching assistant. Upload course PDFs and PPTX files, ask questions, and study generated question/answer flashcards. Conversations, messages, file attachments, and flashcard progress are saved in SQLite. Optional web search runs through your own SearXNG instance.

The application stack is free and open source and runs locally. Web searches still contact the upstream search engines configured in SearXNG.

## Folder structure

```
coursemate/
├── backend/                Python API (FastAPI)
│   ├── config.py           all settings (model, chunk size, threshold...)
│   ├── ingest.py           PDF/PPTX -> text -> clean -> chunks
│   ├── retriever.py        embeddings + ChromaDB + search + relevance check
│   ├── generator.py        local LLM (Ollama) -> flashcards (JSON)
│   ├── main.py             API: /upload /files /files/{id} /ask
│   ├── check_setup.py      verifies your installation
│   └── requirements.txt
├── frontend/               React + Vite + Swiper
│   ├── src/                app code
│   └── mock/               fake API responses
├── eval/
│   ├── test_questions.csv  in-content and out-of-content questions
│   ├── tune_threshold.py   picks the best relevance threshold
│   └── run_eval.py         full evaluation (accuracy, F1, source hit rate)
├── demo_files/             two small AI files for testing
└── docs/API_CONTRACT.md    agreed request/response formats
```

## Run it (after setup)

Terminal 1 - backend:
```bash
cd backend
venv\Scripts\activate        # Mac: source venv/bin/activate
uvicorn main:app --reload
```

Terminal 2 - frontend:
```bash
cd frontend
npm install                  # first time only
npm run dev
```

Open http://localhost:5173, start a conversation, attach files from `demo_files/`, and ask "What is A* search?".

## Optional local web search

Install Docker Desktop (or another Docker Compose implementation), then start SearXNG from the project root:

```bash
docker compose up -d searxng
```

SearXNG listens only on `127.0.0.1:8080`. In CourseMate, turn on **Allow web search** for the conversation. CourseMate sends the question to SearXNG, uses returned snippets as evidence, and preserves result URLs on the flashcards. Stop it with `docker compose stop searxng`.

To use a different instance, set `SEARXNG_URL` before starting the backend:

```powershell
$env:SEARXNG_URL = "http://127.0.0.1:8080"
```

## Optional Google Drive import

Google Drive is connected directly through its OAuth and Drive APIs; it is not required for local uploads or web search.

1. In Google Cloud Console, enable the Google Drive API and create an OAuth client of type **Web application**.
2. Add `http://127.0.0.1:8000/google/callback` as an authorized redirect URI.
3. Download the OAuth client JSON as `backend/client_secret.json`. This file is ignored by Git.
4. Install or update the backend requirements and restart FastAPI.
5. Use **Connect Google Drive** in the CourseMate library panel, then import a PDF, PPTX, Google Doc, or Google Slides file.

The local file browser requests read-only Drive access so it can list files. Native Docs export to PDF and Slides export to PPTX before entering the normal CourseMate ingestion pipeline. For a public multi-user deployment, replace the broad read-only browser with Google Picker and the narrower `drive.file` scope, and encrypt stored refresh tokens.

## Optional MCP server

`backend/mcp_server.py` exposes conversation-scoped course search, SearXNG search, Drive listing, and Drive import as MCP tools over local stdio. After installing the backend requirements, an MCP host can launch it with:

```text
command: <project>/backend/venv/Scripts/python.exe
args: [<project>/backend/mcp_server.py]
working directory: <project>/backend
```

The built-in Ollama flow uses the same services directly and keeps web search behind the visible per-conversation toggle. The MCP adapter is intended for an MCP-capable host; Ollama's Python client does not become an MCP client merely because the server is running.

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
   python check_setup.py            # should print 7/7
   ```

See the CourseMate Build Guide (Word) for full step-by-step instructions.

## Team workflow
- One branch per person: `ingestion`, `retrieval`, `ui`, `eval`.
- Merge into `main` through pull requests.
- Never commit course files, `venv/`, `node_modules/` or `backend/data/`.
