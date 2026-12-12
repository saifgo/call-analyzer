"""Send the CRM's lead stages to Meta's Conversions API, so Facebook learns which lead ads bring good leads.

This is Meta's "Conversions API for CRM" (Conversion Leads). Every META_CAPI_SYNC_MINUTES, sync() reads the
opportunities the CRM changed since the last run. A lead counts when its contact came from a Facebook lead form, which
means a Meta lead ID is stored in the contact field META_CAPI_LEAD_ID_FIELD. Each stage such a lead reaches is sent
once, as an event named after the stage. Meta matches the event to the lead by that ID (and the hashed phone number),
and so to the ad that brought the lead in. Leads without a Meta lead ID are never sent.

Which stage Meta optimizes for is picked in Meta's Events Manager. META_CAPI_GOAL_STAGE names the same stage here, for
two reasons:
- The status shows how many leads reached it.
- A lead that jumps past the goal without passing through it (goal Account Made, the lead goes straight to Active)
  also gets the goal event, so Meta still counts it. The stages in META_CAPI_LOST_STAGES (Rejected) never count as
  past the goal.

Meta's rules, which the code follows:
- event_time can be at most 7 days in the past and must come after the lead was created. Changes older than that
  are skipped.
- action_source is "system_generated".
- custom_data carries event_source "crm" and lead_event_source (the CRM's name). Without these, Meta ignores the
  events for lead optimization.
While META_CAPI_TEST_EVENT_CODE is set, events go to Events Manager > Test events only and don't count.
"""
import hashlib
import json
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import requests

from . import crm, db
from .adapters.crm.base import CrmError
from .config import live

log = logging.getLogger(__name__)

GRAPH_URL = "https://graph.facebook.com"
DEFAULT_API_VERSION = "v23.0"
TIMEOUT = 30
MAX_AGE = timedelta(days=7) - timedelta(minutes=10)  # Meta takes events up to 7 days old; a margin for the clock
PAGE = 200  # opportunities read from the CRM at a time
MAX_PAGES = 50  # per run; the rest are read by the next one
BATCH = 200  # events per request (Meta takes up to 1000)
# Graph API error codes that are about the token, permissions or limits, not about one event: stop the run and keep
# the watermark, so the same changes are tried again next time.
FATAL_CODES = {1, 2, 4, 10, 17, 32, 102, 190, 200, 341, 368, 613}
WATERMARK_KEY = "meta_capi.watermark"
LAST_RUN_KEY = "meta_capi.last_run"

_lock = threading.Lock()


class MetaError(Exception):
    """The Conversions API refused or couldn't be reached; the message is meant to be shown to the user."""

    def __init__(self, message: str, code: int | None = None, subcode: int | None = None):
        super().__init__(message)
        self.code = code
        self.subcode = subcode


# --- Settings --------------------------------------------------------------------------------------------------------

def _config() -> dict:
    lost = live("META_CAPI_LOST_STAGES", "REJECTED")
    try:
        minutes = max(1, int(live("META_CAPI_SYNC_MINUTES", "5")))
    except ValueError:
        minutes = 5
    return {
        "enabled": live("META_CAPI_ENABLED").lower() in ("1", "true", "yes", "on"),
        "dataset_id": live("META_CAPI_DATASET_ID"),
        "token": live("META_CAPI_TOKEN"),
        "goal": live("META_CAPI_GOAL_STAGE", "ACTIVE"),
        "lost": {s.strip() for s in lost.split(",") if s.strip()},
        "lead_id_field": live("META_CAPI_LEAD_ID_FIELD", "metaid"),
        "test_code": live("META_CAPI_TEST_EVENT_CODE"),
        "minutes": minutes,
        "version": live("META_CAPI_API_VERSION", DEFAULT_API_VERSION),
    }


def is_configured() -> bool:
    c = _config()
    return bool(c["dataset_id"] and c["token"])


def is_enabled() -> bool:
    return _config()["enabled"] and is_configured()


# --- Leads -> events -------------------------------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    """Like the CRMs' dates (internal.now), so they compare as text."""
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def lead_id_of(contact: dict | None, field: str) -> str | None:
    """The contact's Meta lead ID as digits (exports write it "l:1234567890123456"), or None if it has none."""
    if not contact:
        return None
    value = (contact.get("fields") or {}).get(field, contact.get(field))
    digits = re.sub(r"^\s*l:\s*", "", str(value or ""), flags=re.IGNORECASE).strip()
    return digits if re.fullmatch(r"\d{15,17}", digits) else None


