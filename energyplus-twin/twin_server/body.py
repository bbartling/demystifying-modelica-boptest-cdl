"""Request bodies. Python reads NaN and Infinity in JSON, but no answer can hold them, so one stored value would spoil every list with it."""
from __future__ import annotations

import math
from typing import Any

from pydantic import BaseModel, model_validator


DEEPEST = 60


def problem(value: Any) -> str | None:
    """Without recursion, because the depth is the choice of the client."""
    rest = [(value, 0)]
    while rest:
        v, depth = rest.pop()
        if depth > DEEPEST:
            return f"the body is nested more than {DEEPEST} levels deep"
        if isinstance(v, (int, float)):
            try:
                if not math.isfinite(v):
                    return "numbers must be finite; NaN and Infinity are not JSON"
            except OverflowError:
                return "a number is too large"
        elif isinstance(v, dict):
            rest += [(x, depth + 1) for x in v.values()]
        elif isinstance(v, (list, tuple)):
            rest += [(x, depth + 1) for x in v]
    return None


class RequestBody(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def only_plain_values(cls, body: Any) -> Any:
        if found := problem(body):
            raise ValueError(found)
        return body
