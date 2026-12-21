"""Send WhatsApp templates through Chatwoot's API instead of Meta's, from the WhatsApp inbox Chatwoot already has.

The message is written in the contact's Chatwoot conversation (the contact and the conversation are created when they
don't exist yet), so the team sees it there together with the customer's answer. Chatwoot passes it on to WhatsApp a
moment later from its own queue: send_template() waits a few seconds for the result, so a message WhatsApp refuses is
reported to the agent instead of looking sent.

Used by whatsapp.py when WHATSAPP_SEND_VIA is chatwoot. Chatwoot keeps a copy of the account's templates, in the same
format as Meta's, on the inbox.
"""
import logging
import re
import time

import requests

from .config import live

TIMEOUT = 20
RESULT_WAIT_SECONDS = 8  # how long to wait for WhatsApp's answer; after that the message counts as sent
SYNC_WAIT_SECONDS = 3  # Chatwoot reloads an inbox's templates in the background
WHATSAPP_CHANNEL = "Channel::Whatsapp"
COMPONENTS_VERSION = (4, 5)  # first Chatwoot to fill headers and buttons; older ones only know the body's variables
MEDIA_NAME_VERSION = (4, 6)  # first Chatwoot to take the file's name

log = logging.getLogger(__name__)
_only_inbox: dict[tuple, int] = {}  # the account's single WhatsApp inbox, when CHATWOOT_INBOX_ID is empty
_versions: dict[str, tuple[int, int]] = {}


class ChatwootError(Exception):
    """Chatwoot refused or couldn't be reached; the message is meant to be shown to the user."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


# --- Settings ---------------------------------------------------------------------------------------

def _config() -> dict:
    # The address copied from the browser (https://chat.example.com/app/accounts/1/dashboard) works too.
    url = re.sub(r"/app(/.*)?$", "", live("CHATWOOT_BASE_URL")).rstrip("/")
    return {"url": url, "token": live("CHATWOOT_API_TOKEN"), "account": live("CHATWOOT_ACCOUNT_ID"),
            "inbox": live("CHATWOOT_INBOX_ID")}


def config_key() -> tuple:
    """Changes when the settings do, so what was loaded with the old ones isn't used anymore."""
    return tuple(_config().values())


def is_configured() -> bool:
    c = _config()
    return bool(c["url"] and c["token"] and c["account"])


# --- HTTP -------------------------------------------------------------------------------------------

def _request(method: str, path: str, **kwargs) -> dict:
    c = _config()
    if not c["url"].startswith(("https://", "http://")):
        raise ChatwootError("CHATWOOT_BASE_URL must start with https://")
    try:
        # No redirects: following one would turn a POST into a GET, and the message would look sent.
        res = requests.request(method, f"{c['url']}/api/v1/accounts/{c['account']}/{path}", timeout=TIMEOUT,
                               headers={"api_access_token": c["token"]}, allow_redirects=False, **kwargs)
    except requests.RequestException as exc:
        raise ChatwootError(f"Couldn't reach Chatwoot: {exc.__class__.__name__}") from exc
    if 300 <= res.status_code < 400:
        raise ChatwootError("CHATWOOT_BASE_URL redirects to another address: put the final one (https://…) in "
                            "Settings", res.status_code)
    try:
        body = res.json()
    except ValueError:
        body = None
    if not res.ok:
        detail = (body.get("error") or body.get("message")) if isinstance(body, dict) else None
        if res.status_code == 401:
            raise ChatwootError("Chatwoot refused the access: check CHATWOOT_API_TOKEN and CHATWOOT_ACCOUNT_ID in "
                                f"Settings{f' ({detail})' if detail else ''}", 401)
        raise ChatwootError(f"Chatwoot: {detail}" if detail else f"Chatwoot answered {res.status_code}",
                            res.status_code)
    if not isinstance(body, dict):
        raise ChatwootError("CHATWOOT_BASE_URL didn't answer like Chatwoot: check the address in Settings")
    return body


