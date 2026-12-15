"""Phone logins (Basic Auth) and signed menu links."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import logging
import time
import xml.etree.ElementTree as ET
from collections import OrderedDict
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from aiohttp import web
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    CONF_PASSWORD_HASH,
    CONF_PASSWORD_SALT,
    CONF_USERNAME,
)

_LOGGER = logging.getLogger(__name__)


# Signed menu links stay valid this long. Menus are re-signed on every
# response, so only a page left on screen for longer needs reopening.
SIGNED_LINK_LIFETIME = 24 * 60 * 60


# Remember recently verified phone credentials so each menu tap does not repeat
# the deliberately slow password hash. Keys are digests, never the password.
_VERIFIED_CREDENTIALS: OrderedDict[bytes, float] = OrderedDict()


_VERIFIED_CREDENTIAL_SECONDS = 10 * 60


_MAX_VERIFIED_CREDENTIALS = 32


def _basic_credentials(request: web.Request) -> tuple[str, str] | None:
    """Return the request's Basic Auth username and password, if well-formed."""
    authorization = request.headers.get("Authorization", "")
    scheme, separator, encoded = authorization.partition(" ")
    if not separator or scheme.lower() != "basic" or not encoded:
        return None
    try:
        decoded = base64.b64decode(encoded, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    username, separator, password = decoded.partition(":")
    if not separator:
        return None
    return username, password


def _password_matches(entry_data: dict[str, Any], password: str) -> bool:
    """Compare a password with the stored PBKDF2 hash. Slow by design."""
    try:
        salt = bytes.fromhex(str(entry_data[CONF_PASSWORD_SALT]))
    except (KeyError, ValueError):
        return False
    actual_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, 150_000
    ).hex()
    return hmac.compare_digest(actual_hash, str(entry_data.get(CONF_PASSWORD_HASH, "")))


def _credential_key(entry: ConfigEntry, username: str, password: str) -> bytes:
    """Bind a cache entry to these credentials and the entry's current hash."""
    return hashlib.sha256(
        b"\0".join((
            entry.entry_id.encode(),
            str(entry.data.get(CONF_PASSWORD_HASH, "")).encode(),
            username.encode("utf-8"),
            password.encode("utf-8"),
        ))
    ).digest()


async def _async_verify_basic_auth(
    hass: HomeAssistant, request: web.Request, entry: ConfigEntry
) -> bool:
    """Verify the phone's Basic Auth without blocking Home Assistant's event loop."""
    credentials = _basic_credentials(request)
    if credentials is None:
        return False
    username, password = credentials
    if not hmac.compare_digest(username, str(entry.data.get(CONF_USERNAME, ""))):
        return False
    key = _credential_key(entry, username, password)
    now = time.monotonic()
    verified_at = _VERIFIED_CREDENTIALS.get(key)
    if verified_at is not None and now - verified_at < _VERIFIED_CREDENTIAL_SECONDS:
        return True
    if not await hass.async_add_executor_job(_password_matches, dict(entry.data), password):
        return False
    _VERIFIED_CREDENTIALS[key] = now
    _VERIFIED_CREDENTIALS.move_to_end(key)
    while len(_VERIFIED_CREDENTIALS) > _MAX_VERIFIED_CREDENTIALS:
        _VERIFIED_CREDENTIALS.popitem(last=False)
    return True


def _link_signing_key(entry: ConfigEntry) -> bytes:
    """Derive a per-profile signing key without storing another plaintext secret.

    Yealink firmware can be inconsistent about re-sending XML Basic Auth for
    each menu-item URI. Signed, narrowly-scoped URLs allow navigation to work
    even when the phone omits Authorization on a follow-up GET.
    """
    data = entry.data
    salt = str(data.get(CONF_PASSWORD_SALT, "")).encode("utf-8")
    password_hash = str(data.get(CONF_PASSWORD_HASH, "")).encode("utf-8")
    return hashlib.sha256(b"yealink-xml-link-v1\0" + salt + b"\0" + password_hash).digest()


def _canonical_request(path: str, params: list[tuple[str, str]]) -> bytes:
    """Canonicalize a path and query parameters for a signed link."""
    filtered = [(key, value) for key, value in params if key != "sig"]
    filtered.sort()
    query = urlencode(filtered)
    return (path + ("?" + query if query else "")).encode("utf-8")


def _signature(entry: ConfigEntry, path: str, params: list[tuple[str, str]]) -> str:
    """Return an HMAC for this exact path and query, binding action parameters."""
    return hmac.new(_link_signing_key(entry), _canonical_request(path, params), hashlib.sha256).hexdigest()


def _signed_url(url: str, entry: ConfigEntry) -> str:
    """Append an HMAC signature to a same-server XML navigation URL."""
    parts = urlsplit(url)
    params = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key not in ("sig", "exp")
    ]
    params.append(("exp", str(int(time.time()) + SIGNED_LINK_LIFETIME)))
    params.append(("sig", _signature(entry, parts.path, params)))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(params), parts.fragment))


def _sign_xml_links(xml: str, entry: ConfigEntry) -> str:
    """Sign every navigation/action link in a rendered Yealink XML object."""
    try:
        root = ET.fromstring(xml)
        for attr in ("previous", "cancelAction", "url"):
            value = root.attrib.get(attr)
            if value and value.startswith(("http://", "https://")):
                root.attrib[attr] = _signed_url(value, entry)
        for element in root.iter():
            if element.tag.rsplit("}", 1)[-1] == "URI" and element.text:
                value = element.text.strip()
                if value.startswith(("http://", "https://")):
                    element.text = _signed_url(value, entry)
        return '<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(
            root, encoding="unicode", short_empty_elements=True
        )
    except (ET.ParseError, ValueError):
        _LOGGER.exception("Failed to sign XML navigation links")
        return xml


def _verify_signed_request(request: web.Request, entry: ConfigEntry) -> bool:
    """Verify an HMAC-authenticated link when the phone omits Basic Auth."""
    supplied = request.query.get("sig", "")
    if len(supplied) != 64:
        return False
    try:
        expires = int(request.query.get("exp", ""))
    except ValueError:
        # Links from older releases had no expiry; the phone reopens the menu
        # with Basic Auth, which issues fresh, expiring links.
        return False
    if expires < time.time():
        return False
    # Use the URL's decoded query parameters, canonicalized in the same way as
    # _signed_url. Duplicate parameters are included rather than silently lost.
    params = parse_qsl(request.rel_url.query_string, keep_blank_values=True)
    expected = _signature(entry, request.rel_url.path, params)
    return hmac.compare_digest(supplied, expected)
