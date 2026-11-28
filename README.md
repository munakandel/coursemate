# CourseMate

A local RAG-based teaching assistant. Upload course PDFs and PPTX files, ask questions, and study generated question/answer flashcards. You can also paste a webpage link as a source. Conversations, messages, file attachments, and flashcard progress are saved in SQLite.

The application stack is free and open source and runs locally. The only outside requests are the webpages you choose to add (and Google Drive, if you connect it).

## Folder structure

```
coursemate/
├── backend/                Python API (FastAPI)
│   ├── config.py           all settings (model, chunk size, threshold...)
│   ├── ingest.py           PDF/PPTX -> text -> clean -> chunks
│   ├── webpage.py          fetch a pasted URL -> readable text split at headings
│   ├── retriever.py        embeddings + ChromaDB + hybrid (BM25 + vector) search
│   ├── reindex.py          rebuild the vector index from stored uploads
│   ├── generator.py        local LLM (Ollama) -> flashcards (JSON)
│   ├── main.py             API: /upload /webpages /files /ask /conversations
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

## How answers are found

1. **Ingest.** PDF pages and PPTX slides are cleaned (headers, footers and math look-alike characters such as `A∗` are normalised) and split into chunks of about 180 words. That fits the embedding model's 256-token window.
2. **Retrieve.** Hybrid search: vector similarity (`all-MiniLM-L6-v2`) and BM25 keyword scores are fused with Reciprocal Rank Fusion, limited to the files attached to the conversation. Slide build-ups (page 29 = page 28 + one bullet) are merged so the top 5 are distinct.
3. **Refuse or answer.** If the best cosine similarity is below `RELEVANCE_THRESHOLD`, CourseMate refuses. Exercise slides that only pose questions are not used as evidence.
4. **Generate.** `llama3.2:3b` writes 2–5 cards as schema-constrained JSON and cites the numbered evidence block. A card citing anything that wasn't retrieved is dropped.

Follow-up questions such as "Is it optimal?" are rewritten into standalone questions ("Is A* search optimal?") before searching.

After changing chunking or the embedding model, rebuild the index from the stored files:

```bash
cd backend
python reindex.py
```

## Webpages as sources

Paste a link under **Add a webpage** in the library panel. CourseMate fetches that one page and keeps the readable text, dropping navigation, scripts, reference lists and `[edit]`/`[12]` markers. It then splits the text at its headings and indexes it like any other file in the current conversation. Cards cite `Page title, section "Heading"` and link back to the page. A link that serves a PDF (for example an arXiv paper) goes through the normal PDF pipeline.

Pages behind a login, or built entirely by JavaScript, have no readable HTML to fetch. Save those as PDF and upload them instead.

## Optional Google Drive import

Google Drive is connected directly through its OAuth and Drive APIs; it is not required for local uploads or webpages.

1. In Google Cloud Console, enable the Google Drive API and create an OAuth client of type **Web application**.
2. Add `http://127.0.0.1:8000/google/callback` as an authorized redirect URI.
3. Download the OAuth client JSON as `backend/client_secret.json`. This file is ignored by Git.
4. Install or update the backend requirements and restart FastAPI.
5. Use **Connect Google Drive** in the CourseMate library panel, then import a PDF, PPTX, Google Doc, or Google Slides file.

The local file browser requests read-only Drive access so it can list files. Native Docs export to PDF and Slides export to PPTX before entering the normal CourseMate ingestion pipeline. For a public multi-user deployment, replace the broad read-only browser with Google Picker and the narrower `drive.file` scope, and encrypt stored refresh tokens.

## Optional MCP server

`backend/mcp_server.py` exposes conversation-scoped course search, adding a webpage as a source, Drive listing, and Drive import as MCP tools over local stdio. After installing the backend requirements, an MCP host can launch it with:

```text
command: <project>/backend/venv/Scripts/python.exe
args: [<project>/backend/mcp_server.py]
working directory: <project>/backend
```

The built-in Ollama flow uses the same services directly. The MCP adapter is intended for an MCP-capable host; Ollama's Python client does not become an MCP client merely because the server is running.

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
