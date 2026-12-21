"""Router driver registry.

Import a driver module and it registers itself via `@register`. Callers pick a
driver by its `model` key with `get_driver()`.
"""

import urllib.error
import urllib.request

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


def detect(host: str, timeout: int = 10) -> tuple[type[Router], str]:
    """Identify the router at `host` from its login page, without logging in.

    Returns (driver class, model name the device reports). Raises RouterError
    if the page can't be fetched, or no driver (or more than one) matches.
    """
    url = f"http://{host}/"
    # Some firmware (TP-Link/Mercusys) rejects requests without a Referer.
    req = urllib.request.Request(url, headers={"Referer": url})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            page = resp.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        raise RouterError(f"cannot reach router at {url}: {reason}") from e

    hits = []
    for key in available_models():
        name = _REGISTRY[key].identify(page)
        if name:
            hits.append((_REGISTRY[key], name))
    if not hits:
        raise RouterError(
            f"could not identify the router at {host}; pass --model "
            f"(supported: {', '.join(available_models())})"
        )
    if len(hits) > 1:
        raise RouterError(
            f"router at {host} matches several drivers "
            f"({', '.join(c.model for c, _ in hits)}); pass --model"
        )
    return hits[0]


# Register built-in drivers. Add new device modules to this list.
from . import dlink_dwr500v  # noqa: E402,F401
from . import mercusys_mb118  # noqa: E402,F401

__all__ = [
    "Message", "Router", "RouterError",
    "register", "get_driver", "available_models", "driver_table", "detect",
]
