"""Strict reconstruction of canonical analytics records from SQLite JSON."""

from __future__ import annotations

import types
from dataclasses import fields, is_dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Union, get_args, get_origin, get_type_hints


def from_canonical(cls: type, payload: dict[str, object]):
    """Rebuild a typed dataclass; its normal hash validation still runs."""

    if not is_dataclass(cls):
        raise TypeError(f"Expected a dataclass type, got {cls!r}")
    hints = get_type_hints(cls)
    values = {
        field.name: _convert(hints[field.name], payload[field.name])
        for field in fields(cls)
        if field.name in payload
    }
    return cls(**values)


def _convert(annotation: Any, value: Any) -> Any:
    if annotation is Any:
        return value
    if value is None:
        return None
    origin = get_origin(annotation)
    arguments = get_args(annotation)
    if origin in (Union, types.UnionType):
        for candidate in arguments:
            if candidate is type(None):
                continue
            try:
                return _convert(candidate, value)
            except (TypeError, ValueError, KeyError):
                continue
        raise TypeError(f"Value does not match {annotation!r}")
    if origin is tuple:
        if len(arguments) == 2 and arguments[1] is Ellipsis:
            return tuple(_convert(arguments[0], item) for item in value)
        return tuple(
            _convert(item_type, item)
            for item_type, item in zip(arguments, value, strict=True)
        )
    if origin is list:
        return [_convert(arguments[0], item) for item in value]
    if origin is dict:
        return {
            _convert(arguments[0], key): _convert(arguments[1], item)
            for key, item in value.items()
        }
    if annotation is datetime:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("Persisted datetime is not timezone-aware")
        return parsed
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return annotation(value)
    if isinstance(annotation, type) and is_dataclass(annotation):
        if not isinstance(value, dict):
            raise TypeError(f"Expected object for {annotation.__name__}")
        return from_canonical(annotation, value)
    if annotation in (str, int, float, bool):
        if not isinstance(value, annotation):
            raise TypeError(f"Expected {annotation.__name__}")
        return value
    return value
