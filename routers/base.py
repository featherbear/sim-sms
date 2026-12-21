"""Shared interface for SMS-capable routers.

Every router driver subclasses `Router` and returns a normalized list of
`Message` objects from `inbox()`, so the CLI and any other caller never has to
know the quirks of a particular device's web API.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


class RouterError(Exception):
    """Any router-level failure: unreachable, bad login, unexpected response."""


@dataclass
class Message:
    """One SMS, normalized across router models.

    `timestamp` is always timezone-aware UTC (or None if the device gives no
    date). `raw` keeps the provider-specific original fields so nothing is lost.
    """
    message_id: Any
    sender: str
    content: str
    timestamp: Optional[datetime] = None
    raw: dict = field(default_factory=dict)

    @staticmethod
    def from_epoch(epoch) -> Optional[datetime]:
        """Build a UTC datetime from a Unix timestamp (string or int)."""
        try:
            return datetime.fromtimestamp(int(epoch), tz=timezone.utc)
        except (ValueError, TypeError, OSError):
            return None

    def to_dict(self, include_raw: bool = False) -> dict:
        d = {
            "message_id": self.message_id,
            "sender": self.sender,
            "content": self.content,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }
        if include_raw:
            d["raw"] = self.raw
        return d


_EPOCH = datetime.min.replace(tzinfo=timezone.utc)


def _newest_first_key(m: Message):
    # Sorted with reverse=True: timestamped messages first (newest at the top),
    # then by numeric/string message_id as a tie-breaker.
    try:
        mid = (int(m.message_id), "")
    except (TypeError, ValueError):
        mid = (-1, str(m.message_id))
    return (m.timestamp is not None, m.timestamp or _EPOCH, mid)


class Router(ABC):
    """Abstract base every device driver implements.

    Subclasses set `model` (its registry key) and implement `login()` and
    `_fetch_inbox()`; `inbox()` then returns messages newest first. `send()`
    and `delete()` are optional and raise NotImplementedError unless a driver
    overrides them.
    """

    #: unique key used to select this driver on the CLI (e.g. "dlink-dwr500v")
    model: str = "generic"
    #: human-readable name shown in --list-models
    description: str = ""
    #: default admin username for this device
    default_username: str = "admin"

    def __init__(self, host: str, username: Optional[str] = None,
                 password: str = "", timeout: int = 10):
        if not host:
            raise RouterError("host is required")
        self.host = host
        self.username = username or self.default_username
        self.password = password
        self.timeout = timeout

    # --- detection ----------------------------------------------------------

    @classmethod
    def identify(cls, homepage: str) -> Optional[str]:
        """Return the device's reported model name if `homepage` (the HTML of
        GET / , fetched without logging in) is this driver's device, else None.

        Must not need a login, so detection never costs a failed attempt.
        Drivers that can't be detected keep this default.
        """
        return None

    # --- required operations ------------------------------------------------

    @abstractmethod
    def login(self) -> None:
        """Authenticate and establish a session. Raise RouterError on failure."""

    @abstractmethod
    def _fetch_inbox(self) -> list[Message]:
        """Return all inbox messages as `Message` objects, in any order.

        Drivers implement this; callers use `inbox()`, which sorts the result.
        """

    def inbox(self) -> list[Message]:
        """All inbox messages, newest first, the same for every driver.

        Sorted by timestamp, then message_id to break ties. Messages with no
        timestamp go last.
        """
        return sorted(self._fetch_inbox(), key=_newest_first_key, reverse=True)

    # --- optional operations ------------------------------------------------

    def send(self, number: str, text: str) -> None:
        raise NotImplementedError(f"{self.model}: sending SMS is not implemented")

    def delete(self, message_id) -> None:
        raise NotImplementedError(f"{self.model}: deleting SMS is not implemented")

    def close(self) -> None:
        """Release any session resources. Override if needed."""

    # --- convenience --------------------------------------------------------

    def __enter__(self):
        self.login()
        return self

    def __exit__(self, *exc):
        self.close()
        return False
