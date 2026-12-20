"""Driver for the MERCUSYS MB118 (a.k.a. TP-Link TL-MR100 Outdoor).

STATUS: stub. Registered so you can select it from the CLI, but the methods
raise NotImplementedError until the protocol is filled in against a real unit.

Why it's not done yet: this family does NOT share the D-Link API. Mercusys is
TP-Link's budget brand and these LTE routers use TP-Link's web stack, which is
very different from the DWR-500V's JSONP endpoints:

  * Auth is token/stok based, not a cookie. Depending on firmware revision:
      - Older (MR6400 v1-3 style): form POST to `/cgi?2` with a hashed
        password and a session token echoed back in a `JSESSIONID` cookie.
      - Newer (GDPR firmware): POST to `/cgi_gdpr` with an RSA-encrypted key
        exchange, then AES-encrypted request bodies signed with a sequence
        number. A `stok=<id>` goes in the URL path after login.
  * SMS is read by "loading" modules rather than a single inbox URL, e.g.
      act=load on `LTE_SMS_RECVMSGBOX`   -> number of messages / box state
      act=load on `LTE_SMS_RECVMSGENTRY` -> one page of message entries
    Fields are typically: `index`, `from`, `content`, `receivedTime`,
    `unread`. `receivedTime` is usually a formatted local string, not epoch.

To implement:
  1. Capture a real login + inbox exchange from the MB118 web UI
     (browser dev tools -> Network tab) to confirm which firmware variant it
     is and the exact field names.
  2. Implement `login()` to establish the session (store cookie/stok).
  3. Implement `inbox()` to page through entries and map each one to a
     `Message` via `_normalize()`. Parse `receivedTime` into UTC; use
     `Message.from_epoch()` only if it turns out to be a Unix timestamp,
     otherwise parse the string with `datetime.strptime(...)` and attach the
     right tzinfo.

Everything below is scaffolding; the `raise NotImplementedError` calls are the
only behavior today.
"""

from . import register
from .base import Message, Router, RouterError  # noqa: F401  (Message used once wired up)


@register
class MercusysMB118(Router):
    model = "mercusys-mb118"
    description = "MERCUSYS MB118 / TP-Link TL-MR100 Outdoor (stub — not yet implemented)"
    default_username = "admin"

    def login(self):
        raise NotImplementedError(
            "mercusys-mb118: login not implemented yet. "
            "Capture the web UI's login request and fill in routers/mercusys_mb118.py."
        )

    def inbox(self):
        raise NotImplementedError(
            "mercusys-mb118: inbox not implemented yet. "
            "See the module docstring for the expected TP-Link SMS modules."
        )

    @staticmethod
    def _normalize(row):
        """Map one raw MB118 SMS entry to a normalized Message.

        Placeholder field names — adjust to the real response once captured.
        """
        return Message(
            message_id=row.get("index"),
            sender=row.get("from", ""),
            content=row.get("content", ""),
            timestamp=None,  # TODO: parse row["receivedTime"] into UTC
            raw=row,
        )
