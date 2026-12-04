from functools import cache
from typing import TYPE_CHECKING

from app.ai.schemas import AiRunMetadata
from app.core.settings import get_settings

if TYPE_CHECKING:
    from langchain_core.callbacks import BaseCallbackHandler
    from langchain_core.runnables import RunnableConfig
    from langsmith import Client

    from app.ai.usage import UsageRecorder

settings = get_settings()


@cache
def _client() -> "Client":
    from langsmith import Client

    return Client(
        api_url=settings.langsmith_endpoint,
        api_key=settings.langsmith_api_key,
        hide_inputs=not settings.ai_tracing_include_content,
        hide_outputs=not settings.ai_tracing_include_content,
    )


def usage_recorder(metadata: AiRunMetadata) -> "UsageRecorder | None":
    from app.ai.usage import UsageRecorder

    # Local mode runs another model under the catalog row, so its prices don't apply.
    if settings.llm_mode == "local":
        return None
    return UsageRecorder(metadata.model, user_id=metadata.user_id, purpose=metadata.purpose)


def ai_run_config(
    metadata: AiRunMetadata, recorder: "UsageRecorder | None" = None
) -> "RunnableConfig":
    """Callbacks and metadata given at the top of a run reach every model and tool call in it.
    Pass `recorder` to keep a handle on it; otherwise one is made for the run."""
    from langchain_core.tracers.langchain import LangChainTracer
    from langsmith.address import agent_address

    callbacks: list[BaseCallbackHandler] = []
    if usage := recorder or usage_recorder(metadata):
        callbacks.append(usage)
    if settings.ai_tracing_enabled:
        address = agent_address(settings.ai_tracing_agent_id, settings.ai_tracing_environment)
        callbacks.append(LangChainTracer(client=_client(), address=address))
    return {
        "callbacks": callbacks,
        "metadata": metadata.model_dump(mode="json", exclude_none=True),
    }


def flush_traces() -> None:
    if not _client.cache_info().currsize:
        return
    from langchain_core.tracers.langchain import wait_for_all_tracers

    wait_for_all_tracers()
    _client().flush()
