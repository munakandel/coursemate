"""Choosing the local model that writes the cards."""
from fastapi import APIRouter
from pydantic import BaseModel

from coursemate.llm import catalog

router = APIRouter(tags=["models"])


class ModelChoice(BaseModel):
    name: str


@router.get("/models")
def list_models():
    """Catalog of chat models with installed flags, guidance and the current choice."""
    return catalog.list_models()


@router.put("/models/selected")
def select_model(body: ModelChoice):
    return {"selected": catalog.select(body.name)}
