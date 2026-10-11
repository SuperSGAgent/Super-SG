"""Deterministic, listing-scoped contact extraction; never log contact values."""

import re
from urllib.parse import parse_qs, unquote, urlparse

from api.acquisition.domain import ContactData

PHONE = re.compile(r"(?<!\w)(?:\+?65[\s-]?)?[689]\d{3}[\s-]?\d{4}(?!\d)")
CONTACT_URL = re.compile(
    r"(?:https?://)?(?:wa\.me/|api\.whatsapp\.com/send\?)[^\s<>]+", re.IGNORECASE
)
WECHAT = re.compile(
    r"(?:微信(?:号)?|wechat|weixin)\s*[:：=]?\s*([a-zA-Z][\w-]{3,31})", re.IGNORECASE
)


def _number(value: str) -> str | None:
    value = unquote(value).strip()
    if not re.fullmatch(r"\+?[\d\s()-]{8,24}", value):
        return None
    digits = re.sub(r"\D", "", value)
    if not 8 <= len(digits) <= 15:
        return None
    return ("+" if len(digits) > 8 else "") + digits


def extract_contacts(
    elements: list[tuple[dict[str, str], str]], *, has_details_card: bool
) -> ContactData:
    values: dict[str, str] = {}
    for attrs, text in elements:
        ancestors = set(attrs.get("_ancestor_classes", "").split())
        if has_details_card and "node-details-card" not in ancestors:
            continue
        if ancestors & {
            "node-card",
            "node-list",
            "recommendations",
            "comments",
            "footer",
        }:
            continue
        markers = set(attrs.get("class", "").lower().split()) | {
            attrs.get("data-field", "").lower(),
            attrs.get("data-contact-method", "").lower(),
        }
        href = urlparse(attrs.get("href", ""))
        if href.scheme == "tel":
            phone = _number(href.path.split(";", 1)[0])
            if phone:
                values.setdefault("phone", phone)
        if href.scheme == "https" and not href.username and not href.password:
            raw = None
            if href.hostname == "wa.me":
                raw = href.path.strip("/")
            elif href.hostname == "api.whatsapp.com" and href.path == "/send":
                raw = (parse_qs(href.query).get("phone") or [""])[0]
            whatsapp = _number(raw) if raw else None
            if whatsapp:
                values.setdefault("whatsapp", whatsapp)
        if markers & {"wechat", "node-list-contact--wechat", "contact-wechat"}:
            wechat = attrs.get("data-clipboard-text", "").strip() or text.strip()
            if re.fullmatch(r"[a-zA-Z0-9][\w-]{3,31}", wechat):
                values.setdefault("wechat", wechat)
        if markers & {"contact-phone", "phone", "mobile"} and _number(text):
            values.setdefault("phone", text.strip())
        if markers & {"contact-name", "agent-name", "landlord-name"} and text.strip():
            values.setdefault("name", text.strip()[:120])
    return ContactData(**values)


def redact_contacts(value: str | None, contact: ContactData) -> str | None:
    """Clean public/model-bound text before deriving facts and evidence."""
    if value is None:
        return None
    result = CONTACT_URL.sub("[contact removed]", value)
    result = PHONE.sub("[contact removed]", result)
    result = WECHAT.sub("[contact removed]", result)
    for private in contact.model_dump().values():
        if private:
            result = re.sub(
                re.escape(private), "[contact removed]", result, flags=re.IGNORECASE
            )
    return result
