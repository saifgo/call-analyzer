"""The MCP server: its read-only tools over the calls, and signing AI apps in over HTTP (API tokens and OAuth).

    python -m unittest tests.test_mcp -v
"""
import asyncio
import base64
import dataclasses
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["DATA_DIR"] = str(Path(TMP.name) / "data")
os.environ["ENV_FILE"] = str(Path(TMP.name) / ".env")

import pgtest  # noqa: E402,F401  (before call_analyzer: the test database)
import psycopg  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

from call_analyzer import auth, db, mcp_auth, mcp_server  # noqa: E402
from call_analyzer.config import settings  # noqa: E402


def sales(score, outcome, **extra):
    return {"call_kind": "sales", "is_sales_conversation": True, "call_category": "prospecting",
            "summary": f"A {outcome} call", "outcome": outcome, "customer_interest": "medium",
            "overall_score": score,
            "scores": {k: score for k in mcp_server.SALES_SCORES},
            "strengths": [f"strength {score}"], "mistakes": [], "objections": [], "missed_opportunities": [],
            "top_coaching_tip": f"tip {score}", "follow_up_action": "call back", **extra}


CALLS = [
    ("1", "101", "2026-11-02 10:00:00", "agent: Salam\ncustomer: the price is too high for me", sales(8, "sale")),
    ("2", "101", "2026-11-10 10:00:00", "agent: Salam\ncustomer: not now, too expensive",
     sales(4, "not_interested", objections=[{"objection": "Too expensive", "how_handled": "dropped it",
                                            "better_answer": "Compare with the margin"}],
           mistakes=[{"quote": "ok bye", "problem": "gave up", "better_version": "Can I show you the margin?"}])),
    ("3", "102", "2026-11-10 11:00:00", "agent: Allo\ncustomer: my printer is broken",
     {"call_kind": "service", "issue_category": "hardware_printer_pda", "summary": "Printer fixed",
      "resolution_status": "resolved", "customer_sentiment": "satisfied", "overall_score": 9,
      "scores": {k: 9 for k in mcp_server.SERVICE_SCORES}, "strengths": [], "mistakes": [],
      "missed_opportunities": [], "top_coaching_tip": "keep it up", "follow_up_action": "none"}),
    ("4", "102", "2026-11-11 09:00:00", "voicemail", {"call_kind": "other", "is_sales_conversation": False,
                                                      "summary": "Voicemail"}),
]


def run(coro):
    return asyncio.run(coro)


