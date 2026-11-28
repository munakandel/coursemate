"""Optional stdio MCP adapter over CourseMate's local services."""
from mcp.server import MCPServer

import database as db
import google_drive
import retriever
import web_search as searxng

mcp = MCPServer("CourseMate")
db.init_db()


@mcp.tool()
def list_conversations() -> list[dict]:
    """List local CourseMate conversations and their IDs."""
    return db.list_conversations()


@mcp.tool()
def search_course_material(query: str, conversation_id: str, limit: int = 5) -> list[dict]:
    """Search only the course files attached to one CourseMate conversation."""
    conversation = db.get_conversation(conversation_id)
    if not conversation:
        raise ValueError("Conversation not found")
    file_ids = db.conversation_file_ids(conversation_id)
    return retriever.search(query, k=min(max(limit, 1), 10), file_ids=file_ids)


@mcp.tool()
def search_web(query: str, limit: int = 5) -> list[dict]:
    """Search the web through the locally configured SearXNG instance."""
    return searxng.search(query, limit=min(max(limit, 1), 10))


@mcp.tool()
def list_google_drive_files(query: str = "") -> list[dict]:
    """List supported files after the user connects Google Drive in CourseMate."""
    return google_drive.list_files(query)


@mcp.tool()
def import_google_drive_file(file_id: str, conversation_id: str) -> dict:
    """Import a user-selected Google Drive file into a CourseMate conversation."""
    # Import lazily so read-only MCP tools do not initialize the FastAPI application.
    from main import DriveImport, google_import
    return google_import(DriveImport(file_id=file_id, conversation_id=conversation_id))


if __name__ == "__main__":
    mcp.run(transport="stdio")
