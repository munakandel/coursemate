"""Optional Google Drive OAuth and selected-file import helpers."""
import io
import json
from pathlib import Path

import config
import database as db

# Read-only access lets the built-in file browser list a user's Drive. A production
# multi-user deployment should replace this with Google Picker + drive.file.
SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
TOKEN_KEY = "google_drive_token"
STATE_KEY = "google_oauth_state"

SUPPORTED_MIME_TYPES = {
    "application/pdf": (None, ".pdf"),
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": (None, ".pptx"),
    "application/vnd.google-apps.document": ("application/pdf", ".pdf"),
    "application/vnd.google-apps.presentation": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation", ".pptx"),
}


class DriveError(RuntimeError):
    pass


def configured():
    return config.GOOGLE_CLIENT_SECRETS.exists()


def _imports():
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import Flow
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaIoBaseDownload
    except ImportError as exc:
        raise DriveError("Install the optional Google packages: "
                         "pip install -r backend/requirements-optional.txt") from exc
    return Request, Credentials, Flow, build, MediaIoBaseDownload


def authorization_url():
    if not configured():
        raise DriveError("Add backend/client_secret.json to configure Google Drive")
    _, _, Flow, _, _ = _imports()
    flow = Flow.from_client_secrets_file(str(config.GOOGLE_CLIENT_SECRETS), scopes=SCOPES,
                                         redirect_uri=config.GOOGLE_REDIRECT_URI)
    url, state = flow.authorization_url(access_type="offline", include_granted_scopes="true",
                                        prompt="consent")
    db.set_setting(STATE_KEY, state)
    return url


def finish_authorization(code, state):
    if not state or state != db.get_setting(STATE_KEY):
        raise DriveError("Google OAuth state did not match")
    _, _, Flow, _, _ = _imports()
    flow = Flow.from_client_secrets_file(str(config.GOOGLE_CLIENT_SECRETS), scopes=SCOPES,
                                         state=state, redirect_uri=config.GOOGLE_REDIRECT_URI)
    flow.fetch_token(code=code)
    db.set_setting(TOKEN_KEY, flow.credentials.to_json())
    db.delete_setting(STATE_KEY)


def credentials():
    Request, Credentials, _, _, _ = _imports()
    raw = db.get_setting(TOKEN_KEY)
    if not raw:
        raise DriveError("Google Drive is not connected")
    creds = Credentials.from_authorized_user_info(json.loads(raw), SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        db.set_setting(TOKEN_KEY, creds.to_json())
    if not creds.valid:
        raise DriveError("Google Drive authorization has expired; connect again")
    return creds


def status():
    connected = False
    if configured() and db.get_setting(TOKEN_KEY):
        try:
            connected = credentials().valid
        except DriveError:
            connected = False
    return {"configured": configured(), "connected": connected}


def service():
    _, _, _, build, _ = _imports()
    return build("drive", "v3", credentials=credentials(), cache_discovery=False)


def list_files(query="", limit=50):
    mime_query = " or ".join(f"mimeType='{mime}'" for mime in SUPPORTED_MIME_TYPES)
    parts = ["trashed=false", f"({mime_query})"]
    if query.strip():
        # Drive query strings escape backslash first, then the quote.
        escaped = query.strip().replace("\\", "\\\\").replace("'", "\\'")
        parts.append(f"name contains '{escaped}'")
    response = service().files().list(
        q=" and ".join(parts), pageSize=min(limit, 100), orderBy="modifiedTime desc",
        fields="files(id,name,mimeType,modifiedTime,webViewLink)",
        spaces="drive", supportsAllDrives=True, includeItemsFromAllDrives=True,
    ).execute()
    return response.get("files", [])


def download_file(file_id):
    _, _, _, _, MediaIoBaseDownload = _imports()
    drive = service()
    meta = drive.files().get(fileId=file_id, fields="id,name,mimeType", supportsAllDrives=True).execute()
    mime = meta.get("mimeType")
    if mime not in SUPPORTED_MIME_TYPES:
        raise DriveError("CourseMate supports Drive PDFs, PowerPoints, Docs, and Slides")
    export_mime, extension = SUPPORTED_MIME_TYPES[mime]
    request = (drive.files().export_media(fileId=file_id, mimeType=export_mime)
               if export_mime else drive.files().get_media(fileId=file_id, supportsAllDrives=True))
    output = io.BytesIO()
    downloader = MediaIoBaseDownload(output, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    name = Path(meta["name"]).stem + extension
    return name, output.getvalue()


def disconnect():
    db.delete_setting(TOKEN_KEY)
    db.delete_setting(STATE_KEY)
