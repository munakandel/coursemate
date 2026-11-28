"""Optional stdio MCP adapter over CourseMate's services.

Run from backend/ (pip install -r requirements-optional.txt):
    python -m coursemate.integrations.mcp_server
"""
from mcp.server import MCPServer

from coursemate.rag import retriever
from coursemate.services import sources
from coursemate.storage import database as db

mcp = MCPServer("CourseMate")
db.init_db()


@mcp.tool()
def list_conversations() -> list[dict]:
    """List local CourseMate conversations and their IDs."""
    return db.list_conversations()


@mcp.tool()
def search_course_material(query: str, conversation_id: str, limit: int = 5) -> list[dict]:
    """Search the files and webpages attached to one CourseMate conversation."""
    db.require_conversation(conversation_id)
    file_ids = db.conversation_file_ids(conversation_id)
    return retriever.search(query, k=min(max(limit, 1), 10), file_ids=file_ids)


@mcp.tool()
def add_webpage(url: str, conversation_id: str) -> dict:
    """Fetch one web page (or linked PDF) and attach it to a conversation as a source.

    Afterwards search_course_material and CourseMate's flashcards can use it, and
    cards cite the page's section headings with a link back to the URL.
    """
    return sources.add_webpage(conversation_id, url)


if __name__ == "__main__":
    mcp.run(transport="stdio")