def hash_phone(number: str) -> str | None:
    """SHA-256 of the number as Meta wants it: digits only, with the country code (Tunisia's 216 when it's missing)."""
    digits = re.sub(r"\D", "", number or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 8:
        digits = "216" + digits
    return hashlib.sha256(digits.encode()).hexdigest() if len(digits) >= 8 else None


def build_event(opportunity_id: str, stage: str, lead_id: str, phones: list[str], event_time: datetime,
                crm_name: str) -> dict:
    hashed = [h for h in (hash_phone(p) for p in phones) if h]
    user_data: dict = {"lead_id": int(lead_id)}
    if hashed:
        user_data["ph"] = hashed
    return {
        "event_name": stage,
        "event_time": int(event_time.timestamp()),
        "event_id": f"{opportunity_id}:{stage}",  # Meta drops a second event with the same id
        "action_source": "system_generated",
        "user_data": user_data,
        "custom_data": {"event_source": "crm", "lead_event_source": crm_name},
    }


def _stages_to_send(stage: str, goal: str, lost: set[str], order: list[str]) -> list[str]:
    """The lead's stage, and the goal too when the lead is past it (later in the pipeline, not a lost stage)."""
    stages = [stage]
    if (stage != goal and stage not in lost and goal not in lost and stage in order and goal in order
            and order.index(stage) > order.index(goal)):
        stages.append(goal)
    return stages


# --- Graph API -------------------------------------------------------------------------------------------------------

def _graph(method: str, path: str, **kwargs) -> dict:
    c = _config()
    if not (c["dataset_id"] and c["token"]):
        raise MetaError("Add META_CAPI_DATASET_ID and META_CAPI_TOKEN in Settings first.")
    params = {**kwargs.pop("params", {}), "access_token": c["token"]}
    try:
        res = requests.request(method, f"{GRAPH_URL}/{c['version']}/{path}", params=params, timeout=TIMEOUT,
                               **kwargs)
    except requests.RequestException as exc:
        raise MetaError(f"Couldn't reach Meta: {exc.__class__.__name__}") from exc
    try:
        body = res.json()
    except ValueError:
        body = {}
    if not res.ok or "error" in body:
        err = body.get("error") or {}
        message = err.get("error_user_msg") or err.get("message") or f"Meta answered {res.status_code}"
        raise MetaError(message, err.get("code"), err.get("error_subcode"))
    return body


def _post_events(events: list[dict], test_code: str) -> dict:
    payload = {"data": events}
    if test_code:
        payload["test_event_code"] = test_code
    return _graph("POST", f"{_config()['dataset_id']}/events", json=payload)


def _is_fatal(exc: MetaError) -> bool:
    # Subcode 33: the dataset doesn't exist or the token can't use it.
    return exc.code is None or exc.code in FATAL_CODES or exc.subcode == 33


def _send(events: list[dict], test_code: str) -> list[str | None]:
    """Send the events; returns each one's error (None: Meta took it). Raises MetaError when the problem isn't one
    event's (the token, the dataset, the connection), so nothing is recorded and the run is tried again later."""
    errors: list[str | None] = []
    for start in range(0, len(events), BATCH):
        batch = events[start:start + BATCH]
        try:
            _post_events(batch, test_code)
            errors += [None] * len(batch)
            continue
        except MetaError as exc:
            if _is_fatal(exc):
                raise
            if len(batch) == 1:
                errors.append(str(exc))
                continue
        # Meta refuses the whole request for one bad event: send them one by one to find which.
        found = []
        for event in batch:
            try:
                _post_events([event], test_code)
                found.append(None)
            except MetaError as exc:
                if _is_fatal(exc):
                    raise
                found.append(str(exc))
        if len(set(found)) == 1 and found[0] is not None:  # all refused alike: a setup problem, not the events
            raise MetaError(found[0])
        errors += found
    return errors


def check_connection() -> dict:
    """Whether the token can see the dataset: its name."""
    body = _graph("GET", _config()["dataset_id"], params={"fields": "id,name"})
    return {"id": body.get("id"), "name": body.get("name")}


# --- State -----------------------------------------------------------------------------------------------------------

def _get_state(conn, key: str) -> str | None:
    row = conn.execute("SELECT value FROM op_settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def _set_state(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO op_settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = ?",
                 (key, value, value))


def _record(conn, event: dict, opportunity_id: str, stage: str, status: str, error: str | None) -> None:
    lead_id = str(event["user_data"]["lead_id"])
    when = _iso(datetime.fromtimestamp(event["event_time"], timezone.utc))
    conn.execute("""INSERT INTO meta_events (opportunity_id, stage, lead_id, event_time, status, error, sent_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (opportunity_id, stage) DO UPDATE SET lead_id = excluded.lead_id,
                      event_time = excluded.event_time, status = excluded.status, error = excluded.error,
                      attempts = meta_events.attempts + 1, sent_at = excluded.sent_at""",
                 (opportunity_id, stage, lead_id, when, status, error, _iso(_now())))


# --- Sync ------------------------------------------------------------------------------------------------------------

def _collect(adapter, since: str, now: datetime, c: dict, order: list[str], sent: set[tuple[str, str]],
             counts: dict) -> tuple[list[tuple[str, str, dict]], str | None]:
    """The events to send for the opportunities changed since `since`, and the latest change seen."""
    out, latest, cursor = [], None, None
    for _ in range(MAX_PAGES):
        leads, cursor = adapter.changed_opportunities(since, PAGE, cursor)
        for lead in leads:
            counts["read"] += 1
            if lead.get("updated_at") and (latest is None or lead["updated_at"] > latest):
                latest = lead["updated_at"]
            stage, contact = lead.get("stage"), lead.get("contact")
            lead_id = lead_id_of(contact, c["lead_id_field"])
            if not stage:
                continue
            if not lead_id:
                counts["no_lead_id"] += 1
                continue
            changed = min(_parse(lead.get("updated_at")) or now, now)
            created = _parse(lead.get("created_at"))
            if created and changed < created:
                changed = created
            if now - changed > MAX_AGE:
                counts["too_old"] += 1
                continue
            for name in _stages_to_send(stage, c["goal"], c["lost"], order):
                if (lead["id"], name) in sent:
                    counts["already"] += 1
                    continue
                sent.add((lead["id"], name))  # once per run, even if the CRM pages over it twice
                event = build_event(lead["id"], name, lead_id, (contact or {}).get("phones") or [], changed,
                                    adapter.label or adapter.name)
                out.append((lead["id"], name, event))
        if not cursor:
            break
    return out, latest


def sync(now: datetime | None = None) -> dict:
    """Send the stages reached since the last run. Returns what it did; raises MetaError or CrmError when it couldn't
    (the next run starts from the same place)."""
    if not _lock.acquire(blocking=False):
        raise MetaError("A sync is already running.")
    try:
        return _sync(now or _now())
    finally:
        _lock.release()


def _sync(now: datetime) -> dict:
    c = _config()
    if not (c["dataset_id"] and c["token"]):
        raise MetaError("Add META_CAPI_DATASET_ID and META_CAPI_TOKEN in Settings first.")
    adapter = crm.adapter()
    if not adapter.is_configured():
        raise MetaError(f"The CRM isn't set up: {adapter.not_configured_message()}.")
    started = time.monotonic()
    counts = {"read": 0, "sent": 0, "failed": 0, "no_lead_id": 0, "too_old": 0, "already": 0}
    report = {"at": _iso(now), "test": bool(c["test_code"]), **counts, "error": None}
    conn = db.connect()
    try:
        floor = _iso(now - MAX_AGE)
        since = max(_get_state(conn, WATERMARK_KEY) or floor, floor)
        sent = {(r["opportunity_id"], r["stage"]) for r in conn.execute(
            "SELECT opportunity_id, stage FROM meta_events WHERE status = 'sent'")}
        order = [s["value"] for s in crm.opportunity_stages()]
        try:
            todo, latest = _collect(adapter, since, now, c, order, sent, counts)
        except NotImplementedError:
            raise MetaError(f"{adapter.label} can't list what changed, so its stages can't be sent.") from None
        errors = _send([e for _, _, e in todo], c["test_code"]) if todo else []
        for (opportunity_id, stage, event), error in zip(todo, errors):
            status = "failed" if error else ("test" if c["test_code"] else "sent")
            _record(conn, event, opportunity_id, stage, status, error)
            counts["failed" if error else "sent"] += 1
            if error:
                log.warning("Meta refused %s for opportunity %s: %s", stage, opportunity_id, error)
        if latest:
            _set_state(conn, WATERMARK_KEY, latest)
        report.update(counts, seconds=round(time.monotonic() - started, 1))
        _set_state(conn, LAST_RUN_KEY, json.dumps(report))
        conn.commit()
        return report
    except (MetaError, CrmError) as exc:
        conn.rollback()
        report.update(counts, error=str(exc), sent=0)
        _set_state(conn, LAST_RUN_KEY, json.dumps(report))
        conn.commit()
        raise
    finally:
        conn.close()


def send_test_event() -> dict:
    """One real lead's current stage, sent with the test event code: it shows in Events Manager > Test events and
    doesn't count. Nothing is recorded."""
    c = _config()
    if not c["test_code"]:
        raise MetaError("Add META_CAPI_TEST_EVENT_CODE first: Events Manager > your dataset > Test events shows it.")
    adapter, now = crm.adapter(), _now()
    cursor = None
    for _ in range(MAX_PAGES):
        try:
            leads, cursor = adapter.changed_opportunities(_iso(now - MAX_AGE), PAGE, cursor)
        except NotImplementedError:
            raise MetaError(f"{adapter.label} can't list what changed, so its stages can't be sent.") from None
        for lead in reversed(leads):
            lead_id = lead_id_of(lead.get("contact"), c["lead_id_field"])
            if lead_id and lead.get("stage"):
                changed = min(_parse(lead.get("updated_at")) or now, now)
                event = build_event(lead["id"], lead["stage"], lead_id, (lead["contact"] or {}).get("phones") or [],
                                    changed, adapter.label or adapter.name)
                body = _post_events([event], c["test_code"])
                return {"lead": lead.get("name"), "stage": lead["stage"],
                        "events_received": body.get("events_received", 0)}
        if not cursor:
            break
    raise MetaError(f"No lead changed in the last 7 days has a Meta lead ID in the contact field "
                    f"{c['lead_id_field']!r}.")


def status() -> dict:
    """What the Settings page shows."""
    c = _config()
    conn = db.connect()
    since = _iso(_now() - timedelta(days=30))
    by_stage = {r["stage"]: r["n"] for r in conn.execute(
        "SELECT stage, COUNT(*) AS n FROM meta_events WHERE status = 'sent' AND sent_at >= ? GROUP BY stage",
        (since,))}
    totals = {r["status"]: r["n"] for r in conn.execute(
        "SELECT status, COUNT(*) AS n FROM meta_events GROUP BY status")}
    failures = [dict(r) for r in conn.execute(
        "SELECT opportunity_id, stage, error, sent_at FROM meta_events WHERE status = 'failed' "
        "ORDER BY sent_at DESC LIMIT 5")]
    last_run = _get_state(conn, LAST_RUN_KEY)
    watermark = _get_state(conn, WATERMARK_KEY)
    conn.close()
    try:
        stages = crm.opportunity_stages()
    except Exception:  # the status must open even when the CRM doesn't answer
        stages = []
    return {
        "configured": bool(c["dataset_id"] and c["token"]),
        "enabled": c["enabled"],
        "test_mode": bool(c["test_code"]),
        "goal": c["goal"],
        "lead_id_field": c["lead_id_field"],
        "minutes": c["minutes"],
        "stages": [{"value": s["value"], "label": s["label"]} for s in stages],
        "last_run": json.loads(last_run) if last_run else None,
        "watermark": watermark,
        "sent_30d": by_stage,
        "totals": {"sent": totals.get("sent", 0), "failed": totals.get("failed", 0), "test": totals.get("test", 0)},
        "failures": failures,
        "running": _lock.locked(),
    }


def sync_loop(stop: threading.Event) -> None:
    """Runs sync() every META_CAPI_SYNC_MINUTES while it's turned on; setting changes apply without a restart."""
    last = 0.0
    while not stop.wait(30):
        c = _config()
        if not (c["enabled"] and c["dataset_id"] and c["token"]):
            last = 0.0  # run right away when it's turned on
            continue
        if time.time() - last < c["minutes"] * 60:
            continue
        last = time.time()
        try:
            report = sync()
            if report["sent"] or report["failed"]:
                log.info("Conversions API: sent %s lead stages to Meta, %s refused", report["sent"],
                         report["failed"])
        except (MetaError, CrmError) as exc:
            log.warning("Conversions API sync failed: %s", exc)
        except Exception:
            log.exception("Conversions API sync failed")
