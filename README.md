# CourseMate

A RAG-based teaching assistant. Upload AI course PDFs and PPTX files, ask questions in chat, and get answers as swipeable flashcards you can cross off. Questions not covered by the uploaded files are refused.

100% free and open source. Everything runs locally.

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

Open http://localhost:5173, upload the files in `demo_files/`, and ask "What is A* search?".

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
