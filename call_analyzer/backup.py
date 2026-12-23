"""A backup of everything the app has gathered, as one ZIP file to download (Settings > Backup) or write from the
command line (`python -m call_analyzer backup`).

What is in it:
- calls.xlsx, contacts.xlsx, desk_calls.xlsx, feedback.xlsx: the data to read and filter in Excel. One row per call
  with its outcome, scores, sentiment, summary, coaching, voice tone and the ratings people gave, and a link to the
  call's page in the app.
- transcripts/: one text file per call.
- coaching-reports/: the team and agent reports (Markdown).
- audio/: the recordings, only when asked for (they make the file much bigger).
- data/<table>.jsonl: every row of every table as stored, one JSON object per line: the complete data, to load into
  another system or back into this one. JSON columns (analysis, voice, lead, answers...) stay JSON text, as stored.
- manifest.json: when it was made, the options, the row count of each table and the SHA-256 of each file.

Never in it: passwords and their hashes, login sessions, tokens (share links, remote agents, MCP), the softphones'
SIP credentials. Any column whose name says token, password, secret or hash is left out, whatever table it is in.

Contacts: with the built-in CRM they are in this database and contacts.xlsx lists them all, with their leads and
notes. With an external CRM (Twenty) they live there: contacts.xlsx then lists the contact as the call desk saved it
with each call it served (the latest snapshot of each contact).

Everything is read in one read-only REPEATABLE READ transaction: all the files show the database at the same moment,
even while the desk keeps working. Tables are read with server-side cursors and written straight into the ZIP, so a
big database doesn't fill the memory.
"""
import hashlib
import io
import json
import re
import shutil
import tempfile
import zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterator
from urllib.parse import quote

from psycopg import sql

from . import db
from .config import settings

FORMAT_VERSION = 1
NAME_RE = re.compile(r"^call-analyzer-backup-\d{4}-\d{2}-\d{2}-\d{6}\.zip$")

# Not business data, and they hold what lets someone in: never exported.
EXCLUDED_TABLES = {
    "sessions": "login sessions",
    "softphones": "softphone SIP credentials",
    "shares": "call share link tokens",
    "report_shares": "report share link tokens",
    "schema_migrations": "the schema version, recorded in manifest.json instead",
}
EXCLUDED_PREFIXES = {"mcp_": "MCP sign-ins and tokens"}
# Any column named like this is left out, in every table (users.password_hash, workers.token_hash...).
SECRET_COLUMN = re.compile(r"token|password|secret|hash", re.IGNORECASE)

# Tables a date range applies to, and the column it is compared on. The others are always exported whole (contacts,
# campaigns, users...). feedback follows its call.
DATE_COLUMNS = {
    "calls": "date_call",
    "op_calls": "created_at",
    "op_inbound": "rang_at",
    "wa_messages": "sent_at",
    "op_pauses": "started_at",
    "op_shifts": "started_at",
    "op_idle_prompts": "prompted_at",
    "op_presence": "day",
    "worker_tasks": "created_at",
    "meta_events": "sent_at",
}

XLSX_CELL_MAX = 32_767  # characters an Excel cell holds
XLSX_MAX_LINKS = 65_000  # Excel allows 65,530 hyperlinks per sheet; past it links are written as text
SALES_SCORES = [("opening", "Opening"), ("discovery", "Discovery"), ("pitch", "Pitch"),
                ("objection_handling", "Objection handling"), ("closing", "Closing"),
                ("tone_and_listening", "Tone & listening")]
SERVICE_SCORES = [("greeting", "Greeting"), ("understanding", "Understanding"), ("solution", "Solution"),
                  ("clarity", "Clarity"), ("empathy_and_tone", "Empathy & tone"), ("resolution", "Resolution")]
DIRECTIONS = {"OUT": "Outbound", "IN": "Inbound", "QUEUE": "Inbound (queue)"}

Progress = Callable[[str], None]


class BackupError(Exception):
    pass


def backups_dir() -> Path:
    return settings.data_dir / "backups"


def new_name(now: datetime | None = None) -> str:
    return f"call-analyzer-backup-{(now or datetime.now()):%Y-%m-%d-%H%M%S}.zip"


def default_app_url() -> str:
    """Where the call links in the spreadsheets point: PUBLIC_URL, else this PC's web interface."""
    return settings.public_url or f"http://localhost:{settings.ui_port}"


# --- Writing the ZIP --------------------------------------------------------------------------------------------------

class _Entry(io.RawIOBase):
    """A file being written into the ZIP: counts and hashes what goes through."""

    def __init__(self, raw):
        self._raw = raw
        self.sha256 = hashlib.sha256()
        self.size = 0

    def writable(self):
        return True

    def write(self, data):
        self._raw.write(data)
        self.sha256.update(data)
        self.size += len(data)
        return len(data)


