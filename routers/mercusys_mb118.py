"""Driver for the MERCUSYS MB118 (a.k.a. TP-Link TL-MR100 Outdoor).

Uses TP-Link's "GDPR" web protocol, reverse-engineered from the device's
index page, /js/tpEncrypt.js, /js/encrypt.js and /main/lteSmsInbox.htm:

  * Every request needs a `Referer: http://<host>/` header (else 403).
  * POST /cgi/getParm -> RSA public key (nn, ee) and a sequence number (seq).
  * The client picks a random 16-digit AES-128-CBC key and IV.
  * Login: POST /cgi/login?data=<AES("admin\\n<password>")>&sign=<RSA(...)>
      sign = RSA("key=<k>&iv=<iv>&h=<md5(user+pw)>&s=<seq+len(data)>")
    RSA is textbook (no padding): UTF-8 bytes, zero-padded on the right to
    64-byte blocks, each block encrypted and hex-encoded.
    Success returns "$.ret=0;" and sets a JSESSIONID cookie.
  * GET / then contains `var token="..."`; send it as a `TokenID` header.
  * Data requests: POST /cgi_gdpr, body
      "sign=<RSA('h=<hash>&s=<seq+len(data)>')>\\r\\ndata=<AES(payload)>\\r\\n"
    and the response body is AES-encrypted with the same key.
  * Payload: "<act types joined by &>\\r\\n" then, per action,
      "[<OID>#<stack>#<pstack>]<n>,<attr count>\\r\\n<attrs, one per line>\\r\\n"
  * SMS inbox: SET LTE_SMS_RECVMSGBOX PageNumber=0 (as the web UI does), then per page
      SET LTE_SMS_RECVMSGBOX PageNumber=<p> + GL LTE_SMS_RECVMSGENTRY
    (8 messages per page). Listing does not mark messages as read.
  * receivedTime is router-local ("YYYY-MM-DD HH:MM:SS"); the UTC offset
    comes from TIME.currentLocalTime.

The router allows a single admin session, so `close()` logs out.

Needs the `cryptography` package for AES (imported lazily so the other
drivers keep working without it).
"""

import base64
import hashlib
import http.cookiejar
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from . import register
from .base import Message, Router, RouterError

# Action codes used by TP-Link's $.act()
ACT_GET, ACT_SET, ACT_GL = 1, 2, 5
DEFAULT_STACK = "0,0,0,0,0,0"
PAGE_SIZE = 8
MAX_PAGES = 100  # safety cap on paging (800 messages)


def _crypto():
    try:
        from cryptography.hazmat.primitives import padding
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError as e:
        raise RouterError(
            "mercusys-mb118 needs the 'cryptography' package: run `pdm install` "
            "(or pip install cryptography)"
        ) from e
    return padding, Cipher, algorithms, modes


