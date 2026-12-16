from typing import Any

from langchain_core.language_models import LanguageModelInput
from langchain_openai import ChatOpenAI


class VertexMaaSChatOpenAI(ChatOpenAI):
    """Vertex's OpenAI-compat shim 400s on messages with no content, and tool-call turns have
    none, so they get a single space."""

    stream_usage: bool | None = True

    def _get_request_payload(
        self, input_: LanguageModelInput, *, stop: list[str] | None = None, **kwargs: Any
    ) -> dict:
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        for message in payload["messages"]:
            if message.get("tool_calls") and not message.get("content"):
                message["content"] = " "
        return payload