class _Zip:
    def __init__(self, path: Path):
        self.zf = zipfile.ZipFile(path, "w", allowZip64=True)
        self.files: dict[str, dict] = {}
        self._stamp = datetime.now().timetuple()[:6]

    @contextmanager
    def open(self, name: str, *, compress: bool = True, size: int | None = None) -> Iterator[_Entry]:
        info = zipfile.ZipInfo(name, date_time=self._stamp)
        info.compress_type = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
        if size is not None:
            info.file_size = size
        # Size unknown in advance (tables, spreadsheets): allow it to pass 2 GB.
        with self.zf.open(info, "w", force_zip64=size is None) as raw:
            entry = _Entry(raw)
            yield entry
        self.files[name] = {"bytes": entry.size, "sha256": entry.sha256.hexdigest()}

    def write_text(self, name: str, text: str) -> None:
        with self.open(name) as out:
            out.write(text.encode("utf-8"))

    def write_file(self, name: str, path: Path, *, compress: bool = True) -> None:
        with path.open("rb") as src, self.open(name, compress=compress, size=path.stat().st_size) as out:
            shutil.copyfileobj(src, out, 1024 * 1024)

    def close(self) -> None:
        self.zf.close()


def _safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", str(value)).strip("._") or "unnamed"


# --- Reading the database ---------------------------------------------------------------------------------------------

def _tables(raw) -> dict[str, list[str]]:
    """The app's tables and their columns, in order."""
    tables: dict[str, list[str]] = {}
    for table, column in raw.execute(
            """SELECT table_name, column_name FROM information_schema.columns
               WHERE table_schema = current_schema()
                 AND table_name IN (SELECT table_name FROM information_schema.tables
                                    WHERE table_schema = current_schema() AND table_type = 'BASE TABLE')
               ORDER BY table_name, ordinal_position"""):
        tables.setdefault(table, []).append(column)
    return tables


def _excluded_table(table: str) -> str | None:
    if table in EXCLUDED_TABLES:
        return EXCLUDED_TABLES[table]
    return next((why for prefix, why in EXCLUDED_PREFIXES.items() if table.startswith(prefix)), None)


def _range_sql(column: str, since: str | None, until: str | None) -> tuple[sql.Composable, list]:
    clauses, params = [], []
    if since:
        clauses.append(sql.SQL("{} >= %s").format(sql.Identifier(column)))
        params.append(since)
    if until:
        clauses.append(sql.SQL("{} < %s").format(sql.Identifier(column)))
        params.append(until)
    return (sql.SQL(" AND ").join(clauses) if clauses else sql.SQL("TRUE")), params


def _table_filter(table: str, since: str | None, until: str | None) -> tuple[sql.Composable, list]:
    if not (since or until):
        return sql.SQL("TRUE"), []
    if table == "feedback":
        inner, params = _range_sql("date_call", since, until)
        return sql.SQL("call_id IN (SELECT id FROM calls WHERE {})").format(inner), params
    if table in DATE_COLUMNS:
        return _range_sql(DATE_COLUMNS[table], since, until)
    return sql.SQL("TRUE"), []


class _Reader:
    """Queries inside the backup's snapshot. stream() reads through a server-side cursor, a batch at a time. It is
    declared and fetched here rather than with psycopg's named cursors, which pass the batch size as a parameter: the
    app's connections send ints untyped (db._UntypedIntDumper) and FETCH FORWARD refuses that."""

    def __init__(self, raw, since: str | None, until: str | None):
        self.raw = raw
        self.since, self.until = since, until
        self._n = 0

    def stream(self, query: sql.Composable | str, params: list | tuple = ()) -> Iterator:
        self._n += 1
        name = sql.Identifier(f"call_analyzer_backup_{self._n}")
        query = sql.SQL(query) if isinstance(query, str) else query
        # No parameters: None, so a literal % in the query isn't read as a placeholder.
        self.raw.execute(sql.SQL("DECLARE {} NO SCROLL CURSOR FOR {}").format(name, query), list(params) or None)
        fetch = sql.SQL("FETCH FORWARD 500 FROM {}").format(name)
        try:
            while rows := self.raw.execute(fetch).fetchall():
                yield from rows
        finally:
            self.raw.execute(sql.SQL("CLOSE {}").format(name))

    def all(self, query: str, params: list | tuple = ()) -> list:
        return self.raw.execute(query, list(params) or None).fetchall()

    def where(self, table: str) -> tuple[sql.Composable, list]:
        return _table_filter(table, self.since, self.until)


# --- Formatting -------------------------------------------------------------------------------------------------------

def _json(text) -> dict | list | None:
    if not text:
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def _human(value) -> str:
    text = str(value or "").replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def _lines(items, fmt=str) -> str:
    return "\n".join(f"• {fmt(i)}" for i in items or [] if i)


def _date(value) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=None) if parsed.tzinfo else parsed


def _seconds_between(start, end) -> int | None:
    a, b = _date(start), _date(end)
    return int((b - a).total_seconds()) if a and b and b >= a else None


def _mmss(seconds) -> str:
    seconds = int(seconds or 0)
    return f"{seconds // 60}:{seconds % 60:02d}"


def _answer(question: dict | None, value) -> str:
    if question is None:
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    labels = {o[0]: o[1] for o in question.get("options") or [] if isinstance(o, (list, tuple)) and len(o) >= 2}
    kind = question.get("type")
    if kind == "boolean":
        return "Yes" if value else "No"
    if kind == "multi" and isinstance(value, list):
        return ", ".join(str(labels.get(v, v)) for v in value)
    if kind == "select":
        return str(labels.get(value, value))
    if kind == "number" and isinstance(value, (int, float)):
        return f"{value:g} {question['unit']}" if question.get("unit") else f"{value:g}"
    return str(value)


