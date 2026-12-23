"""Quick actions sent through Chatwoot: what whatsapp.py and chatwoot.py ask of its API."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_tmp = tempfile.mkdtemp()
os.environ.setdefault("DATA_DIR", _tmp)
os.environ.setdefault("ENV_FILE", str(Path(_tmp) / ".env"))

import pgtest  # noqa: E402,F401  (before call_analyzer: the test database)
from call_analyzer import chatwoot, whatsapp  # noqa: E402

PRICES = {"name": "price_list", "language": "fr", "status": "APPROVED", "category": "MARKETING", "components": [
    {"type": "HEADER", "format": "DOCUMENT"}, {"type": "BODY", "text": "Bonjour {{1}}, de la part de {{2}}"},
    {"type": "BUTTONS", "buttons": [{"type": "QUICK_REPLY", "text": "Stop"},
                                    {"type": "URL", "text": "Voir", "url": "https://x.tn/{{1}}"}]}]}
HELLO = {"name": "hello", "language": "fr", "status": "approved", "category": "UTILITY",
         "components": [{"type": "BODY", "text": "Bonjour {{1}}"}]}
PENDING = {**HELLO, "name": "pending", "status": "PENDING"}


class FakeChatwoot:
    """Account 1 of a Chatwoot with the WhatsApp inbox 7 and a website inbox 8."""

    def __init__(self, version="4.9.1"):
        self.version = version
        self.contacts: list[dict] = []
        self.conversations: list[dict] = []
        self.inboxes = [{"id": 7, "name": "WA", "phone_number": "+21670000000", "channel_type": "Channel::Whatsapp",
                         "message_templates": [PRICES, HELLO, PENDING]},
                        {"id": 8, "name": "Site", "channel_type": "Channel::WebWidget"}]
        self.result = {"status": "sent", "source_id": "wamid.1"}
        self.posted: list[tuple[str, dict]] = []
        self.status = None  # answer everything with this status
        self.taken = None  # a contact another agent creates just before us

    def get(self, url, **kwargs):
        assert url == "https://chat.test/api"
        return self._answer(200, {"version": self.version})

    @staticmethod
    def _answer(status, body):
        res = mock.Mock(ok=status < 400, status_code=status)
        res.json.return_value = body
        return res

    def request(self, method, url, *, headers, allow_redirects, timeout, params=None, json=None):
        assert headers == {"api_access_token": "tok"} and allow_redirects is False
        path = url.removeprefix("https://chat.test/api/v1/accounts/1/")
        if self.status:
            return self._answer(self.status, {"error": "Invalid Access Token"})
        if method == "POST":
            self.posted.append((path, json))
        return self._answer(*self._route(method, path, params or {}, json))

    def _route(self, method, path, params, body):
        if (method, path) == ("GET", "inboxes"):
            return 200, {"payload": self.inboxes}
        if method == "GET" and path.startswith("inboxes/"):
            found = [i for i in self.inboxes if path == f"inboxes/{i['id']}"]
            return (200, found[0]) if found else (404, {"error": "Resource could not be found"})
        if path.endswith("/sync_templates"):
            return 401, {"error": "You are not authorized to do this action"}
        if path == "contacts/search":
            return 200, {"payload": [c for c in self.contacts if params["q"] in c["phone_number"]]}
        if (method, path) == ("POST", "contacts"):
            if self.taken:
                self.contacts.append(self.taken)
                return 422, {"message": "Phone number has already been taken"}
            self.contacts.append({"id": 50, **body})
            return 200, {"payload": {"contact": self.contacts[-1]}}
        if path.startswith("contacts/") and path.endswith("/conversations"):
            return 200, {"payload": self.conversations}
        if (method, path) == ("POST", "conversations"):
            return 200, {"id": 90}
        if method == "POST" and path.endswith("/messages"):
            return 200, {"id": 1234, "status": "sent"}
        if method == "GET" and path.endswith("/messages"):
            assert params == {"after": 1233}
            return 200, {"payload": [{"id": 1234, **self.result}]}
        raise AssertionError((method, path))


class ChatwootTest(unittest.TestCase):
    def setUp(self):
        whatsapp._templates_cache = None
        chatwoot._only_inbox.clear()
        chatwoot._versions.clear()
        self.env = {"WHATSAPP_SEND_VIA": "chatwoot", "CHATWOOT_BASE_URL": "https://chat.test/app/accounts/1/dashboard",
                    "CHATWOOT_API_TOKEN": "tok", "CHATWOOT_ACCOUNT_ID": "1"}
        self.server = FakeChatwoot()
        for target, name, value in [
            (whatsapp, "_setting", lambda key, default="": self.env.get(key, default)),
            (chatwoot, "live", lambda key, default="": self.env.get(key, default)),
            (chatwoot.requests, "request", lambda *a, **kw: self.server.request(*a, **kw)),
            (chatwoot.requests, "get", lambda *a, **kw: self.server.get(*a, **kw)),
            (chatwoot.time, "sleep", lambda s: None),
        ]:
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def send(self, name="hello", values=None, **kwargs):
        return whatsapp.send_template("22 333 444", whatsapp.find_template(name, "fr"), values or {"body.1": "Ali"},
                                      contact_name="Ali Ben", **kwargs)

    def message(self):
        return next(body for path, body in self.server.posted if path.endswith("/messages"))

    def test_only_approved_templates(self):
        self.assertEqual([t["name"] for t in whatsapp.templates()], ["hello", "price_list"])

    def test_new_contact_and_conversation(self):
        self.assertEqual(self.send(), "wamid.1")
        self.assertEqual(self.server.posted, [
            ("contacts", {"name": "Ali Ben", "phone_number": "+21622333444"}),
            ("conversations", {"inbox_id": 7, "contact_id": 50}),
            ("conversations/90/messages", {
                "content": "Bonjour Ali", "message_type": "outgoing", "private": False,
                "template_params": {"name": "hello", "category": "UTILITY", "language": "fr",
                                    "processed_params": {"body": {"1": "Ali"}}}})])

    def test_continues_the_open_conversation_of_that_inbox(self):
        self.server.contacts = [{"id": 5, "phone_number": "+21622333444"}]
        self.server.conversations = [{"id": 30, "inbox_id": 8, "status": "open"},
                                     {"id": 20, "inbox_id": 7, "status": "resolved"},
                                     {"id": 12, "inbox_id": 7, "status": "pending"}]
        self.send()
        self.assertEqual([path for path, _ in self.server.posted], ["conversations/12/messages"])

    def test_contact_created_meanwhile(self):
        self.server.taken = {"id": 6, "phone_number": "+21622333444"}
        self.send()
        self.assertIn(("conversations", {"inbox_id": 7, "contact_id": 6}), self.server.posted)

    def test_file_and_button(self):
        self.send("price_list", {"body.1": "Ali", "body.2": "l'équipe", "button.1.1": "prix"},
                  header_link="https://x.tn/p.pdf", header_filename="Prix.pdf")
        self.assertEqual(self.message()["template_params"]["processed_params"], {
            "body": {"1": "Ali", "2": "l’équipe"},
            "header": {"media_url": "https://x.tn/p.pdf", "media_type": "document", "media_name": "Prix.pdf"},
            "buttons": [{"type": "quick_reply"}, {"type": "url", "parameter": "prix"}]})

    def test_old_chatwoot_only_fills_the_body(self):
        self.server.version = "4.4.0"
        self.send()
        self.assertEqual(self.message()["template_params"]["processed_params"], {"1": "Ali"})
        self.server.posted.clear()
        with self.assertRaisesRegex(whatsapp.WhatsAppError, "Chatwoot 4.5"):
            self.send("price_list", {"body.1": "a", "body.2": "b", "button.1.1": "c"}, header_link="https://x.tn/p")
        self.assertEqual(self.server.posted, [])

    def test_whatsapp_refusing_the_message_is_an_error(self):
        self.server.result = {"status": "failed", "content_attributes": {"external_error": "131026: undeliverable"}}
        with self.assertRaisesRegex(whatsapp.WhatsAppError, "131026"):
            self.send()

    def test_still_in_chatwoots_queue_counts_as_sent(self):
        self.server.result = {"status": "sent", "source_id": None}
        with mock.patch.object(chatwoot, "RESULT_WAIT_SECONDS", 0.05):
            self.assertEqual(self.send(), "chatwoot:1234")

    def test_several_inboxes_need_a_choice(self):
        self.server.inboxes.append({**self.server.inboxes[0], "id": 9})
        with self.assertRaisesRegex(whatsapp.WhatsAppError, "several WhatsApp inboxes"):
            whatsapp.templates()
        self.env["CHATWOOT_INBOX_ID"] = "9"
        self.assertEqual(whatsapp.check(), {"via": "chatwoot", "name": "WA", "number": "+21670000000", "templates": 2})
        self.env["CHATWOOT_INBOX_ID"] = "8"
        with self.assertRaisesRegex(whatsapp.WhatsAppError, "isn't a WhatsApp inbox"):
            whatsapp.check()

    def test_bad_token_and_redirect_are_explained(self):
        self.server.status = 401
        with self.assertRaisesRegex(whatsapp.WhatsAppError, "CHATWOOT_API_TOKEN"):
            whatsapp.check()
        self.server.status = 301
        with self.assertRaisesRegex(whatsapp.WhatsAppError, "redirects"):
            whatsapp.check()

    def test_configured_follows_the_chosen_way(self):
        self.assertTrue(whatsapp.is_configured())
        self.env["WHATSAPP_SEND_VIA"] = ""
        self.assertEqual(whatsapp.via(), "whatsapp")
        self.assertFalse(whatsapp.is_configured())

    def test_switching_drops_the_other_ways_templates(self):
        whatsapp.templates()
        self.env["WHATSAPP_SEND_VIA"] = "whatsapp"
        with mock.patch.object(whatsapp, "_cloud_templates", return_value=[]):
            self.assertEqual(whatsapp.templates(), [])


if __name__ == "__main__":
    unittest.main()
