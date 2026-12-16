import logging
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.sse import EventSourceResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.services.completions import ChatAgent
from app.core.database import get_db
from app.core.deps import get_current_user, get_session_id, require_ai_budget
from app.core.security import oauth2_scheme
from app.schemas import CompletionCreate, CompletionResponse, Msg

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/completions",
    tags=["AI Completions"],
)


@router.post("/", response_model=Msg[CompletionResponse], dependencies=[Depends(require_ai_budget)])
async def create_completion(
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user())],
    session_id: Annotated[UUID, Depends(get_session_id)],
    data: CompletionCreate,
    # Same bearer get_current_user already validated; captured here so the agent
    # loop can forward it to the MCP server for per-user data isolation.
    access_token: Annotated[str, Depends(oauth2_scheme)],
) -> Msg[CompletionResponse]:
    try:
        chat, message = await ChatAgent(db).run_completion(
            user_id,
            chat_id=data.chat_id,
            model_id=data.model_id,
            content=data.content,
            session_id=session_id,
            access_token=access_token,
        )
    except HTTPException:
        raise
    except Exception as e:
        # Any provider failure lands here; the cause goes to the logs, not the client.
        logger.exception("Completion failed for user %s", user_id)
        raise HTTPException(
            502,
            "The AI provider could not complete this request. "
            "Please try again, or pick a different model.",
        ) from e

    return Msg(
        code=200,
        msg="Completion generated",
        data=CompletionResponse(chat_id=chat.id, title=chat.title, message=message),
    )


@router.post(
    "/stream", response_class=EventSourceResponse, dependencies=[Depends(require_ai_budget)]
)
async def stream_completion(
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: Annotated[UUID, Depends(get_current_user())],
    session_id: Annotated[UUID, Depends(get_session_id)],
    data: CompletionCreate,
    access_token: Annotated[str, Depends(oauth2_scheme)],
) -> AsyncIterator[dict]:
    """Same as POST /completions, streamed as SSE: start -> token/toolCall/toolResult -> done."""
    try:
        async for event in ChatAgent(db).stream_completion(
            user_id,
            chat_id=data.chat_id,
            model_id=data.model_id,
            content=data.content,
            session_id=session_id,
            access_token=access_token,
        ):
            yield event
    except HTTPException as e:
        yield {"type": "error", "message": e.detail}
    except Exception:
        logger.exception("Streamed completion failed for user %s", user_id)
        yield {
            "type": "error",
            "message": "The AI provider could not complete this request. "
            "Please try again, or pick a different model.",
        }