def _version() -> tuple[int, int] | None:
    """Chatwoot's version, e.g. (4, 9); None when it doesn't say (then it's taken as a recent one)."""
    url = _config()["url"]
    if url not in _versions:
        try:
            found = re.match(r"(\d+)\.(\d+)", str(requests.get(f"{url}/api", timeout=TIMEOUT).json()["version"]))
        except (requests.RequestException, ValueError, KeyError, TypeError):
            return None
        if not found:
            return None
        _versions[url] = (int(found[1]), int(found[2]))
    return _versions[url]


def _older_than(version: tuple[int, int]) -> bool:
    return (_version() or version) < version


# --- Inbox and templates ----------------------------------------------------------------------------

def inboxes() -> list[dict]:
    """The account's WhatsApp inboxes: [{"id", "name", "phone_number"}]."""
    return [{"id": i["id"], "name": i.get("name") or "", "phone_number": i.get("phone_number") or ""}
            for i in _request("GET", "inboxes").get("payload") or [] if i.get("channel_type") == WHATSAPP_CHANNEL]


def _inbox_id() -> int:
    """CHATWOOT_INBOX_ID, or the account's WhatsApp inbox when it has only one."""
    chosen = _config()["inbox"]
    if chosen:
        if not chosen.isdigit():
            raise ChatwootError("CHATWOOT_INBOX_ID must be the inbox's number")
        return int(chosen)
    key = config_key()
    if key not in _only_inbox:
        found = inboxes()
        if not found:
            raise ChatwootError("Chatwoot has no WhatsApp inbox this access token can see")
        if len(found) > 1:
            raise ChatwootError("Chatwoot has several WhatsApp inboxes: pick the one to send from in Settings > "
                                "WhatsApp")
        _only_inbox[key] = found[0]["id"]
    return _only_inbox[key]


def inbox() -> dict:
    """The inbox messages are sent from, with its "message_templates"."""
    inbox_id = _inbox_id()
    try:
        found = _request("GET", f"inboxes/{inbox_id}")
    except ChatwootError as exc:
        if exc.status == 404:
            raise ChatwootError(f"Chatwoot has no inbox {inbox_id} in this account (CHATWOOT_INBOX_ID)", 404) from exc
        raise
    if found.get("channel_type") != WHATSAPP_CHANNEL:
        raise ChatwootError(f"The Chatwoot inbox {found.get('name') or inbox_id} isn't a WhatsApp inbox")
    return found


def approved_templates(sync: bool = False) -> list[dict]:
    """The inbox's approved templates, as Meta gives them. `sync`: have Chatwoot reload them from Meta first."""
    if sync:
        try:
            _request("POST", f"inboxes/{_inbox_id()}/sync_templates")
            time.sleep(SYNC_WAIT_SECONDS)
        except ChatwootError as exc:
            # Needs an administrator's token and Chatwoot 4.9 or so; it also reloads them by itself regularly.
            log.info("Chatwoot didn't reload the templates: %s", exc)
    return [t for t in inbox().get("message_templates") or [] if str(t.get("status", "")).upper() == "APPROVED"]


# --- Sending ----------------------------------------------------------------------------------------

def _find_contact(phone: str) -> int | None:
    found = _request("GET", "contacts/search", params={"q": phone.lstrip("+")}).get("payload") or []
    return next((c["id"] for c in found if c.get("phone_number") == phone), None)


def _contact_id(phone: str, name: str) -> int:
    contact = _find_contact(phone)
    if contact:
        return contact
    try:
        body = _request("POST", "contacts", json={"name": name or phone, "phone_number": phone})
    except ChatwootError as exc:
        # Created meanwhile, e.g. by another agent or the customer writing to us.
        contact = _find_contact(phone) if exc.status == 422 else None
        if contact:
            return contact
        raise
    contact = ((body.get("payload") or {}).get("contact") or {}).get("id")
    if not contact:
        raise ChatwootError("Chatwoot didn't create the contact")
    return contact