class McpTestCase(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        for table in ("feedback", "users", "user_agents", "sessions", "calls", "mcp_tokens", "mcp_codes",
                      "mcp_auth_requests", "mcp_clients"):
            self.conn.execute(f"DELETE FROM {table}")
        for call_id, agent, date, transcript, analysis in CALLS:
            self.conn.execute(
                "INSERT INTO calls (id, type, agent, customer, date_call, duration, transcript, transcribed_at, "
                "analysis, analyzed_at) VALUES (?, 'OUT', ?, '21612345678', ?, 120, ?, ?, ?, ?)",
                (call_id, agent, date, transcript, date, json.dumps(analysis), date + "x"))
        self.conn.execute("INSERT INTO feedback (call_id, author, body, score, created_at, updated_at) "
                          "VALUES ('2', 'boss', 'Should have pushed back on price', 3, '2026-11-12', '2026-11-12')")
        self.conn.commit()
        auth.create_user("boss", "secret-password", role="admin", display_name="The Boss")
        auth.create_user("agent1", "secret-password", role="agent", agents=["101"])
        mcp_auth.set_enabled(True)


class ToolTests(McpTestCase):
    def test_stats_and_list_calls(self):
        stats = mcp_server.get_stats()
        self.assertEqual(stats["total"], 4)
        self.assertEqual(stats["first_call"], "2026-11-02 10:00:00")
        found = mcp_server.list_calls(kind="sales", limit=1)
        self.assertEqual(found["total"], 2)
        self.assertEqual(found["next_offset"], 1)
        self.assertEqual(found["calls"][0]["id"], "2")  # newest first
        self.assertEqual(found["calls"][0]["summary"], "A not_interested call")
        self.assertEqual(found["calls"][0]["human_score"], 3)
        self.assertEqual([c["id"] for c in mcp_server.list_calls(min_score=8)["calls"]], ["3", "1"])

    def test_get_call_has_analysis_and_feedback(self):
        call = mcp_server.get_call("2", include_transcript=True)
        self.assertEqual(call["analysis"]["objections"][0]["objection"], "Too expensive")
        self.assertEqual(call["feedback"][0]["author_name"], "The Boss")
        self.assertIn("too expensive", call["transcript"])
        with self.assertRaises(ToolError):
            mcp_server.get_call("nope")

    def test_transcript_pages(self):
        first = mcp_server.get_transcript("1", max_chars=1000)
        self.assertIsNone(first["next_offset"])
        self.assertTrue(first["transcript"].startswith("agent: Salam"))

    def test_search_transcripts(self):
        found = mcp_server.search_transcripts("EXPENSIVE")
        self.assertEqual([c["id"] for c in found["calls"]], ["2"])
        self.assertIn("too expensive", found["calls"][0]["snippets"][0])

    def test_agent_profile_and_trends(self):
        profile = mcp_server.get_agent_profile("101")
        self.assertEqual(profile["sales"]["calls"], 2)
        self.assertEqual(profile["sales"]["avg_overall"], 6.0)
        self.assertEqual(profile["sales"]["win_rate"], 0.5)
        self.assertEqual(profile["human_review"], {"avg_score": 3, "reviews": 1})
        self.assertEqual(profile["sales"]["recent_mistakes"][0]["call_id"], "2")
        trends = mcp_server.score_trends(group_by="week")
        self.assertEqual([(g["week"], g["calls"], g["wins"]) for g in trends["groups"]],
                         [("2026-W45", 1, 1), ("2026-W46", 1, 0)])
        service = mcp_server.score_trends(group_by="agent", kind="service")
        self.assertEqual(service["groups"], [{"agent": "102", "calls": 1, "avg_overall": 9.0, "resolved": 1,
                                              "scores": {k: 9.0 for k in mcp_server.SERVICE_SCORES}}])

    def test_collect_findings(self):
        found = mcp_server.collect_findings("objections")
        self.assertEqual(found["total"], 1)
        self.assertEqual(found["items"][0]["better_answer"], "Compare with the margin")
        tips = mcp_server.collect_findings("top_coaching_tip", outcome="sale")
        self.assertEqual(tips["items"], [{"call_id": "1", "agent": "101", "date": "2026-11-02 10:00:00",
                                          "outcome": "sale", "score": 8, "text": "tip 8"}])

    def test_reports_only_by_listed_name(self):
        reports = Path(TMP.name) / "reports"
        reports.mkdir(exist_ok=True)
        (reports / "2026-11-team.md").write_text("# Team", encoding="utf-8")
        patcher = mock.patch.object(mcp_server, "settings", dataclasses.replace(settings, reports_dir=reports))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.assertEqual([r["name"] for r in mcp_server.list_reports()["reports"]], ["2026-11-team.md"])
        self.assertEqual(mcp_server.get_report("2026-11-team.md")["text"], "# Team")
        with self.assertRaises(ToolError):
            mcp_server.get_report("../.env")

    def test_reads_are_read_only(self):
        with mcp_server._read() as conn:
            with self.assertRaises(psycopg.errors.ReadOnlySqlTransaction):
                conn.execute("DELETE FROM calls")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0], 4)

    def test_turned_off(self):
        from mcp import Client

        async def stats():
            async with Client(mcp_server.build()) as client:
                return await client.call_tool("get_stats", {})
        mcp_auth.set_enabled(False)
        result = run(stats())  # a session already running (stdio) is refused too
        self.assertTrue(result.is_error)
        self.assertIn("turned off", result.content[0].text)
        with self.assertRaises(RuntimeError):
            mcp_server.run_stdio()
        mcp_auth.set_enabled(True)
        self.assertFalse(run(stats()).is_error)

    def test_every_tool_is_read_only_over_the_protocol(self):
        from mcp import Client

        async def session():
            async with Client(mcp_server.build(), raise_exceptions=True) as client:
                tools = (await client.list_tools()).tools
                result = await client.call_tool("get_agent_profile", {"agent": "101"})
                prompts = (await client.list_prompts()).prompts
                return tools, result, prompts
        tools, result, prompts = run(session())
        self.assertEqual(len(tools), len(mcp_server.TOOLS))
        self.assertTrue(all(t.annotations.read_only_hint for t in tools))
        self.assertFalse(result.is_error)
        self.assertEqual(json.loads(result.content[0].text)["sales"]["calls"], 2)
        self.assertIn("objection_playbook", {p.name for p in prompts})


HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def rpc(method, params=None, id_=1):
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}


INIT = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                          "clientInfo": {"name": "test", "version": "1"}})


