"""
Optional Google Drive import through Google's own file picker.

The browser does the Google part: the student signs in to Google in a popup, picks ONE
file in the Google Picker, and the app receives a short-lived access token that only
works for the files they picked (scope drive.file). The backend downloads that file
once with the token and indexes it like an upload. Nothing is stored afterwards, and
the app can never list or read the rest of the student's Drive.

Setup (Google Cloud Console, one time): a project with the Google Picker API and the
Google Drive API enabled, an OAuth client of type "Web application" whose authorized
JavaScript origins include the app's address, and an API key. Put the client JSON in
backend/ (client_secret*.json, git-ignored) and the key in backend/.env:
    GOOGLE_API_KEY=...
The client secret inside the JSON is not used: browser apps don't need one.
"""
import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from coursemate import config
from coursemate.errors import UserError
from coursemate.net import SSL_CONTEXT

SCOPE = "https://www.googleapis.com/auth/drive.file"
DRIVE = "https://www.googleapis.com/drive/v3/files"

# Drive type -> (export as, extension). Google Docs/Slides are exported to PDF/PPTX.
SUPPORTED_MIME_TYPES = {
    "application/pdf": (None, ".pdf"),
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": (None, ".pptx"),
    "application/vnd.google-apps.document": ("application/pdf", ".pdf"),
    "application/vnd.google-apps.presentation": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation", ".pptx"),
}


class DriveError(UserError):
    pass


def client_id():
    """The OAuth client ID from the downloaded client JSON, or None."""
    path = config.google_client_file()
    if not path:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    info = data.get("web") or data.get("installed") or {}
    return info.get("client_id")


def status():
    """What the frontend needs to open the picker (all of it is public by design),
    plus what is still missing from the setup."""
    cid, key = client_id(), config.GOOGLE_API_KEY
    missing = []
    if not cid:
        missing.append("the OAuth client JSON (client_secret*.json) in backend/")
    if not key:
        missing.append("GOOGLE_API_KEY in backend/.env")
    return {"configured": not missing, "missing": missing, "client_id": cid, "api_key": key or None,
            # The Picker's app ID is the Cloud project number: the client ID's first part.
            "app_id": cid.split("-")[0] if cid else None, "scope": SCOPE,
            "mime_types": list(SUPPORTED_MIME_TYPES)}


def _get(url, token, limit=None):
    request = Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urlopen(request, timeout=60, context=SSL_CONTEXT) as response:
            data = response.read(limit + 1 if limit else -1)
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise DriveError("Google refused access to that file. Pick it again in the Drive picker.") from exc
        if exc.code == 404:
            raise DriveError("That Drive file was not found or is not shared with CourseMate.") from exc
        raise DriveError(f"Google Drive answered {exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise DriveError(f"Could not reach Google Drive ({getattr(exc, 'reason', exc)})") from exc
    if limit and len(data) > limit:
        raise DriveError(f"Files larger than {config.MAX_UPLOAD_MB} MB are not supported.")
    return data


def download_file(file_id, access_token):
    """Download (or export) one picked file. Returns (filename, bytes)."""
    if not access_token:
        raise DriveError("Missing Google access token: pick the file again.")
    fid = quote(file_id, safe="")
    meta = json.loads(_get(f"{DRIVE}/{fid}?" + urlencode(
        {"fields": "id,name,mimeType", "supportsAllDrives": "true"}), access_token))
    mime = meta.get("mimeType")
    if mime not in SUPPORTED_MIME_TYPES:
        raise DriveError("CourseMate can import Drive PDFs, PowerPoints, Google Docs and Google Slides.")
    export_mime, extension = SUPPORTED_MIME_TYPES[mime]
    if export_mime:
        url = f"{DRIVE}/{fid}/export?" + urlencode({"mimeType": export_mime})
    else:
        url = f"{DRIVE}/{fid}?" + urlencode({"alt": "media", "supportsAllDrives": "true"})
    content = _get(url, access_token, limit=config.MAX_UPLOAD_MB * 1024 * 1024)
    name = meta.get("name") or "drive-file"
    stem = name.rsplit(".", 1)[0] if name.lower().endswith((".pdf", ".pptx")) else name
    return stem + extension, content
