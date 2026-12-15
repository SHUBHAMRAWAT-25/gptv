"""POST /spell — SymSpell suggestions for the chat composer."""

from fastapi import APIRouter
from pydantic import BaseModel, Field

from apex_backend.core.logging.structured_logging import get_logger
from apex_backend.spell.service import suggest_word

logger = get_logger("apex.spell")
router = APIRouter(tags=["spell"])


class SpellRequest(BaseModel):
    word: str = Field(min_length=1, max_length=40)


class SpellResponse(BaseModel):
    suggestions: list[str]
    accept: str | None = None


@router.post("/spell", response_model=SpellResponse)
async def spell(body: SpellRequest) -> SpellResponse:
    try:
        result = suggest_word(body.word)
    except Exception:
        logger.exception("Spell lookup failed")
        return SpellResponse(suggestions=[], accept=None)
    return SpellResponse(suggestions=result["suggestions"], accept=result["accept"])
