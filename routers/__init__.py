"""Router driver registry.

Import a driver module and it registers itself via `@register`. Callers pick a
driver by its `model` key with `get_driver()`.
"""

from .base import Message, Router, RouterError

_REGISTRY: dict[str, type[Router]] = {}


def register(cls: type[Router]) -> type[Router]:
    """Class decorator: add a Router subclass to the registry under its `model`."""
    key = cls.model
    if not key or key == "generic":
        raise ValueError(f"{cls.__name__} must set a unique `model`")
    if key in _REGISTRY:
        raise ValueError(f"duplicate router model {key!r}")
    _REGISTRY[key] = cls
    return cls


def get_driver(model: str) -> type[Router]:
    try:
        return _REGISTRY[model]
    except KeyError:
        raise RouterError(
            f"unknown model {model!r}; available: {', '.join(available_models()) or '(none)'}"
        )


def available_models() -> list[str]:
    return sorted(_REGISTRY)


def driver_table() -> list[tuple[str, str]]:
    """(model, description) pairs for every registered driver."""
    return [(k, _REGISTRY[k].description) for k in available_models()]


# Register built-in drivers. Add new device modules to this list.
from . import dlink_dwr500v  # noqa: E402,F401
from . import mercusys_mb118  # noqa: E402,F401

__all__ = [
    "Message", "Router", "RouterError",
    "register", "get_driver", "available_models", "driver_table",
]
