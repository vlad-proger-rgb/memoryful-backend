import asyncio
from collections.abc import AsyncIterable, AsyncIterator

from app.ai.errors import ChatTurnStoppedError
from app.constants import CHAT_SILENCE_TIMEOUT_SECONDS, CHAT_STOPPED_BY_SILENCE


async def stop_when_silent[T](events: AsyncIterable[T]) -> AsyncIterator[T]:
    """A client-side `timeout` can't do this: Gemini's caps the whole reply, not the silence."""
    iterator = aiter(events)
    while True:
        try:
            async with asyncio.timeout(CHAT_SILENCE_TIMEOUT_SECONDS):
                event = await anext(iterator)
        except StopAsyncIteration:
            return
        except TimeoutError as e:
            raise ChatTurnStoppedError(CHAT_STOPPED_BY_SILENCE) from e
        yield event