def _voice_summary(voice: dict | None) -> str:
    """The recording's measured voice (voice.py), one line per track: dominant emotion, angry seconds, speech share."""
    if not voice:
        return ""
    names = {"mixed": "Call", "channel_L": "Left channel", "channel_R": "Right channel"}
    lines = []
    for track in voice.get("tracks") or []:
        s = track.get("summary") or {}
        parts = []
        if s.get("dominant"):
            parts.append(f"mostly {s['dominant']}")
        if s.get("angry_seconds"):
            parts.append(f"{s['angry_seconds']}s angry")
        if s.get("speech_share") is not None:
            parts.append(f"{int(s['speech_share'] * 100)}% speech")
        if parts:
            lines.append(f"{names.get(track.get('label'), track.get('label'))}: {', '.join(parts)}")
    return "\n".join(lines)


# --- Spreadsheets -----------------------------------------------------------------------------------------------------

class _Sheet:
    """A worksheet written a row at a time (XlsxWriter's constant_memory mode). Column kinds: text, long (wrapped,
    cut at Excel's cell limit), int, num, date, link ((url, label) tuple)."""

    def __init__(self, book, formats: dict, name: str, columns: list[tuple[str, str, int]]):
        self.ws = book.add_worksheet(name[:31])
        self.formats = formats
        self.kinds = [kind for _, kind, _ in columns]
        self.row = 1
        self.links = 0
        for col, (header, kind, width) in enumerate(columns):
            self.ws.set_column(col, col, width, formats["wrap"] if kind == "long" else None)
            self.ws.write_string(0, col, header, formats["header"])
        self.ws.freeze_panes(1, 0)
        self.ws.autofilter(0, 0, 0, len(columns) - 1)

    def add(self, values: list) -> None:
        for col, (kind, value) in enumerate(zip(self.kinds, values)):
            if value is None or value == "":
                continue
            if kind == "link":
                url, label = value
                if self.links < XLSX_MAX_LINKS and len(url) < 2000:
                    self.ws.write_url(self.row, col, url, self.formats["link"], string=label)
                    self.links += 1
                else:
                    self.ws.write_string(self.row, col, url)
            elif kind == "date":
                when = _date(value)
                if when:
                    self.ws.write_datetime(self.row, col, when, self.formats["date"])
                else:
                    self.ws.write_string(self.row, col, str(value))
            elif kind in ("int", "num") and isinstance(value, (int, float)) and not isinstance(value, bool):
                self.ws.write_number(self.row, col, value)
            else:
                text = value if isinstance(value, str) else str(value)
                if len(text) > XLSX_CELL_MAX:
                    text = text[:XLSX_CELL_MAX - 30] + "… (cut: see the full text)"
                self.ws.write_string(self.row, col, text)
        self.row += 1


@contextmanager
def _workbook(z: _Zip, name: str, tmp: Path):
    import xlsxwriter

    path = tmp / name
    book = xlsxwriter.Workbook(str(path), {
        "constant_memory": True, "tmpdir": str(tmp),
        # Phone numbers, ids and text stay as typed: never turned into numbers, links or formulas.
        "strings_to_numbers": False, "strings_to_formulas": False, "strings_to_urls": False,
    })
    formats = {
        "header": book.add_format({"bold": True, "bg_color": "#F5F5F5", "bottom": 1}),
        "date": book.add_format({"num_format": "yyyy-mm-dd hh:mm"}),
        "link": book.add_format({"font_color": "#0D9488", "underline": 1}),
        "wrap": book.add_format({"text_wrap": True, "valign": "top"}),
    }

    def sheet(title: str, columns: list[tuple[str, str, int]]) -> _Sheet:
        return _Sheet(book, formats, title, columns)

    yield sheet
    book.close()
    z.write_file(name, path)
    path.unlink()


# --- The backup -------------------------------------------------------------------------------------------------------

