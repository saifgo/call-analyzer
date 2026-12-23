"""Backups (backup.py and web/backup_api.py): what the ZIP holds, what it never holds, and who may make one.

    python -m unittest tests.test_backup -v
"""
import dataclasses
import hashlib
import io
import json
import os
import re
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest import mock

TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.setdefault("DATA_DIR", str(Path(TMP.name) / "data"))
os.environ.setdefault("ENV_FILE", str(Path(TMP.name) / ".env"))
for key in ("CRM_API_KEY", "CRM_PROVIDER", "CRM_BASE_URL"):
    os.environ.pop(key, None)

import pgtest  # noqa: E402,F401  (before call_analyzer: the test database)
from call_analyzer import auth, backup, crm, db  # noqa: E402
from call_analyzer.adapters.crm.base import CrmAdapter  # noqa: E402
from call_analyzer.adapters.crm.internal import InternalCrm  # noqa: E402
from call_analyzer.config import settings  # noqa: E402

TABLES = ("calls", "feedback", "users", "user_agents", "sessions", "softphones", "shares", "workers", "op_calls",
          "op_campaigns", "op_inbound", "wa_messages", "crm_people", "crm_phones", "crm_opportunities", "crm_notes",
          "crm_fields")
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
ARABIC_LINE = "صباح الخير، نحب نحكي معاك على العرض متاع TuniMobile"

SALES = {
    "call_kind": "sales", "is_sales_conversation": True, "call_category": "prospecting",
    "summary": "The customer asked about prices.", "outcome": "appointment_or_next_step", "customer_interest": "high",
    "overall_score": 7, "scores": {"opening": 8, "discovery": 6, "pitch": 7, "objection_handling": 5, "closing": 9,
                                   "tone_and_listening": 7},
    "strengths": ["Warm greeting"], "mistakes": [{"quote": "ok", "problem": "Too short", "better_version": "Sure!"}],
    "objections": [{"objection": "Too expensive", "how_handled": "Ignored", "better_answer": "Compare the value"}],
    "missed_opportunities": ["Upsell"], "top_coaching_tip": "Ask more questions", "follow_up_action": "Call Monday",
    "voice": {"score": 6, "agent_tone": "calm_professional", "customer_tone": "positive", "evidence": "0:10 calm",
              "coaching_tip": "Smile", "confidence": "high"},
}
SERVICE = {
    "call_kind": "service", "issue_category": "technical_problem", "summary": "Printer broken.",
    "resolution_status": "resolved", "customer_sentiment": "satisfied", "overall_score": 4,
    "scores": {"greeting": 3, "understanding": 4, "solution": 5, "clarity": 4, "empathy_and_tone": 4, "resolution": 6},
    "strengths": [], "mistakes": [], "missed_opportunities": [], "top_coaching_tip": "Greet", "follow_up_action": "",
}


