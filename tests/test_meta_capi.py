"""Sending CRM lead stages to Meta's Conversions API (meta_capi.py). No request reaches Meta or a real CRM.

    python -m unittest tests.test_meta_capi -v
"""
import hashlib
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.setdefault("DATA_DIR", str(Path(TMP.name) / "data"))
os.environ.setdefault("ENV_FILE", str(Path(TMP.name) / ".env"))
for key in ("CRM_API_KEY", "CRM_PROVIDER", "CRM_BASE_URL"):
    os.environ.pop(key, None)

import pgtest  # noqa: E402,F401  (before call_analyzer: the test database)
from call_analyzer import crm, db, meta_capi  # noqa: E402
from call_analyzer.adapters.crm.base import CrmAdapter  # noqa: E402
from call_analyzer.adapters.crm.internal import InternalCrm  # noqa: E402

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
STAGES = [{"value": v, "label": v.title()} for v in
          ("NEW", "ATTEMPTED", "IN_TALK", "WAITING_REPLY", "ACCOUNT_MADE", "ACTIVE", "REJECTED")]
LEAD_ID = "1234567890123456"


def iso(moment: datetime) -> str:
    return meta_capi._iso(moment)


def lead(opp_id: str, stage: str, updated: datetime, metaid: str | None = f"l:{LEAD_ID}",
         created: datetime | None = None) -> dict:
    contact = {"id": f"p-{opp_id}", "name": "Sami", "phones": ["+216 22602716"],
               "fields": {"metaid": metaid} if metaid is not None else {}}
    return {"id": opp_id, "name": f"Lead {opp_id}", "stage": stage, "updated_at": iso(updated),
            "created_at": iso(created or updated - timedelta(hours=1)), "contact": contact}


class ChangesCrm(CrmAdapter):
    """Opportunities with their last change; changed_opportunities pages through them like a real CRM."""
    name = "fake"
    label = "Twenty"

    def __init__(self, leads: list[dict]):
        self.leads = leads
        self.calls = []

    def is_configured(self):
        return True

    def stages(self):
        return STAGES

    def changed_opportunities(self, since, limit, after=None):
        self.calls.append(since)
        found = sorted((x for x in self.leads if x["updated_at"] >= since), key=lambda x: (x["updated_at"], x["id"]))
        start = int(after or 0)
        return found[start:start + limit], str(start + limit) if start + limit < len(found) else None


class Graph:
    """Meta's /events endpoint: takes the events, or refuses the ones whose lead ID is in `bad`."""

    def __init__(self, bad=(), fatal: meta_capi.MetaError | None = None):
        self.bad, self.fatal = set(bad), fatal
        self.requests = []

    def __call__(self, events, test_code):
        self.requests.append((events, test_code))
        if self.fatal:
            raise self.fatal
        if any(str(e["user_data"]["lead_id"]) in self.bad for e in events):
            raise meta_capi.MetaError("Invalid lead_id", code=100)
        return {"events_received": len(events)}

    @property
    def sent(self) -> list[dict]:
        return [e for events, _ in self.requests for e in events]


class Case(unittest.TestCase):
    settings = {"META_CAPI_DATASET_ID": "999", "META_CAPI_TOKEN": "tok", "META_CAPI_ENABLED": "true"}

    def setUp(self):
        conn = db.connect()
        conn.execute("DELETE FROM meta_events")
        conn.execute("DELETE FROM op_settings WHERE key LIKE 'meta_capi.%'")
        conn.commit()
        conn.close()
        self.env = dict(self.settings)
        patcher = mock.patch.object(meta_capi, "live", lambda key, default="": self.env.get(key) or default)
        patcher.start()
        self.addCleanup(patcher.stop)

    def use(self, leads: list[dict], graph: Graph | None = None) -> tuple[ChangesCrm, Graph]:
        fake, graph = ChangesCrm(leads), graph or Graph()
        crm.use(fake)
        self.addCleanup(crm.use, None)
        patcher = mock.patch.object(meta_capi, "_post_events", graph)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake, graph

    def rows(self) -> dict:
        conn = db.connect()
        try:
            return {(r["opportunity_id"], r["stage"]): dict(r) for r in conn.execute("SELECT * FROM meta_events")}
        finally:
            conn.close()


