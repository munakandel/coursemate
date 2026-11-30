"""The library of sources: uploads, pasted webpages and Google Drive files."""
from fastapi import APIRouter, File, Form, UploadFile
from pydantic import BaseModel


from coursemate.integrations import google_drive
from coursemate.services import sources
from coursemate.storage import database as db

router = APIRouter(tags=["library"])


class WebpageAdd(BaseModel):
    url: str
    conversation_id: str


class DriveImport(BaseModel):
    conversation_id: str
    file_id: str
    access_token: str


@router.get("/files")
def list_files():
    return {"files": db.list_files()}



@router.post("/upload")
def upload(file: UploadFile = File(...), conversation_id: str = Form(...)):
    return sources.add_upload(conversation_id, file.filename, file.file)


@router.post("/webpages")
def add_webpage(body: WebpageAdd):
    return sources.add_webpage(body.conversation_id, body.url)


@router.delete("/files/{file_id}")
def delete_file(file_id: str):
    sources.delete_file(file_id)
    return {"deleted": file_id}


@router.get("/google/status")
def google_status():
    """Client ID, API key and app ID for the Google Picker, or what is missing."""
    return google_drive.status()


@router.post("/google/import")
def google_import(body: DriveImport):
    """Import one file picked in the Google Picker with the browser's short-lived token
    (scope drive.file: that file only)."""
    return sources.add_drive_file(body.conversation_id, body.file_id, body.access_token)