class HttpTests(McpTestCase):
    def setUp(self):
        super().setUp()
        _, app = mcp_auth._build()
        self.http = TestClient(app, base_url="http://localhost:8765")
        self.http.__enter__()
        self.addCleanup(self.http.__exit__, None, None, None)

    def call(self, token, body):
        return self.http.post("/mcp", json=body, headers={**HEADERS, "Authorization": f"Bearer {token}"})

    def test_needs_a_token(self):
        response = self.http.post("/mcp", json=INIT, headers=HEADERS)
        self.assertEqual(response.status_code, 401)
        self.assertIn("resource_metadata", response.headers["www-authenticate"])
        self.assertEqual(self.call("ca_mcp_wrong", INIT).status_code, 401)

    def test_api_token_of_an_admin(self):
        token = mcp_auth.create_api_token("boss", "Cursor")["token"]
        self.assertEqual(self.call(token, INIT).status_code, 200)
        response = self.call(token, rpc("tools/call", {"name": "get_stats", "arguments": {}}, 2))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(json.loads(response.json()["result"]["content"][0]["text"])["total"], 4)
        with self.assertRaises(ValueError):  # agents can't make one
            mcp_auth.create_api_token("agent1")
        # Demoted: the token stops working.
        auth.create_user("boss2", "secret-password", role="admin")
        auth.update_user("boss", role="agent")
        self.assertEqual(self.call(token, INIT).status_code, 401)

    def test_revoked_token(self):
        made = mcp_auth.create_api_token("boss")
        self.assertTrue(mcp_auth.revoke_api_token(made["id"]))
        self.assertEqual(self.call(made["token"], INIT).status_code, 401)

    def test_oauth_sign_in(self):
        meta = self.http.get("/.well-known/oauth-authorization-server").json()
        self.assertEqual(meta["authorization_endpoint"], "http://localhost:8765/authorize")
        resource = self.http.get("/.well-known/oauth-protected-resource/mcp").json()
        self.assertEqual(resource["resource"], "http://localhost:8765/mcp")
        client = self.http.post("/register", json={"client_name": "Claude", "redirect_uris": [
            "http://localhost:3000/callback"], "token_endpoint_auth_method": "none"}).json()
        verifier = "v" * 64
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        response = self.http.get("/authorize", params={
            "response_type": "code", "client_id": client["client_id"], "redirect_uri": "http://localhost:3000/callback",
            "code_challenge": challenge, "code_challenge_method": "S256", "state": "xyz"}, follow_redirects=False)
        self.assertEqual(response.status_code, 302, response.text)
        consent = urlsplit(response.headers["location"])
        self.assertEqual(consent.path, "/oauth/consent")
        request_id = parse_qs(consent.query)["request"][0]
        self.assertEqual(mcp_auth.pending_request(request_id)["client_name"], "Claude")
        with self.assertRaises(PermissionError):
            mcp_auth.answer_request(request_id, "agent1")
        back = urlsplit(mcp_auth.answer_request(request_id, "boss"))
        code = parse_qs(back.query)
        self.assertEqual(code["state"], ["xyz"])
        tokens = self.http.post("/token", data={
            "grant_type": "authorization_code", "code": code["code"][0], "client_id": client["client_id"],
            "redirect_uri": "http://localhost:3000/callback", "code_verifier": verifier}).json()
        self.assertEqual(self.call(tokens["access_token"], INIT).status_code, 200)
        # Codes are single use.
        again = self.http.post("/token", data={
            "grant_type": "authorization_code", "code": code["code"][0], "client_id": client["client_id"],
            "redirect_uri": "http://localhost:3000/callback", "code_verifier": verifier})
        self.assertEqual(again.status_code, 400)
        # Refreshing rotates both tokens.
        fresh = self.http.post("/token", data={"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"],
                                               "client_id": client["client_id"]}).json()
        self.assertEqual(self.call(fresh["access_token"], INIT).status_code, 200)
        self.assertEqual(self.call(tokens["access_token"], INIT).status_code, 401)
        self.assertEqual([a["name"] for a in mcp_auth.list_access()["apps"]], ["Claude"])
        # Signing the app out.
        self.assertTrue(mcp_auth.revoke_grant(mcp_auth.list_access()["apps"][0]["grant_id"]))
        self.assertEqual(self.call(fresh["access_token"], INIT).status_code, 401)

    def test_denied(self):
        request_id = "r1"
        self.conn.execute("INSERT INTO mcp_auth_requests (id, client_id, params, expires_at) VALUES (?, 'c', ?, ?)",
                          (request_id, json.dumps({"state": "s", "scopes": None, "code_challenge": "x",
                                                   "redirect_uri": "http://localhost:3000/cb",
                                                   "redirect_uri_provided_explicitly": True}), 2**40))
        self.conn.commit()
        back = parse_qs(urlsplit(mcp_auth.answer_request(request_id, None)).query)
        self.assertEqual(back["error"], ["access_denied"])
        self.assertIsNone(mcp_auth.answer_request(request_id, "boss"))  # used up