def read_xlsx(data: bytes) -> dict[str, list[list[str]]]:
    """{sheet name: rows of cell texts}, enough to check what a spreadsheet says."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        shared = []
        if "xl/sharedStrings.xml" in zf.namelist():
            shared = ["".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t"))
                      for si in ET.fromstring(zf.read("xl/sharedStrings.xml")).findall("m:si", NS)]
        names = [s.get("name") for s in ET.fromstring(zf.read("xl/workbook.xml")).find("m:sheets", NS)]
        sheets = {}
        for i, name in enumerate(names, 1):
            rows = []
            for row in ET.fromstring(zf.read(f"xl/worksheets/sheet{i}.xml")).iter(f"{{{NS['m']}}}row"):
                cells = {}
                for c in row.findall("m:c", NS):
                    col = re.match(r"[A-Z]+", c.get("r")).group()
                    index = 0
                    for ch in col:
                        index = index * 26 + ord(ch) - 64
                    if c.get("t") == "inlineStr":
                        text = "".join(t.text or "" for t in c.iter(f"{{{NS['m']}}}t"))
                    elif c.get("t") == "s":
                        text = shared[int(c.find("m:v", NS).text)]
                    else:
                        v = c.find("m:v", NS)
                        text = v.text if v is not None else ""
                    cells[index - 1] = text
                rows.append([cells.get(i, "") for i in range(max(cells) + 1 if cells else 0)])
            sheets[name] = rows
        return sheets


def as_dicts(rows: list[list[str]]) -> list[dict[str, str]]:
    header = rows[0]
    return [dict(zip(header, row + [""] * (len(header) - len(row)))) for row in rows[1:]]


class BackupCase(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        for table in TABLES:
            self.conn.execute(f"DELETE FROM {table}")
        self.conn.commit()
        self.tmp = Path(tempfile.mkdtemp(dir=TMP.name))
        reports = self.tmp / "reports"
        reports.mkdir()
        (reports / "team-2026-12.md").write_text("# Team report\n\nGood month.", encoding="utf-8")
        patcher = mock.patch.object(backup, "settings", dataclasses.replace(settings, reports_dir=reports))
        patcher.start()
        self.addCleanup(patcher.stop)
        crm.use(InternalCrm())
        self.addCleanup(crm.use, None)

    def call(self, call_id, date, analysis=None, transcript="", audio: bytes | None = None, agent="101"):
        audio_path = None
        if audio is not None:
            audio_path = self.tmp / f"{call_id}.mp3"
            audio_path.write_bytes(audio)
        self.conn.execute(
            """INSERT INTO calls (id, type, caller, called, agent, customer, date_call, duration, filename, audio_path,
                                  transcript, analysis, voice)
               VALUES (?, 'OUT', ?, '22602716', ?, '22602716', ?, 125, ?, ?, ?, ?, ?)""",
            (call_id, agent, agent, date, f"{call_id}.mp3", str(audio_path) if audio_path else None, transcript,
             json.dumps(analysis, ensure_ascii=False) if analysis else None,
             json.dumps({"tracks": [{"label": "mixed", "summary": {"dominant": "neutral", "speech_share": 0.8}}]})))
        self.conn.commit()

    def make(self, **options) -> tuple[dict, zipfile.ZipFile]:
        path = self.tmp / backup.new_name()
        manifest = backup.create(path, app_url="https://calls.example.com", **options)
        zf = zipfile.ZipFile(path)
        self.addCleanup(zf.close)
        return manifest, zf

    def seed(self):
        auth.create_user("boss", "a-long-password-1", "admin", "The Boss", [])  # setUp empties users
        auth.create_user("sami", "a-long-password-2", "agent", "Sami", ["101"])
        self.session = auth.create_session("boss")
        self.conn.execute("INSERT INTO softphones (username, extension, password, updated_at) "
                          "VALUES ('sami', '101', 'SIP-SECRET-PASSWORD', '2026-12-01T10:00:00')")
        self.conn.execute("INSERT INTO shares (token, call_id, created_at) VALUES ('SHARE-TOKEN-XYZ', 'c1', 'now')")
        self.conn.execute("INSERT INTO workers (id, name, token_hash, created_at) "
                          "VALUES ('w1', 'PC', 'WORKER-TOKEN-HASH', '2026-12-01T10:00:00')")
        self.call("c1", "2026-12-10 10:00:00", SALES, f"[00:01] speaker_0: {ARABIC_LINE}", audio=b"ID3 fake mp3")
        self.call("c2", "2026-11-05 09:00:00", SERVICE, "[00:01] speaker_0: Bonjour")
        self.call("c3", "2026-10-01 09:00:00")  # not transcribed yet
        self.conn.execute("INSERT INTO feedback (call_id, author, body, score, created_at, updated_at) "
                          "VALUES ('c1', 'boss', 'Bien joué', 8, '2026-12-11T08:00:00', '2026-12-11T08:00:00')")
        self.conn.execute("INSERT INTO feedback (call_id, author, body, score, created_at, updated_at) "
                          "VALUES ('c2', 'boss', 'Slow', 5, '2026-11-06T08:00:00', '2026-11-06T08:00:00')")
        crm_ = InternalCrm()
        person = crm_.create_person("Ali Ben Salah", "22 602 716", "Sfax", "ali@example.com")["id"]
        opp = crm_.create_opportunity("Ali lead", person, "NEW", None)["id"]
        crm_.add_note("Call", "Wants a **PDA**", opp, person)
        campaign = self.conn.execute(
            "INSERT INTO op_campaigns (name, stages, questions, outcomes, created_at, updated_at) "
            "VALUES ('Winter', '[\"NEW\"]', ?, ?, 'now', 'now')",
            (json.dumps([{"key": "shop", "label": "Shop name", "type": "text", "section": "Q"}]),
             json.dumps([{"value": "interested", "label": "Interested", "stage": "NEW", "reached": True}]))).lastrowid
        lead = {"id": opp, "name": "Ali lead", "stage": "NEW", "contact": {"id": person, "name": "Ali Ben Salah",
                                                                           "phones": ["+216 22602716"]}}
        self.conn.execute(
            """INSERT INTO op_calls (opportunity_id, person_id, lead, source, status, agent, answers, outcome, note,
                                     created_at, campaign_id, phone, call_id, call_started_at, call_ended_at)
               VALUES (?, ?, ?, 'queue', 'done', 'sami', ?, 'interested', 'Call back after Eid', '2026-12-10T09:59:00',
                       ?, '+216 22602716', 'c1', '2026-12-10T10:00:00', '2026-12-10T10:02:05')""",
            (opp, person, json.dumps(lead, ensure_ascii=False), json.dumps({"shop": "Kiosque Ali"}), campaign))
        self.conn.commit()
        return person, opp

    def test_the_backup_holds_every_call_with_its_analysis_contacts_and_feedback(self):
        self.seed()
        manifest, zf = self.make(include_audio=True)
        names = set(zf.namelist())
        for expected in ("README.txt", "manifest.json", "calls.xlsx", "contacts.xlsx", "desk_calls.xlsx",
                         "feedback.xlsx", "transcripts/c1.txt", "transcripts/c2.txt", "audio/c1_c1.mp3",
                         "coaching-reports/team-2026-12.md", "data/calls.jsonl", "data/crm_people.jsonl"):
            self.assertIn(expected, names)
        self.assertNotIn("transcripts/c3.txt", names)  # nothing to write yet
        self.assertEqual(zf.read("audio/c1_c1.mp3"), b"ID3 fake mp3")
        self.assertIn(ARABIC_LINE, zf.read("transcripts/c1.txt").decode("utf-8"))

        calls = {r["Call ID"]: r for r in as_dicts(read_xlsx(zf.read("calls.xlsx"))["Calls"])}
        self.assertEqual(set(calls), {"c1", "c2", "c3"})
        c1, c2 = calls["c1"], calls["c2"]
        self.assertEqual((c1["Kind"], c1["Outcome"], c1["Overall score"], c1["Closing"], c1["Customer interest"]),
                         ("Sales", "Appointment or next step", "7", "9", "High"))
        self.assertEqual((c1["Agent"], c1["Voice tone score"], c1["Agent tone"]), ("Sami", "6", "Calm professional"))
        self.assertIn("Say instead: Sure!", c1["Mistakes"])
        self.assertEqual((c1["People's rating (avg)"], c1["People's notes"]), ("8", "The Boss (8/10): Bien joué"))
        self.assertEqual((c1["Desk outcome"], c1["Desk campaign"], c1["Desk contact"]),
                         ("Interested", "Winter", "Ali Ben Salah"))
        self.assertEqual(c1["Link"], "Open")
        self.assertIn(ARABIC_LINE, c1["Transcript"])
        self.assertEqual(c1["Recording file"], "audio/c1_c1.mp3")
        self.assertEqual((c2["Kind"], c2["Outcome"], c2["Resolution"], c2["Closing"]),
                         ("Service", "Resolved", "6", ""))  # service calls have their own scores

        contacts = read_xlsx(zf.read("contacts.xlsx"))
        self.assertEqual(set(contacts), {"Contacts", "Leads", "Notes"})
        person = as_dicts(contacts["Contacts"])[0]
        self.assertEqual((person["Name"], person["City"], person["Leads"]), ("Ali Ben Salah", "Sfax", "1"))
        self.assertEqual(as_dicts(contacts["Leads"])[0]["Last desk outcome"], "Interested")
        self.assertIn("PDA", as_dicts(contacts["Notes"])[0]["Note"])

        desk = as_dicts(read_xlsx(zf.read("desk_calls.xlsx"))["Desk calls"])[0]
        self.assertEqual((desk["Outcome"], desk["Answers"], desk["Talk time (s)"], desk["Agent"]),
                         ("Interested", "Shop name: Kiosque Ali", "125", "Sami"))
        feedback = as_dicts(read_xlsx(zf.read("feedback.xlsx"))["Feedback"])
        self.assertEqual(sorted((f["Call ID"], f["Rating"]) for f in feedback), [("c1", "8"), ("c2", "5")])

        # The links point at the call in the app; Excel keeps them in the sheet's relationships.
        with zipfile.ZipFile(io.BytesIO(zf.read("calls.xlsx"))) as xlsx:
            rels = "".join(xlsx.read(n).decode() for n in xlsx.namelist() if n.endswith(".rels"))
        self.assertIn('Target="https://calls.example.com/calls/c1"', rels)

    def test_the_manifest_counts_every_row_and_hashes_every_file(self):
        self.seed()
        manifest, zf = self.make()
        for table in ("calls", "feedback", "op_calls", "crm_people", "crm_notes", "users"):
            count = self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            self.assertEqual(manifest["tables"][table], count, table)
            self.assertEqual(len(zf.read(f"data/{table}.jsonl").decode().splitlines()), count, table)
        for name, info in manifest["files"].items():
            data = zf.read(name)
            self.assertEqual((len(data), hashlib.sha256(data).hexdigest()), (info["bytes"], info["sha256"]), name)
        row = json.loads(zf.read("data/calls.jsonl").decode().splitlines()[0])
        self.assertIn(row["id"], {"c1", "c2", "c3"})
        stored = self.conn.execute("SELECT analysis FROM calls WHERE id = ?", (row["id"],)).fetchone()[0]
        self.assertEqual(row["analysis"], stored)  # JSON columns exactly as stored
        self.assertFalse(manifest["options"]["include_audio"])
        self.assertFalse([n for n in zf.namelist() if n.startswith("audio/")])

    def test_no_password_token_or_session_is_ever_in_it(self):
        self.seed()
        manifest, zf = self.make(include_audio=True)
        hashes = [r[0] for r in self.conn.execute("SELECT password_hash FROM users")]
        secrets = ["SIP-SECRET-PASSWORD", "SHARE-TOKEN-XYZ", "WORKER-TOKEN-HASH", self.session,
                   hashlib.sha256(self.session.encode()).hexdigest(), *hashes]
        for name in zf.namelist():
            data = zf.read(name)
            if name.endswith(".xlsx"):
                with zipfile.ZipFile(io.BytesIO(data)) as xlsx:
                    data = b"".join(xlsx.read(n) for n in xlsx.namelist())
            for secret in secrets:
                self.assertNotIn(secret.encode(), data, f"{name} holds a secret")
        for table in ("sessions", "softphones", "shares", "report_shares", "schema_migrations"):
            self.assertIn(table, manifest["excluded_tables"])
            self.assertNotIn(f"data/{table}.jsonl", zf.namelist())
        self.assertEqual(manifest["excluded_columns"]["users"], ["password_hash"])
        self.assertEqual(manifest["excluded_columns"]["workers"], ["token_hash"])
        self.assertIn("boss", zf.read("data/users.jsonl").decode())  # the accounts themselves are kept

    def test_a_period_limits_the_calls_and_what_follows_them(self):
        self.seed()
        manifest, zf = self.make(since="2026-11-01", until="2026-12-01")
        calls = as_dicts(read_xlsx(zf.read("calls.xlsx"))["Calls"])
        self.assertEqual([c["Call ID"] for c in calls], ["c2"])
        self.assertEqual([f["Call ID"] for f in as_dicts(read_xlsx(zf.read("feedback.xlsx"))["Feedback"])], ["c2"])
        self.assertEqual((manifest["tables"]["calls"], manifest["tables"]["feedback"], manifest["tables"]["op_calls"]),
                         (1, 1, 0))
        self.assertEqual(manifest["tables"]["crm_people"], 1)  # contacts are always all of them
        self.assertEqual(manifest["options"]["period"], "2026-11-01 to 2026-11-30")
        with self.assertRaises(backup.BackupError):
            backup.create(self.tmp / "x.zip", since="2026-12-01", until="2026-11-01")
        with self.assertRaises(backup.BackupError):
            backup.create(self.tmp / "x.zip", since="last week")

    def test_with_an_external_crm_contacts_are_the_snapshots_the_desk_saved(self):
        class External(CrmAdapter):
            name, label, local = "fake", "Fake CRM", False

        self.seed()
        self.conn.execute("DELETE FROM crm_people")  # an external CRM's contacts aren't in the database
        self.conn.commit()
        crm.use(External())
        manifest, zf = self.make()
        self.assertEqual(manifest["crm"], {"provider": "Fake CRM", "contacts": "snapshot"})
        sheets = read_xlsx(zf.read("contacts.xlsx"))
        self.assertEqual(list(sheets), ["Contacts (CRM snapshot)"])
        contact = as_dicts(sheets["Contacts (CRM snapshot)"])[0]
        self.assertEqual((contact["Name"], contact["Phones"], contact["Lead"], contact["Desk calls"],
                          contact["Last desk outcome"]), ("Ali Ben Salah", "+216 22602716", "Ali lead", "1", "Interested"))
        self.assertIn("snapshot", zf.read("README.txt").decode())


class BackupApiCase(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from call_analyzer.web import server
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        for user, role in (("admin1", "admin"), ("agent1", "agent")):
            self.conn.execute("DELETE FROM users WHERE username = ?", (user,))
            self.conn.commit()
            auth.create_user(user, "a-long-password", role, user, [])
        self.http = {user: TestClient(server.app, cookies={server.SESSION_COOKIE: auth.create_session(user)})
                     for user in ("admin1", "agent1")}

    def wait(self) -> dict:
        for _ in range(200):
            state = self.http["admin1"].get("/api/backups").json()
            if not state["current"]["running"]:
                return state
            time.sleep(0.05)
        self.fail("the backup didn't finish")

    def test_an_admin_makes_downloads_and_deletes_a_backup(self):
        admin = self.http["admin1"]
        r = admin.post("/api/backups", json={"include_audio": False})
        self.assertEqual(r.status_code, 200, r.text)
        state = self.wait()
        self.assertIsNone(state["current"]["error"])
        item = next(b for b in state["backups"] if b["name"] == r.json()["name"])
        self.assertFalse(item["include_audio"])
        r = admin.get(f"/api/backups/{item['name']}")
        self.assertEqual((r.status_code, r.headers["content-type"]), (200, "application/zip"))
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            self.assertIn("manifest.json", zf.namelist())
        self.assertEqual(admin.delete(f"/api/backups/{item['name']}").status_code, 200)
        self.assertEqual(admin.get(f"/api/backups/{item['name']}").status_code, 404)

    def test_agents_cant_make_or_download_backups(self):
        agent = self.http["agent1"]
        self.assertEqual(agent.get("/api/backups").status_code, 403)
        self.assertEqual(agent.post("/api/backups", json={}).status_code, 403)
        self.assertEqual(agent.get("/api/backups/call-analyzer-backup-2026-12-23-120000.zip").status_code, 403)

    def test_a_calls_link_opens_its_page_after_logging_in(self):
        from fastapi.testclient import TestClient
        from call_analyzer.web import server
        r = self.http["agent1"].get("/calls/c%201", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/#calls/c%201"))
        r = TestClient(server.app).get("/calls/c1", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/login?next=/calls/c1"))

    def test_only_backup_files_can_be_downloaded(self):
        admin = self.http["admin1"]
        for name in ("..%2F.env", "notes.txt", "call-analyzer-backup-2026-12-23-120000.zip.part"):
            self.assertEqual(admin.get(f"/api/backups/{name}").status_code, 404, name)
        self.assertEqual(admin.post("/api/backups", json={"since": "yesterday"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
