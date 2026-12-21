"""Driver for the D-Link DWR-500V (Vodafone AU carrier build).

Web API, reverse-engineered from the device's /js/ajax_calls.js and
/js/network.js:

  1. GET /adminLogin?loginparam={"username":..,"password":..}
     -> JSONP-wrapped XML with <loginKey> (= md5(username+password)) and <token>.
  2. Later requests send the token as a cookie: "token=<token>".
  3. GET /jsonp_smsInbox?pageIndex=N -> JSONP-wrapped JSON page of messages
     with fields phoneNumber, smsContent, message_id, smsDate (Unix epoch),
     class_id.

Stdlib only.
"""

import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from . import register
from .base import Message, Router, RouterError

CALLBACK = "cb"


@register
class DWR500V(Router):
    model = "dlink-dwr500v"
    description = "D-Link DWR-500V (Vodafone AU)"
    default_username = "admin"

    @classmethod
    def identify(cls, homepage):
        # The login page's title is the model, e.g. <title>DWR-500V</title>
        m = re.search(r"<title>\s*([^<]+?)\s*</title>", homepage, re.I)
        if m and m.group(1) == "DWR-500V":
            return m.group(1)
        return None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.base = f"http://{self.host}"
        self.token = None

    # --- transport ----------------------------------------------------------

    def _get(self, path, params=None):
        params = dict(params or {})
        params["callback"] = CALLBACK
        params["_"] = str(int(time.time() * 1000))  # cache-buster, like jQuery
        url = f"{self.base}/{path}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
        if self.token:
            req.add_header("Cookie", f"token={self.token}")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise RouterError(f"{path}: 401 Unauthorized (not logged in / token expired)")
            raise RouterError(f"{path}: HTTP {e.code}") from e
        except urllib.error.URLError as e:
            raise RouterError(f"cannot reach router at {self.base}: {e.reason}") from e
        return self._unwrap_jsonp(body)

    @staticmethod
    def _unwrap_jsonp(body):
        m = re.match(r"^\s*" + re.escape(CALLBACK) + r"\((.*)\)\s*;?\s*$", body, re.S)
        return m.group(1) if m else body

    # --- Router interface ---------------------------------------------------

    def login(self):
        # Must be compact JSON: the firmware's parser rejects "key": "value"
        # (with spaces) and returns an empty loginKey.
        payload = json.dumps({"username": self.username, "password": self.password},
                             separators=(",", ":"))
        raw = self._get("adminLogin", {"loginparam": payload})
        # Response is a JSON string literal containing XML.
        try:
            xml = json.loads(raw)
        except ValueError:
            xml = raw
        key = re.search(r"<loginKey>([^<]*)</loginKey>", xml, re.I)
        token = re.search(r"<token>([^<]*)</token>", xml, re.I)
        expected = hashlib.md5((self.username + self.password).encode()).hexdigest()
        if not key or key.group(1).lower() != expected:
            raise RouterError("login failed: wrong username or password")
        if not token or not token.group(1):
            raise RouterError("login failed: no token in response")
        self.token = token.group(1)

    def _inbox_page(self, page=1):
        raw = self._get("jsonp_smsInbox", {"pageIndex": page})
        try:
            return json.loads(raw)
        except ValueError as e:
            raise RouterError(f"unexpected inbox response: {raw[:200]!r}") from e

    def _fetch_inbox(self):
        first = self._inbox_page(1)
        rows = list(first.get("data") or [])
        total_pages = int(first.get("totalPage") or 1)
        for page in range(2, total_pages + 1):
            rows.extend(self._inbox_page(page).get("data") or [])
        return [self._normalize(r) for r in rows]

    @staticmethod
    def _normalize(row):
        return Message(
            message_id=row.get("message_id"),
            sender=row.get("phoneNumber", ""),
            content=row.get("smsContent", ""),
            timestamp=Message.from_epoch(row.get("smsDate")),
            raw=row,
        )