class _Backup:
    def __init__(self, conn: db.Connection, z: _Zip, tmp: Path, *, include_audio: bool, since: str | None,
                 until: str | None, app_url: str, progress: Progress):
        self.conn = conn
        self.z = z
        self.tmp = tmp
        self.include_audio = include_audio
        self.since, self.until = since, until
        self.app_url = app_url.rstrip("/")
        self.progress = progress
        self.r = _Reader(conn.raw, since, until)
        self.rows: dict[str, int] = {}
        self.dropped_columns: dict[str, list[str]] = {}
        self.excluded: dict[str, str] = {}
        self.audio_files = 0
        self.missing_audio = 0
        self.transcripts = 0
        self.reports = 0

    def call_link(self, call_id) -> tuple[str, str] | None:
        # Not /#calls/<id>: Excel drops what follows "#" (server.call_link redirects there).
        return (f"{self.app_url}/calls/{quote(str(call_id), safe='')}", "Open") if call_id else None

    # Lookups shared by the spreadsheets.
    def load_lookups(self) -> None:
        r = self.r
        self.names = {u: n or u for u, n in r.all("SELECT username, display_name FROM users")}
        by_ext: dict[str, list[str]] = {}
        for username, agent in r.all("SELECT username, agent FROM user_agents ORDER BY username"):
            by_ext.setdefault(agent, []).append(self.names.get(username, username))
        self.agent_names = {ext: ", ".join(names) for ext, names in by_ext.items()}
        self.stage_labels = {v: label for v, label in r.all("SELECT value, label FROM crm_stages")}
        self.campaigns: dict[int, dict] = {}
        self.default_campaign = None
        for row in r.all("SELECT id, name, kind, active, position, questions, outcomes FROM op_campaigns "
                         "ORDER BY (kind = 'outbound') DESC, active DESC, position, id"):
            self.campaigns[row["id"]] = {
                "name": row["name"],
                "questions": {q.get("key"): q for q in _json(row["questions"]) or [] if isinstance(q, dict)},
                "outcomes": {o.get("value"): o.get("label") for o in _json(row["outcomes"]) or []
                             if isinstance(o, dict)},
            }
            if self.default_campaign is None and row["kind"] == "outbound":
                self.default_campaign = row["id"]
        where, params = r.where("feedback")
        self.feedback: dict[str, list] = {}
        for call_id, score, body, author in r.stream(
                sql.SQL("SELECT call_id, score, body, author FROM feedback WHERE {} ORDER BY created_at, id")
                .format(where), params):
            self.feedback.setdefault(call_id, []).append((score, body, self.names.get(author, author)))
        self.desk_by_call: dict[str, tuple] = {}
        for call_id, outcome, campaign_id, lead in r.stream(
                "SELECT call_id, outcome, campaign_id, lead FROM op_calls WHERE call_id IS NOT NULL"):
            contact = ((_json(lead) or {}).get("contact") or {}).get("name")
            campaign = self.campaign(campaign_id)
            self.desk_by_call[call_id] = (campaign["outcomes"].get(outcome, outcome) if outcome else None,
                                          campaign["name"], contact)

    def campaign(self, campaign_id) -> dict:
        return (self.campaigns.get(campaign_id) or self.campaigns.get(self.default_campaign)
                or {"name": "", "questions": {}, "outcomes": {}})

    # data/<table>.jsonl
    def write_tables(self) -> None:
        tables = _tables(self.conn.raw)
        for table in sorted(tables):
            if why := _excluded_table(table):
                self.excluded[table] = why
                continue
            columns = [c for c in tables[table] if not SECRET_COLUMN.search(c)]
            if dropped := [c for c in tables[table] if SECRET_COLUMN.search(c)]:
                self.dropped_columns[table] = dropped
            self.progress(f"Exporting {table}")
            where, params = self.r.where(table)
            query = sql.SQL("SELECT {} FROM {} WHERE {}").format(
                sql.SQL(", ").join(map(sql.Identifier, columns)), sql.Identifier(table), where)
            count = 0
            with self.z.open(f"data/{table}.jsonl") as out:
                buffer = []
                for row in self.r.stream(query, params):
                    buffer.append(json.dumps(dict(zip(columns, row)), ensure_ascii=False, default=str))
                    count += 1
                    if len(buffer) >= 500:
                        out.write(("\n".join(buffer) + "\n").encode("utf-8"))
                        buffer.clear()
                if buffer:
                    out.write(("\n".join(buffer) + "\n").encode("utf-8"))
            self.rows[table] = count

    # calls.xlsx, transcripts/, audio/
    def write_calls(self) -> None:
        self.progress("Writing calls.xlsx and the transcripts")
        columns = [
            ("Call ID", "text", 14), ("Link", "link", 8), ("Date", "date", 17), ("Direction", "text", 11),
            ("Agent ext.", "text", 9), ("Agent", "text", 18), ("Customer", "text", 16),
            ("Duration (s)", "int", 10), ("Duration", "text", 8),
            ("Kind", "text", 9), ("Category", "text", 16), ("Outcome", "text", 20), ("Overall score", "int", 9),
            *[(name, "int", 9) for _, name in SALES_SCORES], *[(name, "int", 9) for _, name in SERVICE_SCORES],
            ("Customer interest", "text", 10), ("Customer sentiment", "text", 11),
            ("Summary", "long", 60), ("Top coaching tip", "long", 45), ("Follow-up action", "long", 40),
            ("Strengths", "long", 45), ("Mistakes", "long", 60), ("Objections", "long", 60),
            ("Missed opportunities", "long", 45),
            ("Voice tone score", "int", 9), ("Agent tone", "text", 16), ("Customer tone", "text", 16),
            ("Voice tone evidence", "long", 45), ("Voice tone tip", "long", 40), ("Measured voice", "long", 30),
            ("People's rating (avg)", "num", 10), ("People's notes", "long", 45),
            ("Desk outcome", "text", 18), ("Desk campaign", "text", 16), ("Desk contact", "text", 18),
            ("Transcribed at", "date", 17), ("Transcribed by", "text", 14),
            ("Analyzed at", "date", 17), ("Analyzed by", "text", 14),
            ("Transcript file", "text", 26), ("Recording file", "text", 26), ("Error", "text", 20),
            ("Transcript", "long", 80),
        ]
        where, params = self.r.where("calls")
        query = sql.SQL("""SELECT id, type, agent, customer, date_call, duration, filename, audio_path, transcript,
                                  transcribed_at, transcribed_by, analysis, analyzed_at, analyzed_by, voice, error
                           FROM calls WHERE {} ORDER BY date_call DESC NULLS LAST, id""").format(where)
        with _workbook(self.z, "calls.xlsx", self.tmp) as sheet:
            ws = sheet("Calls", columns)
            for row in self.r.stream(query, params):
                ws.add(self._call_row(row))

    def _call_row(self, row) -> list:
        a = _json(row["analysis"]) or {}
        kind = a.get("call_kind") or (("sales" if a.get("is_sales_conversation") else "other") if a else None)
        rated = kind in ("sales", "service")
        scores = a.get("scores") or {}
        tone = a.get("voice") or {}
        notes = self.feedback.get(row["id"], [])
        rated_by_people = [s for s, _, _ in notes if isinstance(s, (int, float))]
        desk = self.desk_by_call.get(row["id"], (None, None, None))

        transcript_file = None
        if row["transcript"]:
            transcript_file = f"transcripts/{_safe_name(row['id'])}.txt"
            header = (f"Call {row['id']} · {row['date_call'] or ''} · {DIRECTIONS.get(row['type'], row['type'] or '')}"
                      f" · agent {row['agent'] or ''} · customer {row['customer'] or ''} · {_mmss(row['duration'])}")
            self.z.write_text(transcript_file, f"{header}\n\n{row['transcript']}\n")
            self.transcripts += 1

        recording_file = None
        if self.include_audio and row["audio_path"]:
            path = Path(row["audio_path"])
            if path.is_file():
                recording_file = f"audio/{_safe_name(row['id'])}_{_safe_name(path.name)}"
                self.z.write_file(recording_file, path, compress=False)  # mp3: already compressed
                self.audio_files += 1
            else:
                self.missing_audio += 1

        return [
            row["id"], self.call_link(row["id"]), row["date_call"], DIRECTIONS.get(row["type"], row["type"]),
            row["agent"], self.agent_names.get(row["agent"]), row["customer"],
            row["duration"], _mmss(row["duration"]) if row["duration"] is not None else None,
            _human(kind) if kind else None,
            _human(a.get("call_category") or a.get("issue_category")),
            _human(a.get("outcome") or a.get("resolution_status")),
            a.get("overall_score") if rated else None,
            *[scores.get(key) if kind == "sales" else None for key, _ in SALES_SCORES],
            *[scores.get(key) if kind == "service" else None for key, _ in SERVICE_SCORES],
            _human(a.get("customer_interest")), _human(a.get("customer_sentiment")),
            a.get("summary"), a.get("top_coaching_tip"), a.get("follow_up_action"),
            _lines(a.get("strengths")),
            _lines(a.get("mistakes"), lambda m: f"Said: {m.get('quote', '')}\n  Why it hurt: {m.get('problem', '')}"
                                                f"\n  Say instead: {m.get('better_version', '')}"),
            _lines(a.get("objections"), lambda o: f"{o.get('objection', '')}\n  Handled: {o.get('how_handled', '')}"
                                                  f"\n  Better: {o.get('better_answer', '')}"),
            _lines(a.get("missed_opportunities")),
            tone.get("score"), _human(tone.get("agent_tone")), _human(tone.get("customer_tone")),
            tone.get("evidence"), tone.get("coaching_tip"), _voice_summary(_json(row["voice"])),
            round(sum(rated_by_people) / len(rated_by_people), 1) if rated_by_people else None,
            "\n".join(f"{who}" + (f" ({score}/10)" if score is not None else "") + f": {body}"
                      for score, body, who in notes),
            *desk,
            row["transcribed_at"], row["transcribed_by"], row["analyzed_at"], row["analyzed_by"],
            transcript_file, recording_file, row["error"], row["transcript"],
        ]

    # contacts.xlsx
    def write_contacts(self, local_crm: bool) -> None:
        self.progress("Writing contacts.xlsx")
        with _workbook(self.z, "contacts.xlsx", self.tmp) as sheet:
            if local_crm:
                self._internal_contacts(sheet)
            else:
                self._snapshot_contacts(sheet)

    def _internal_contacts(self, sheet) -> None:
        r = self.r
        fields = r.all("SELECT key, label FROM crm_fields ORDER BY position, key")
        phones: dict[str, list[str]] = {}
        for person_id, number in r.stream("SELECT person_id, number FROM crm_phones ORDER BY person_id, position"):
            phones.setdefault(person_id, []).append(number)
        leads: dict[str, list] = {}
        for person_id, stage, updated in r.stream(
                "SELECT person_id, stage, updated_at FROM crm_opportunities WHERE person_id IS NOT NULL "
                "ORDER BY updated_at"):
            leads.setdefault(person_id, []).append(stage)
        names: dict[str, str] = {}

        ws = sheet("Contacts", [
            ("Contact ID", "text", 12), ("Name", "text", 24), ("Phones", "text", 18), ("Email", "text", 22),
            ("Job title", "text", 16), ("City", "text", 14), ("Company", "text", 18), ("Source", "text", 10),
            ("Leads", "int", 7), ("Latest stage", "text", 14), ("Created", "date", 17), ("Updated", "date", 17),
            ("Last contact", "date", 17), *[(label, "text", 16) for _, label in fields]])
        for row in r.stream("SELECT * FROM crm_people ORDER BY created_at, id"):
            names[row["id"]] = row["name"]
            custom = _json(row["fields"]) or {}
            stages = leads.get(row["id"], [])
            ws.add([row["id"], row["name"], ", ".join(phones.get(row["id"], [])), row["email"], row["job_title"],
                    row["city"], row["company"], row["source"], len(stages),
                    self.stage_labels.get(stages[-1], stages[-1]) if stages else None,
                    row["created_at"], row["updated_at"], row["last_contact_at"],
                    *[_answer(None, custom[key]) if key in custom and custom[key] is not None else None
                      for key, _ in fields]])

        desk: dict[str, list] = {}
        for opportunity_id, outcome, campaign_id in r.stream(
                "SELECT opportunity_id, outcome, campaign_id FROM op_calls WHERE status = 'done' ORDER BY created_at"):
            desk.setdefault(opportunity_id, []).append(self.campaign(campaign_id)["outcomes"].get(outcome, outcome))
        ws = sheet("Leads", [
            ("Lead ID", "text", 12), ("Lead", "text", 24), ("Contact", "text", 22), ("Phone", "text", 16),
            ("Stage", "text", 14), ("Amount", "num", 10), ("Currency", "text", 8), ("Close date", "date", 12),
            ("Owner", "text", 16), ("Desk calls", "int", 8), ("Last desk outcome", "text", 18),
            ("Created", "date", 17), ("Updated", "date", 17)])
        for row in r.stream("SELECT * FROM crm_opportunities ORDER BY created_at, id"):
            calls = desk.get(row["id"], [])
            ws.add([row["id"], row["name"], names.get(row["person_id"]),
                    (phones.get(row["person_id"]) or [None])[0], self.stage_labels.get(row["stage"], row["stage"]),
                    row["amount"], row["currency"], row["close_date"], self.names.get(row["owner"], row["owner"]),
                    len(calls), calls[-1] if calls else None, row["created_at"], row["updated_at"]])

        ws = sheet("Notes", [("Date", "date", 17), ("Contact", "text", 22), ("Lead", "text", 22),
                             ("Title", "text", 28), ("Note", "long", 80), ("Author", "text", 16)])
        lead_names = {i: n for i, n in r.all("SELECT id, name FROM crm_opportunities")}
        for row in r.stream("SELECT * FROM crm_notes ORDER BY created_at, id"):
            ws.add([row["created_at"], names.get(row["person_id"]), lead_names.get(row["opportunity_id"]),
                    row["title"], row["body"], self.names.get(row["author"], row["author"])])

    def _snapshot_contacts(self, sheet) -> None:
        """External CRM: each contact as the desk last saved it, from the leads it served (op_calls.lead)."""
        latest: dict[str, dict] = {}
        for row in self.r.stream("SELECT opportunity_id, person_id, lead, outcome, status, campaign_id, created_at "
                                 "FROM op_calls WHERE lead IS NOT NULL AND opportunity_id NOT LIKE 'test:%' "
                                 "ORDER BY created_at, id"):
            lead = _json(row["lead"]) or {}
            contact = lead.get("contact") or {}
            key = contact.get("id") or row["person_id"] or f"lead:{row['opportunity_id']}"
            item = latest.setdefault(key, {"calls": 0, "outcome": None})
            item.update(lead=lead, contact=contact, at=row["created_at"])
            if row["status"] == "done":
                item["calls"] += 1
                if row["outcome"]:
                    item["outcome"] = self.campaign(row["campaign_id"])["outcomes"].get(row["outcome"], row["outcome"])
        ws = sheet("Contacts (CRM snapshot)", [
            ("Contact ID", "text", 14), ("Name", "text", 24), ("Phones", "text", 18), ("Email", "text", 22),
            ("Job title", "text", 16), ("City", "text", 14), ("Company", "text", 18),
            ("Lead ID", "text", 14), ("Lead", "text", 24), ("Stage", "text", 14), ("Owner", "text", 16),
            ("Desk calls", "int", 8), ("Last desk outcome", "text", 18), ("Snapshot taken", "date", 17),
            ("In the CRM", "link", 10)])
        for key, item in latest.items():
            lead, contact = item["lead"], item["contact"]
            url = contact.get("url") or lead.get("url")
            ws.add([contact.get("id"), contact.get("name"), ", ".join(contact.get("phones") or []),
                    contact.get("email"), contact.get("job_title"), contact.get("city"),
                    contact.get("company") or lead.get("company"), lead.get("id"), lead.get("name"),
                    self.stage_labels.get(lead.get("stage"), lead.get("stage")), lead.get("owner"),
                    item["calls"], item["outcome"], item["at"], (url, "Open") if url else None])
        self.rows["contacts_snapshot"] = len(latest)

    # desk_calls.xlsx
    def write_desk(self) -> None:
        self.progress("Writing desk_calls.xlsx")
        with _workbook(self.z, "desk_calls.xlsx", self.tmp) as sheet:
            ws = sheet("Desk calls", [
                ("ID", "int", 8), ("Created", "date", 17), ("Agent", "text", 16), ("Campaign", "text", 16),
                ("Source", "text", 9), ("Status", "text", 10), ("Contact", "text", 22), ("Phone", "text", 16),
                ("Lead", "text", 22), ("Outcome", "text", 18), ("Note", "long", 45), ("Answers", "long", 45),
                ("Stage before", "text", 13), ("Stage after", "text", 13), ("Call started", "date", 17),
                ("Call ended", "date", 17), ("Talk time (s)", "int", 9), ("Callback due", "date", 17),
                ("Callback for", "text", 14), ("Callback note", "long", 30), ("Recording", "text", 14),
                ("Recording link", "link", 9), ("CRM error", "text", 20)])
            where, params = self.r.where("op_calls")
            for row in self.r.stream(sql.SQL("SELECT * FROM op_calls WHERE {} ORDER BY created_at, id")
                                     .format(where), params):
                lead = _json(row["lead"]) or {}
                campaign = self.campaign(row["campaign_id"])
                answers = _json(row["answers"]) or {}
                answer_text = "\n".join(
                    f"{(campaign['questions'].get(key) or {}).get('label', key)}: "
                    f"{_answer(campaign['questions'].get(key), value)}"
                    for key, value in (answers.items() if isinstance(answers, dict) else []))
                ws.add([row["id"], row["created_at"], self.names.get(row["agent"], row["agent"]), campaign["name"],
                        row["source"], row["status"], (lead.get("contact") or {}).get("name"), row["phone"],
                        lead.get("name"), campaign["outcomes"].get(row["outcome"], row["outcome"]), row["note"],
                        answer_text, self.stage_labels.get(row["stage_before"], row["stage_before"]),
                        self.stage_labels.get(row["stage_after"], row["stage_after"]),
                        row["call_started_at"], row["call_ended_at"],
                        _seconds_between(row["call_started_at"], row["call_ended_at"]),
                        row["due_at"], self.names.get(row["assign_to"], row["assign_to"]), row["callback_note"],
                        row["call_id"], self.call_link(row["call_id"]), row["crm_error"]])

            ws = sheet("Incoming calls", [
                ("ID", "int", 8), ("Rang at", "date", 17), ("Agent", "text", 16), ("Number", "text", 16),
                ("Caller name", "text", 18), ("Result", "text", 10), ("Answered at", "date", 17),
                ("Ended at", "date", 17), ("Resolution", "text", 13), ("Resolved at", "date", 17),
                ("Resolved by", "text", 16)])
            where, params = self.r.where("op_inbound")
            for row in self.r.stream(sql.SQL("SELECT * FROM op_inbound WHERE {} ORDER BY rang_at, id")
                                     .format(where), params):
                ws.add([row["id"], row["rang_at"], self.names.get(row["agent"], row["agent"]), row["number"],
                        row["caller_name"], row["result"], row["answered_at"], row["ended_at"], row["resolution"],
                        row["resolved_at"], self.names.get(row["resolved_by"], row["resolved_by"])])

            ws = sheet("WhatsApp", [
                ("Sent at", "date", 17), ("Desk call", "int", 9), ("Message", "text", 20), ("Template", "text", 20),
                ("To", "text", 16), ("Status", "text", 8), ("Error", "text", 30), ("Sent by", "text", 16)])
            where, params = self.r.where("wa_messages")
            for row in self.r.stream(sql.SQL("SELECT * FROM wa_messages WHERE {} ORDER BY sent_at, id")
                                     .format(where), params):
                ws.add([row["sent_at"], row["op_id"], row["label"], row["template"], row["to_number"], row["status"],
                        row["error"], self.names.get(row["sent_by"], row["sent_by"])])

    # feedback.xlsx
    def write_feedback(self) -> None:
        self.progress("Writing feedback.xlsx")
        where, params = self.r.where("feedback")
        query = sql.SQL("""SELECT f.*, c.date_call, c.agent AS call_agent, c.customer FROM feedback f
                           LEFT JOIN calls c ON c.id = f.call_id WHERE {} ORDER BY f.created_at, f.id""").format(where)
        with _workbook(self.z, "feedback.xlsx", self.tmp) as sheet:
            ws = sheet("Feedback", [
                ("ID", "int", 7), ("Call ID", "text", 14), ("Call link", "link", 9), ("Call date", "date", 17),
                ("Agent ext.", "text", 9), ("Agent", "text", 18), ("Customer", "text", 16), ("Rated by", "text", 16),
                ("Rating", "int", 7), ("Note", "long", 70), ("Written", "date", 17), ("Changed", "date", 17)])
            for row in self.r.stream(query, params):
                ws.add([row["id"], row["call_id"], self.call_link(row["call_id"]), row["date_call"],
                        row["call_agent"], self.agent_names.get(row["call_agent"]), row["customer"],
                        self.names.get(row["author"], row["author"]), row["score"], row["body"], row["created_at"],
                        row["updated_at"]])

    # coaching-reports/
    def write_reports(self) -> None:
        folder = settings.reports_dir
        if not folder.is_dir():
            return
        self.progress("Adding the coaching reports")
        for path in sorted(folder.rglob("*.md")):  # always all of them: a report covers many calls
            self.z.write_file(f"coaching-reports/{path.relative_to(folder).as_posix()}", path)
            self.reports += 1


