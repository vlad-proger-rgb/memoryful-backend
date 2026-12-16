from typing import Annotated

from pydantic import Field, StringConstraints

NonNegative = Annotated[int, Field(ge=0)]
MonthNumber = Annotated[int, Field(ge=1, le=12)]
NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