class HelperTests(unittest.TestCase):
    def test_lead_id_drops_the_export_prefix_and_refuses_anything_else(self):
        self.assertEqual(meta_capi.lead_id_of({"fields": {"metaid": "l:1234567890123456"}}, "metaid"), LEAD_ID)
        self.assertEqual(meta_capi.lead_id_of({"fields": {"metaid": " 123456789012345 "}}, "metaid"), "123456789012345")
        self.assertEqual(meta_capi.lead_id_of({"metaid": "l:12345678901234567"}, "metaid"), "12345678901234567")
        for value in ("", None, "l:", "abc", "l:12345", "l:123456789012345678"):
            self.assertIsNone(meta_capi.lead_id_of({"fields": {"metaid": value}}, "metaid"), value)
        self.assertIsNone(meta_capi.lead_id_of(None, "metaid"))

    def test_phone_is_hashed_with_the_country_code(self):
        expected = hashlib.sha256(b"21622602716").hexdigest()
        for number in ("+216 22602716", "22602716", "0021622602716", "216-22-602-716"):
            self.assertEqual(meta_capi.hash_phone(number), expected, number)
        self.assertIsNone(meta_capi.hash_phone(""))

    def test_a_lead_past_the_goal_also_gets_the_goal(self):
        order = [s["value"] for s in STAGES]
        lost = {"REJECTED"}
        self.assertEqual(meta_capi._stages_to_send("ACTIVE", "ACCOUNT_MADE", lost, order), ["ACTIVE", "ACCOUNT_MADE"])
        self.assertEqual(meta_capi._stages_to_send("ACTIVE", "ACTIVE", lost, order), ["ACTIVE"])
        self.assertEqual(meta_capi._stages_to_send("IN_TALK", "ACTIVE", lost, order), ["IN_TALK"])
        self.assertEqual(meta_capi._stages_to_send("REJECTED", "ACCOUNT_MADE", lost, order), ["REJECTED"])
        self.assertEqual(meta_capi._stages_to_send("CUSTOM", "ACTIVE", lost, order), ["CUSTOM"])


class SyncTests(Case):
    def test_each_stage_is_sent_once_with_what_meta_needs(self):
        changed = NOW - timedelta(days=1)
        leads = [lead("o1", "IN_TALK", changed), lead("o2", "ATTEMPTED", changed, metaid=None)]
        fake, graph = self.use(leads)

        report = meta_capi.sync(NOW)

        self.assertEqual((report["sent"], report["no_lead_id"], report["failed"]), (1, 1, 0))
        [event] = graph.sent
        self.assertEqual(event["event_name"], "IN_TALK")
        self.assertEqual(event["event_time"], int(changed.timestamp()))
        self.assertEqual(event["event_id"], "o1:IN_TALK")
        self.assertEqual(event["action_source"], "system_generated")
        self.assertEqual(event["user_data"]["lead_id"], int(LEAD_ID))
        self.assertEqual(event["user_data"]["ph"], [hashlib.sha256(b"21622602716").hexdigest()])
        self.assertEqual(event["custom_data"], {"event_source": "crm", "lead_event_source": "Twenty"})
        self.assertEqual(graph.requests[0][1], "")  # no test code
        self.assertEqual(self.rows()[("o1", "IN_TALK")]["status"], "sent")
        self.assertEqual(fake.calls[0], iso(NOW - meta_capi.MAX_AGE))  # the first run looks back 7 days

        # Read again (same change): nothing new. Then the lead moves on: only the new stage goes.
        report = meta_capi.sync(NOW + timedelta(minutes=5))
        self.assertEqual((report["sent"], report["already"]), (0, 1))
        self.assertEqual(fake.calls[-1], iso(changed))  # from the latest change seen
        leads[0].update(stage="ACTIVE", updated_at=iso(NOW + timedelta(minutes=8)))
        meta_capi.sync(NOW + timedelta(minutes=10))
        self.assertEqual([e["event_name"] for e in graph.sent], ["IN_TALK", "ACTIVE"])

    def test_the_goal_is_sent_for_a_lead_that_skipped_it(self):
        self.env["META_CAPI_GOAL_STAGE"] = "ACCOUNT_MADE"
        _, graph = self.use([lead("o1", "ACTIVE", NOW - timedelta(hours=2))])
        meta_capi.sync(NOW)
        self.assertEqual(sorted(e["event_name"] for e in graph.sent), ["ACCOUNT_MADE", "ACTIVE"])

    def test_event_time_stays_within_what_meta_accepts(self):
        created = NOW - timedelta(hours=3)
        future = lead("o1", "IN_TALK", NOW + timedelta(hours=1), created=created)
        early = lead("o2", "IN_TALK", created - timedelta(hours=1), created=created)
        _, graph = self.use([future, early])
        meta_capi.sync(NOW)
        times = {e["event_id"]: e["event_time"] for e in graph.sent}
        self.assertEqual(times["o1:IN_TALK"], int(NOW.timestamp()))  # never in the future
        self.assertEqual(times["o2:IN_TALK"], int(created.timestamp()))  # never before the lead came in

    def test_one_refused_event_does_not_hold_up_the_others(self):
        bad = "999999999999999"
        leads = [lead("o1", "IN_TALK", NOW - timedelta(hours=2)),
                 lead("o2", "IN_TALK", NOW - timedelta(hours=1), metaid=bad)]
        self.use(leads, Graph(bad={bad}))
        report = meta_capi.sync(NOW)
        self.assertEqual((report["sent"], report["failed"]), (1, 1))
        rows = self.rows()
        self.assertEqual(rows[("o1", "IN_TALK")]["status"], "sent")
        self.assertEqual(rows[("o2", "IN_TALK")]["status"], "failed")
        self.assertIn("Invalid lead_id", rows[("o2", "IN_TALK")]["error"])

    def test_a_token_problem_records_nothing_and_starts_over_next_time(self):
        leads = [lead("o1", "IN_TALK", NOW - timedelta(hours=2))]
        fake, graph = self.use(leads, Graph(fatal=meta_capi.MetaError("Invalid OAuth access token", code=190)))
        with self.assertRaises(meta_capi.MetaError):
            meta_capi.sync(NOW)
        self.assertEqual(self.rows(), {})
        self.assertEqual(meta_capi.status()["last_run"]["error"], "Invalid OAuth access token")

        graph.fatal = None
        meta_capi.sync(NOW + timedelta(minutes=5))
        self.assertEqual(fake.calls[-1], iso(NOW + timedelta(minutes=5) - meta_capi.MAX_AGE))  # not moved on
        self.assertEqual(self.rows()[("o1", "IN_TALK")]["status"], "sent")

    def test_all_refused_alike_is_a_setup_problem(self):
        leads = [lead("o1", "IN_TALK", NOW - timedelta(hours=2), metaid="111111111111111"),
                 lead("o2", "IN_TALK", NOW - timedelta(hours=1), metaid="222222222222222")]
        self.use(leads, Graph(bad={"111111111111111", "222222222222222"}))
        with self.assertRaises(meta_capi.MetaError):
            meta_capi.sync(NOW)
        self.assertEqual(self.rows(), {})

    def test_test_mode_events_are_sent_again_for_real(self):
        self.env["META_CAPI_TEST_EVENT_CODE"] = "TEST123"
        leads = [lead("o1", "IN_TALK", NOW - timedelta(hours=2))]
        _, graph = self.use(leads)
        report = meta_capi.sync(NOW)
        self.assertTrue(report["test"])
        self.assertEqual(graph.requests[0][1], "TEST123")
        self.assertEqual(self.rows()[("o1", "IN_TALK")]["status"], "test")

        self.env["META_CAPI_TEST_EVENT_CODE"] = ""
        leads[0]["updated_at"] = iso(NOW + timedelta(minutes=1))  # changed again: read again
        meta_capi.sync(NOW + timedelta(minutes=5))
        self.assertEqual(graph.requests[-1][1], "")
        row = self.rows()[("o1", "IN_TALK")]
        self.assertEqual((row["status"], row["attempts"]), ("sent", 2))

    def test_status_counts_what_reached_the_goal(self):
        self.use([lead("o1", "ACTIVE", NOW - timedelta(hours=2)), lead("o2", "IN_TALK", NOW - timedelta(hours=1))])
        with mock.patch.object(meta_capi, "_now", lambda: NOW):
            meta_capi.sync(NOW)
            status = meta_capi.status()
        self.assertEqual(status["goal"], "ACTIVE")
        self.assertEqual(status["sent_30d"], {"ACTIVE": 1, "IN_TALK": 1})
        self.assertEqual(status["totals"]["sent"], 2)
        self.assertTrue(status["configured"] and status["enabled"])

    def test_not_set_up(self):
        self.env = {}
        self.assertFalse(meta_capi.is_enabled())
        with self.assertRaises(meta_capi.MetaError):
            meta_capi.sync(NOW)


class InternalCrmChangesTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        for table in ("crm_phones", "crm_opportunities", "crm_people"):
            self.conn.execute(f"DELETE FROM {table}")
        self.conn.execute("INSERT INTO crm_people (id, name, fields, source, created_at, updated_at) "
                          "VALUES ('p1', 'Sami', ?, 'api', '2026-12-01T00:00:00.000Z', '2026-12-01T00:00:00.000Z')",
                          ('{"metaid": "l:1234567890123456"}',))
        for i, updated in enumerate(["2026-12-09T10:00:00.000Z", "2026-12-10T10:00:00.000Z",
                                     "2026-12-10T10:00:00.000Z", "2026-12-11T10:00:00.000Z"]):
            self.conn.execute("INSERT INTO crm_opportunities (id, name, person_id, stage, created_at, updated_at) "
                              "VALUES (?, ?, 'p1', 'IN_TALK', '2026-12-01T00:00:00.000Z', ?)",
                              (f"o{i}", f"Lead {i}", updated))
        self.conn.commit()

    def test_changed_since_in_order_page_by_page_with_the_custom_fields(self):
        adapter = InternalCrm()
        first, cursor = adapter.changed_opportunities("2026-12-10T00:00:00.000Z", 2)
        self.assertEqual([x["id"] for x in first], ["o1", "o2"])
        self.assertIsNotNone(cursor)
        rest, cursor = adapter.changed_opportunities("2026-12-10T00:00:00.000Z", 2, cursor)
        self.assertEqual([x["id"] for x in rest], ["o3"])
        self.assertIsNone(cursor)
        self.assertEqual(meta_capi.lead_id_of(first[0]["contact"], "metaid"), LEAD_ID)


if __name__ == "__main__":
    unittest.main()