def _readme(manifest: dict) -> str:
    rows = manifest["tables"]
    period = manifest["options"]["period"]
    contacts = ("All the contacts of the built-in CRM, with their leads (Leads sheet) and notes (Notes sheet)."
                if manifest["crm"]["contacts"] == "internal" else
                f"Your contacts live in your CRM ({manifest['crm']['provider']}), not in this app's database. This "
                "sheet lists each contact as the call desk saved it the last time it served them (a snapshot); the "
                "CRM link opens the contact there.")
    return f"""Call Analyzer backup
Made {manifest['created_at']}{f" · calls from {period}" if period else ""}

calls.xlsx        One row per call ({rows.get('calls', 0)}): date, agent, customer, duration, outcome, overall score and
                  each sub-score, customer interest and sentiment, summary, coaching tip, mistakes, objections, voice
                  tone, the ratings people gave, the call desk outcome, and the transcript. "Link" opens the call in
                  the app (log in first).
contacts.xlsx     {contacts}
desk_calls.xlsx   The call desk: each contact served, its outcome, note, answers and stage change, callbacks;
                  incoming calls; WhatsApp messages sent.
feedback.xlsx     The notes and ratings people wrote on calls ({rows.get('feedback', 0)}).
transcripts/      One text file per transcribed call ({manifest['files_summary']['transcripts']}).
coaching-reports/ The team and agent coaching reports (Markdown) ({manifest['files_summary']['coaching_reports']}).
audio/            {"The recordings (" + str(manifest['files_summary']['recordings']) + ")."
                   if manifest['options']['include_audio'] else "Not included: recordings were not asked for."}
data/             The complete data: every row of every table, one JSON object per line (table.jsonl). JSON
                  columns (calls.analysis, calls.voice, op_calls.lead, op_calls.answers...) are kept as the JSON
                  text they are stored as. Use these to load the data into another system or back into the app.
manifest.json     Row counts, options, and the SHA-256 of every file, to check the backup is complete.

Left out on purpose: passwords and password hashes, login sessions, share link and access tokens, remote agent
tokens, softphone SIP credentials.

Excel times are local time, as the app stores them. Spreadsheet cells hold at most 32,767 characters: a longer
transcript is cut there; the files in transcripts/ always have it whole.
"""