class WebTests(McpTestCase):
    def setUp(self):
        super().setUp()
        from call_analyzer.web import server
        self.server = server
        self.admin = TestClient(server.app, cookies={server.SESSION_COOKIE: auth.create_session("boss")})
        self.agent = TestClient(server.app, cookies={server.SESSION_COOKIE: auth.create_session("agent1")})

    def test_mcp_paths_skip_the_login_check(self):
        anonymous = TestClient(self.server.app)
        self.assertEqual(anonymous.post("/mcp", json=INIT).status_code, 503)  # the lifespan didn't start it
        seen = []

        async def fake(scope, receive, send):
            seen.append(scope["path"])
            await send({"type": "http.response.start", "status": 204, "headers": []})
            await send({"type": "http.response.body", "body": b""})
        mcp_auth._app = fake
        self.addCleanup(setattr, mcp_auth, "_app", None)
        self.assertEqual(anonymous.post("/mcp", json=INIT).status_code, 204)
        self.assertEqual(anonymous.get("/.well-known/oauth-authorization-server").status_code, 204)
        self.assertEqual(anonymous.get("/api/mcp").status_code, 401)  # the rest still needs a login
        self.assertEqual(seen, ["/mcp", "/.well-known/oauth-authorization-server"])

    def test_switch_from_settings(self):
        self.assertTrue(self.admin.get("/api/mcp").json()["enabled"])
        self.assertFalse(self.admin.put("/api/mcp", json={"enabled": False}).json()["enabled"])
        self.assertFalse(mcp_auth.is_enabled())
        mcp_auth._app = lambda scope, receive, send: None  # would answer if it were reached
        self.addCleanup(setattr, mcp_auth, "_app", None)
        anonymous = TestClient(self.server.app)
        for path in ("/mcp", "/.well-known/oauth-authorization-server", "/token"):
            response = anonymous.post(path, json=INIT) if path != "/.well-known/oauth-authorization-server" \
                else anonymous.get(path)
            self.assertEqual(response.status_code, 404, path)
            self.assertIn("turned off", response.json()["detail"])
        self.assertEqual(self.agent.put("/api/mcp", json={"enabled": True}).status_code, 403)
        self.assertTrue(self.admin.put("/api/mcp", json={"enabled": True}).json()["enabled"])

    def test_tokens_from_settings(self):
        made = self.admin.post("/api/mcp/tokens", json={"label": "n8n"}).json()
        self.assertTrue(made["token"].startswith("ca_mcp_"))
        listed = self.admin.get("/api/mcp").json()
        self.assertEqual([t["label"] for t in listed["tokens"]], ["n8n"])
        self.assertNotIn("token", listed["tokens"][0])
        self.assertEqual(self.agent.get("/api/mcp").status_code, 403)
        self.assertEqual(self.agent.post("/api/mcp/tokens", json={}).status_code, 403)
        self.assertEqual(self.admin.delete(f"/api/mcp/tokens/{made['id']}").status_code, 200)

    def test_consent_page(self):
        self.conn.execute("INSERT INTO mcp_clients (client_id, info, created_at) VALUES ('c', ?, 'now')",
                          (json.dumps({"client_id": "c", "client_name": "<ChatGPT>",
                                       "redirect_uris": ["https://chatgpt.com/cb"]}),))
        self.conn.execute("INSERT INTO mcp_auth_requests (id, client_id, params, expires_at) VALUES ('r', 'c', ?, ?)",
                          (json.dumps({"state": "s", "scopes": ["calls:read"], "code_challenge": "x",
                                       "redirect_uri": "https://chatgpt.com/cb",
                                       "redirect_uri_provided_explicitly": True}), 2**40))
        self.conn.commit()
        page = self.admin.get("/oauth/consent?request=r")
        self.assertIn("&lt;ChatGPT&gt;", page.text)
        self.assertIn("https://chatgpt.com", page.text)
        self.assertNotEqual(self.agent.get("/oauth/consent?request=r", follow_redirects=False).status_code, 200)
        answer = self.admin.post("/oauth/consent", content="request=r&decision=allow",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"},
                                 follow_redirects=False)
        self.assertEqual(answer.status_code, 303)
        self.assertTrue(answer.headers["location"].startswith("https://chatgpt.com/cb?code="))
        self.assertEqual(self.admin.get("/oauth/consent?request=r").status_code, 410)


if __name__ == "__main__":
    unittest.main()
