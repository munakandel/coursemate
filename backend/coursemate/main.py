"""CourseMate FastAPI application. Run from backend/:  uvicorn coursemate.main:app --reload"""
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from coursemate import config
from coursemate.api import cards, chat, library, llm
from coursemate.errors import UserError
from coursemate.services import reindex
from coursemate.storage import database as db

app = FastAPI(title="CourseMate API", version="2.0")
app.add_middleware(CORSMiddleware, allow_origins=config.FRONTEND_ORIGINS,
                   allow_methods=["*"], allow_headers=["*"])
for module in (chat, library, cards, llm):
    app.include_router(module.router)


@app.exception_handler(UserError)
def user_error(_request: Request, exc: UserError):
    """Any UserError raised below the API becomes {"detail": message} with its status."""
    return JSONResponse(status_code=exc.status, content={"detail": str(exc)})


@app.get("/health")
def health():
    return {"status": "ok"}


config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
config.CHROMA_DIR.mkdir(parents=True, exist_ok=True)
db.init_db()
reindex.index_missing()      # e.g. after switching embedding model: fill its fresh index
