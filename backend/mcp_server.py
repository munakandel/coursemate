"""Optional stdio MCP adapter over CourseMate's local services."""
from fastapi import HTTPException
from mcp.server import MCPServer

import database as db
import retriever

mcp = MCPServer("CourseMate")
db.init_db()


def _api(call, *args):
    """Run a FastAPI route function, turning its HTTP errors into readable tool errors."""
    try:
        return call(*args)
    except HTTPException as exc:
        raise ValueError(exc.detail) from exc


@mcp.tool()
def list_conversations() -> list[dict]:
    """List local CourseMate conversations and their IDs."""
    return db.list_conversations()


@mcp.tool()
def search_course_material(query: str, conversation_id: str, limit: int = 5) -> list[dict]:
    """Search the files and webpages attached to one CourseMate conversation."""
    conversation = db.get_conversation(conversation_id)
    if not conversation:
        raise ValueError("Conversation not found")
    file_ids = db.conversation_file_ids(conversation_id)
    return retriever.search(query, k=min(max(limit, 1), 10), file_ids=file_ids)


@mcp.tool()
def add_webpage(url: str, conversation_id: str) -> dict:
    """Fetch one web page (or linked PDF) and attach it to a conversation as a source.

    Afterwards search_course_material and CourseMate's flashcards can use it, and
    cards cite the page's section headings with a link back to the URL.
    """
    # Import lazily so read-only MCP tools do not initialize the FastAPI application.
    from main import add_webpage as add, require_conversation
    _api(require_conversation, conversation_id)
    return _api(add, conversation_id, url)


if __name__ == "__main__":
    mcp.run(transport="stdio")
