from pydantic import BaseModel

from .arguments import MonthNumber, NonEmpty, NonNegative

__all__ = [
    "MonthNumber",
    "Msg",
    "NonEmpty",
    "NonNegative",
]


class Msg[T](BaseModel):
    code: int | None = None
    msg: str | None = None
    data: T | None = None
