"""Flashcards: mark reviewed, remove (and restore), clear a chat's deck."""
from fastapi import APIRouter
from pydantic import BaseModel

from coursemate.errors import NotFound, UserError
from coursemate.storage import database as db

router = APIRouter(tags=["flashcards"])


class CardUpdate(BaseModel):
    status: str


def _set_status(card_id, status):
    card = db.update_card_status(card_id, status)
    if not card:
        raise NotFound("Flashcard not found")
    return card


@router.patch("/flashcards/{card_id}")
def update_card(card_id: str, body: CardUpdate):
    """Mark reviewed ("done"), back to "unread", or restore a removed card ("unread")."""
    if body.status not in {"unread", "done"}:
        raise UserError("status must be 'unread' or 'done'")
    return _set_status(card_id, body.status)


@router.delete("/flashcards/{card_id}")
def remove_card(card_id: str):
    """Hide a card the student doesn't want. It is kept as 'removed' so later requests in
    this chat treat it as a repeat and don't generate it again."""
    return _set_status(card_id, "removed")


@router.delete("/conversations/{conversation_id}/flashcards")
def clear_cards(conversation_id: str):
    db.require_conversation(conversation_id)
    return {"deleted": db.clear_cards(conversation_id)}
