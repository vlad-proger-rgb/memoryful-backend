from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.budget import get_ai_usage
from app.core.database import get_db
from app.core.deps import get_current_user
from app.schemas import AiUsage, Msg

router = APIRouter(
    prefix="/usage",
    tags=["AI Usage"],
)


@router.get("/me", response_model=Msg[AiUsage])
async def get_my_ai_usage(
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user())],
) -> Msg[AiUsage]:
    return Msg(code=200, msg="AI usage retrieved", data=await get_ai_usage(db, user_id))