@register
class MercusysMB118(Router):
    model = "mercusys-mb118"
    description = "MERCUSYS MB118 / TP-Link TL-MR100 Outdoor"
    default_username = "admin"

    #: exact model names (from the login page's `var modelName`) this driver
    #: is verified against. Add others only after testing them.
    SUPPORTED_MODELS = {"MB118-4G"}

    @classmethod
    def identify(cls, homepage):
        # The login page embeds e.g.: var modelName="MB118-4G";
        m = re.search(r'var\s+modelName\s*=\s*"([^"]+)"', homepage)
        if m and m.group(1) in cls.SUPPORTED_MODELS:
            return m.group(1)
        return None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.base = f"http://{self.host}"
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self._token = None
        self._logged_in = False

    # --- transport ----------------------------------------------------------

    def _http(self, path, data=None, headers=None, method="POST"):
        hdrs = {"Referer": self.base + "/"}
        if self._token:
            hdrs["TokenID"] = self._token
        hdrs.update(headers or {})
        req = urllib.request.Request(self.base + path, data=data, headers=hdrs, method=method)
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            raise RouterError(f"{path}: HTTP {e.code}") from e
        except urllib.error.URLError as e:
            raise RouterError(f"cannot reach router at {self.base}: {e.reason}") from e

    # --- crypto -------------------------------------------------------------

    def _rsa(self, text):
        n, e = int(self._nn, 16), int(self._ee, 16)
        block = (n.bit_length() + 7) // 8
        raw = text.encode("utf-8")
        out = []
        for i in range(0, len(raw), block):
            m = int.from_bytes(raw[i:i + block].ljust(block, b"\0"), "big")
            out.append(format(pow(m, e, n), "x").zfill(block * 2))
        return "".join(out)

    def _aes_encrypt(self, text):
        padding, Cipher, algorithms, modes = _crypto()
        padder = padding.PKCS7(128).padder()
        data = padder.update(text.encode("utf-8")) + padder.finalize()
        enc = Cipher(algorithms.AES(self._key), modes.CBC(self._iv)).encryptor()
        return base64.b64encode(enc.update(data) + enc.finalize()).decode()

    def _aes_decrypt(self, b64):
        padding, Cipher, algorithms, modes = _crypto()
        dec = Cipher(algorithms.AES(self._key), modes.CBC(self._iv)).decryptor()
        raw = dec.update(base64.b64decode(b64)) + dec.finalize()
        unpadder = padding.PKCS7(128).unpadder()
        return (unpadder.update(raw) + unpadder.finalize()).decode("utf-8", errors="replace")

    # --- Router interface ---------------------------------------------------

    def login(self):
        _crypto()  # fail early with a clear message if the dependency is missing
        parm = self._http("/cgi/getParm")
        try:
            self._ee = re.search(r'ee="([0-9a-fA-F]+)"', parm).group(1)
            self._nn = re.search(r'nn="([0-9a-fA-F]+)"', parm).group(1)
            self._seq = int(re.search(r'seq="(\d+)"', parm).group(1))
        except AttributeError:
            raise RouterError(f"unexpected /cgi/getParm response: {parm[:200]!r}")

        digits = "0123456789"
        self._key = "".join(secrets.choice(digits) for _ in range(16)).encode()
        self._iv = "".join(secrets.choice(digits) for _ in range(16)).encode()
        self._hash = hashlib.md5((self.username + self.password).encode()).hexdigest()

        data = self._aes_encrypt(f"{self.username}\n{self.password}")
        sign = self._rsa(f"key={self._key.decode()}&iv={self._iv.decode()}"
                         f"&h={self._hash}&s={self._seq + len(data)}")
        resp = self._http(f"/cgi/login?data={urllib.parse.quote(data, safe='')}"
                          f"&sign={sign}&Action=1&LoginStatus=0")
        if "$.ret=0" not in resp:
            tries = re.search(r"currAuthTimes=(\d+)", resp)
            locked = re.search(r"isLocked=1", resp)
            msg = "login failed: wrong username or password"
            if tries:
                msg += f" (failed attempts so far: {tries.group(1)})"
            if locked:
                msg = "login failed: account is temporarily locked after too many attempts"
            raise RouterError(msg)
        self._logged_in = True

        index = self._http("/", method="GET")
        tok = re.search(r'var token="([^"]*)"', index)
        if not tok:
            raise RouterError("login succeeded but no session token was found")
        self._token = tok.group(1)

    def close(self):
        if self._logged_in:
            try:
                self._http("/cgi/logout")
            except RouterError:
                pass
            self._logged_in = False
            self._token = None

    def _fetch_inbox(self):
        # Mirror the web UI, which sets PageNumber=0 before anything else. The
        # box's totalNumber can read 0 until a page has been selected (seen
        # after the router restarted), so it isn't trusted for paging either:
        # read pages until one comes back empty or short.
        self._act([(ACT_SET, "LTE_SMS_RECVMSGBOX", ["PageNumber=0"])])
        messages, seen = [], set()
        for page in range(1, MAX_PAGES + 1):
            sections = self._act([
                (ACT_SET, "LTE_SMS_RECVMSGBOX", [f"PageNumber={page}"]),
                (ACT_GL, "LTE_SMS_RECVMSGENTRY",
                 ["index", "from", "content", "receivedTime", "unread"]),
            ])
            entries = [s for s in sections if "index" in s]
            new = [s for s in entries if s["index"] not in seen]
            if not new:  # past the end (empty), or the router repeated a page
                break
            seen.update(s["index"] for s in new)
            messages.extend(new)
            if len(entries) < PAGE_SIZE:
                break
        offset = self._router_utc_offset()
        return [self._normalize(row, offset) for row in messages]

    # --- helpers ------------------------------------------------------------

    def _act(self, actions):
        """Run one encrypted /cgi_gdpr request.

        `actions` is a list of (act_type, oid, attrs). Returns a list of dicts,
        one per returned object, each with a `__stack` key.
        """
        if not self._token:
            raise RouterError("not logged in")
        types = "&".join(str(a[0]) for a in actions)
        body = "".join(
            f"[{oid}#{DEFAULT_STACK}#{DEFAULT_STACK}]{i},{len(attrs)}\r\n"
            + "".join(f"{a}\r\n" for a in attrs)
            for i, (_, oid, attrs) in enumerate(actions)
        )
        data = self._aes_encrypt(f"{types}\r\n{body}")
        sign = self._rsa(f"h={self._hash}&s={self._seq + len(data)}")
        raw = self._http("/cgi_gdpr", data=f"sign={sign}\r\ndata={data}\r\n".encode(),
                         headers={"Content-Type": "text/plain"})
        try:
            text = self._aes_decrypt(raw.strip())
        except Exception as e:
            raise RouterError(f"could not decrypt router response "
                              f"(session expired?): {raw[:120]!r}") from e
        return self._parse(text)

    @staticmethod
    def _parse(text):
        sections, current = [], None
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            m = re.match(r"^\[(error)\](\d+)$", line)
            if m:
                if m.group(2) != "0":
                    raise RouterError(f"router returned error code {m.group(2)}")
                continue
            m = re.match(r"^\[([\d,]+)\]\d+$", line)
            if m:
                current = {"__stack": m.group(1)}
                sections.append(current)
            elif current is not None and "=" in line:
                k, v = line.split("=", 1)
                current[k] = v
        return sections

    def _router_utc_offset(self):
        """UTC offset of the router's clock, from TIME.currentLocalTime."""
        try:
            info = self._act([(ACT_GET, "TIME", ["currentLocalTime"])])[0]
            return datetime.fromisoformat(info["currentLocalTime"]).utcoffset()
        except (RouterError, KeyError, ValueError, IndexError):
            return None

    @staticmethod
    def _normalize(row, offset):
        ts = None
        try:
            local = datetime.strptime(row.get("receivedTime", ""), "%Y-%m-%d %H:%M:%S")
            tz = timezone(offset) if offset is not None else timezone.utc
            ts = local.replace(tzinfo=tz).astimezone(timezone.utc)
        except ValueError:
            pass
        return Message(
            message_id=int(row["index"]) if row.get("index", "").isdigit() else row.get("index"),
            sender=row.get("from", ""),
            content=row.get("content", ""),
            timestamp=ts,
            raw=row,
        )