def check_period(since: str | None, until: str | None) -> None:
    for value in (since, until):
        if value:
            try:
                datetime.strptime(value, "%Y-%m-%d")
            except ValueError:
                raise BackupError(f"Not a date (YYYY-MM-DD): {value}") from None
    if since and until and until <= since:
        raise BackupError("The end of the period must be after its start")


def create(path: Path, *, include_audio: bool = False, since: str | None = None, until: str | None = None,
           app_url: str | None = None, progress: Progress | None = None) -> dict:
    """Write a backup ZIP to `path`. `since` (inclusive) and `until` (exclusive) are dates (YYYY-MM-DD) that limit the
    calls, desk activity and what follows them; contacts, campaigns and users are always whole. Returns the
    manifest."""
    progress = progress or (lambda message: None)
    check_period(since, until)
    local_crm = _crm_is_local()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = db.connect()
    z = _Zip(path)
    try:
        with tempfile.TemporaryDirectory(dir=path.parent, prefix=".backup-tmp-") as tmp:
            conn.raw.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
            try:
                if local_crm is None:  # the CRM adapter couldn't be loaded: go by what the database holds
                    local_crm = bool(conn.raw.execute("SELECT EXISTS (SELECT 1 FROM crm_people)").fetchone()[0])
                b = _Backup(conn, z, Path(tmp), include_audio=include_audio, since=since, until=until,
                            app_url=app_url or default_app_url(), progress=progress)
                progress("Reading the database")
                b.load_lookups()
                b.write_calls()
                b.write_contacts(local_crm)
                b.write_desk()
                b.write_feedback()
                b.write_tables()
                schema = [v for (v,) in conn.raw.execute("SELECT version FROM schema_migrations ORDER BY version")]
            finally:
                conn.raw.execute("ROLLBACK")
            b.write_reports()
        until_shown = (datetime.strptime(until, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d") if until else ""
        manifest = {
            "format": "call-analyzer-backup", "format_version": FORMAT_VERSION,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "schema_migrations": schema,
            "options": {"include_audio": include_audio, "since": since, "until": until,
                        "period": f"{since or 'the start'} to {until_shown or 'today'}" if since or until else ""},
            "crm": {"provider": _crm_provider(), "contacts": "internal" if local_crm else "snapshot"},
            "tables": b.rows,
            "excluded_tables": b.excluded,
            "excluded_columns": b.dropped_columns,
            "files_summary": {"transcripts": b.transcripts, "recordings": b.audio_files,
                              "recordings_missing": b.missing_audio, "coaching_reports": b.reports},
        }
        z.write_text("README.txt", _readme(manifest))
        manifest["files"] = dict(sorted(z.files.items()))
        z.write_text("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        progress("Done")
        return manifest
    finally:
        z.close()
        conn.close()


def _crm_is_local() -> bool | None:
    try:
        from . import crm
        return bool(crm.adapter().local)
    except Exception:
        return None


def _crm_provider() -> str:
    try:
        from . import crm
        adapter = crm.adapter()
        return adapter.label or adapter.name
    except Exception:
        return "unknown"


def read_manifest(path: Path) -> dict | None:
    try:
        with zipfile.ZipFile(path) as zf:
            return json.loads(zf.read("manifest.json"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return None
