from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.font_awesome import FAIcon


class DigestSection(BaseModel):
    description: str
    icon: FAIcon | None = None
    content: str


class WeekDigestDraft(BaseModel):
    title: str
    summary: str
    sections: list[DigestSection]


def bounded_week_digest_draft(max_sections: int) -> type[WeekDigestDraft]:
    """Tell the model the cap through the schema only: a reply that overshoots still validates."""
    plural = "section" if max_sections == 1 else "sections"

    class BoundedWeekDigestDraft(WeekDigestDraft):
        model_config = ConfigDict(title="WeekDigestDraft")

        sections: Annotated[
            list[DigestSection],
            Field(
                json_schema_extra={"maxItems": max_sections},
                description=(
                    f"At most {max_sections} {plural}, and fewer is better. "
                    "An empty list beats a section that only recaps a day."
                ),
            ),
        ]

    return BoundedWeekDigestDraft