def _conversation_id(contact: int, inbox_id: int) -> int:
    """The contact's latest conversation in the inbox that isn't resolved, or a new one."""
    found = [c["id"] for c in _request("GET", f"contacts/{contact}/conversations").get("payload") or []
             if c.get("inbox_id") == inbox_id and c.get("status") != "resolved"]
    if found:
        return max(found)
    return _request("POST", "conversations", json={"inbox_id": inbox_id, "contact_id": contact})["id"]


def _text(value: str) -> str:
    """Chatwoot deletes straight quotes from the variables ("l'offre" would arrive as "loffre"); curly ones pass."""
    return value.strip().replace("'", "’").replace('"', "”")


def _processed_params(template: dict, values: dict[str, str], header_link: str, header_filename: str) -> dict:
    """The template's variables the way Chatwoot wants them: {"body": {"1": "Ali"}, "header": {...}, "buttons": [...]}"""
    params: dict = {}
    for kind in ("header", "body"):
        keys = [v for v in template["variables"] if v.startswith(f"{kind}.")]
        if not template["named"]:
            keys.sort(key=lambda v: int(v.split(".", 1)[1]) if v.split(".", 1)[1].isdigit() else 0)
        if keys:
            params[kind] = {v.split(".", 1)[1]: _text(values[v]) for v in keys}
    if header_link:
        params["header"] = {"media_url": header_link, "media_type": template["header_format"].lower()}
        if header_filename and template["header_format"] == "DOCUMENT" and not _older_than(MEDIA_NAME_VERSION):
            params["header"]["media_name"] = header_filename
    links = {int(v.split(".")[1]): values[v].strip() for v in template["variables"] if v.startswith("button.")}
    if links:
        # A button's place in the list is its number, so those with nothing to fill need an entry too. Not null: Rails
        # drops nulls from lists.
        params["buttons"] = [{"type": "url", "parameter": links[i]} if i in links else {"type": "quick_reply"}
                             for i in range(max(links) + 1)]
    if _older_than(COMPONENTS_VERSION):
        if set(params) - {"body"}:
            raise ChatwootError("This template has a file, a title or a button to fill, which needs Chatwoot 4.5 or "
                                "newer: update Chatwoot, or pick a template with only text")
        return params.get("body") or {}
    return params


def _result(conversation: int, message: int) -> str | None:
    """WhatsApp's id for the message once Chatwoot has sent it, None if it's still in its queue. Raises ChatwootError
    when WhatsApp refused it."""
    deadline = time.monotonic() + RESULT_WAIT_SECONDS
    while time.monotonic() < deadline:
        time.sleep(1)
        try:
            found = _request("GET", f"conversations/{conversation}/messages", params={"after": message - 1})
        except ChatwootError as exc:  # it's already handed over: not knowing the result isn't a failure
            log.warning("Couldn't check the Chatwoot message %s: %s", message, exc)
            return None
        sent = next((m for m in found.get("payload") or [] if m.get("id") == message), {})
        if sent.get("status") == "failed":
            reason = (sent.get("content_attributes") or {}).get("external_error")
            raise ChatwootError(f"WhatsApp refused the message: {reason or 'no reason given'}")
        if sent.get("source_id"):
            return sent["source_id"]
    return None


def send_template(number: str, contact_name: str, template: dict, values: dict[str, str], header_link: str = "",
                  header_filename: str = "") -> str:
    """Send `template` (see whatsapp._template) to `number` (digits with the country code). Returns WhatsApp's message
    id, or "chatwoot:<id>" when Chatwoot hasn't passed the message on yet. Raises ChatwootError."""
    params = _processed_params(template, values, header_link, header_filename)
    content = re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: values.get(f"body.{m[1]}", m[0]).strip(), template["body"])
    inbox_id = _inbox_id()
    conversation = _conversation_id(_contact_id(f"+{number}", contact_name), inbox_id)
    message = _request("POST", f"conversations/{conversation}/messages", json={
        "content": content, "message_type": "outgoing", "private": False,
        "template_params": {"name": template["name"], "category": template["category"] or "UTILITY",
                            "language": template["language"], "processed_params": params}}).get("id")
    if not message:
        raise ChatwootError("Chatwoot didn't accept the message")
    return _result(conversation, message) or f"chatwoot:{message}"
