"""Request bodies. Python reads NaN and Infinity in JSON, but no answer can hold them, so one stored value would spoil every list with it."""
from __future__ import annotations

import math
from typing import Any

from pydantic import BaseModel, model_validator


def finite(value: Any) -> bool:
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(finite(v) for v in value.values())
    return all(finite(v) for v in value) if isinstance(value, (list, tuple)) else True


class RequestBody(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def only_finite_numbers(cls, body: Any) -> Any:
        if not finite(body):
            raise ValueError("numbers must be finite; NaN and Infinity are not JSON")
        return body
