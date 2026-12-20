from enum import StrEnum


class AnalysisPurpose(StrEnum):
    """What a background AI job is generating. Each one picks its own chat model,
    so a cheap model can write daily insights while a stronger one reads the week."""

    day = "day"
    week = "week"


class ChatRole(StrEnum):
    user = "user"
    assistant = "assistant"


class MessageStatus(StrEnum):
    complete = "complete"
    failed = "failed"


class AiUsagePurpose(StrEnum):
    chat = "chat"
    day = "day"
    week = "week"


class AiRunName(StrEnum):
    chat = "chat"
    chat_plain = "chat (plain)"
    day_insights = "day insights"
    day_suggestions = "day suggestions"
    week_digest = "week digest"


class AiRunTrigger(StrEnum):
    user = "user"
    scheduled = "scheduled"


class Prompt(StrEnum):
    """A plain prompt file under `app/ai/prompts/`."""

    chat_system = "chat_system.md"
    system_base = "system_base.md"
    insights = "insights.md"
    suggestions = "suggestions.md"
    week_digest = "week_digest.md"
