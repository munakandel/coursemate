"""Conversations and asking questions."""
from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from coursemate.errors import NotFound, UserError
from coursemate.services import pipeline
from coursemate.storage import database as db

router = APIRouter(tags=["chat"])


class ConversationCreate(BaseModel):
    title: str = "New conversation"


class ConversationUpdate(BaseModel):
    title: Optional[str] = None


class ConversationFiles(BaseModel):
    file_ids: list[str] = Field(default_factory=list)


class Question(BaseModel):
    question: str
    conversation_id: str


@router.get("/conversations")
def list_conversations():
    return {"conversations": db.list_conversations()}


@router.post("/conversations")
def create_conversation(body: ConversationCreate):
    return db.create_conversation(body.title.strip() or "New conversation")


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str):
    conversation = db.require_conversation(conversation_id)
    return {**conversation,
            "attached_file_ids": db.conversation_file_ids(conversation_id),
            "messages": db.list_messages(conversation_id),
            "cards": db.list_cards(conversation_id)}


@router.patch("/conversations/{conversation_id}")
def rename_conversation(conversation_id: str, body: ConversationUpdate):
    db.require_conversation(conversation_id)
    return db.update_conversation(conversation_id, title=body.title)


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str):
    db.require_conversation(conversation_id)
    db.delete_conversation(conversation_id)
    return {"deleted": conversation_id}


@router.put("/conversations/{conversation_id}/files")
def set_files(conversation_id: str, body: ConversationFiles):
    db.require_conversation(conversation_id)
    existing = {item["file_id"] for item in db.list_files()}
    if any(file_id not in existing for file_id in body.file_ids):
        raise UserError("One or more files do not exist")
    db.set_conversation_files(conversation_id, body.file_ids)
    return {"attached_file_ids": db.conversation_file_ids(conversation_id)}


# One file at a time: two quick clicks on different files can't overwrite each other,
# as two whole-list PUTs arriving out of order would.
@router.put("/conversations/{conversation_id}/files/{file_id}")
def attach_file(conversation_id: str, file_id: str):
    db.require_conversation(conversation_id)
    if not db.get_file(file_id):
        raise NotFound("That file does not exist")
    db.attach_file(conversation_id, file_id)
    db.touch_conversation(conversation_id)
    return {"attached_file_ids": db.conversation_file_ids(conversation_id)}


@router.delete("/conversations/{conversation_id}/files/{file_id}")
def detach_file(conversation_id: str, file_id: str):
    db.require_conversation(conversation_id)
    db.detach_file(conversation_id, file_id)
    db.touch_conversation(conversation_id)
    return {"attached_file_ids": db.conversation_file_ids(conversation_id)}


@router.post("/ask")
def ask(body: Question):
    return pipeline.ask(db.require_conversation(body.conversation_id), body.question)
