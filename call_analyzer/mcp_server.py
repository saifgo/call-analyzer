"""MCP server: lets AI apps (Claude Code / Desktop / claude.ai, ChatGPT, Cursor, VS Code, n8n...) read the calls, their
transcripts, the AI's analyses and scores, the human feedback, the coaching reports and the call desk KPIs, to analyze
them in the user's own AI session.

Read-only by design: there is no tool that calls anyone, changes a call or starts a job, and the call data is read in
read-only database transactions. Two ways in:

- stdio, for an app on this machine:  python -m call_analyzer mcp
- HTTP at /mcp on the web interface (local or hosted), signed in with OAuth or an API token (see mcp_auth.py).
"""
import functools
import json
import logging
import re
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Any, Literal

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field

from . import db, queries
from .analyze import kind_of
from .config import settings

log = logging.getLogger("call_analyzer.mcp")

MAX_LIMIT = 100
TRANSCRIPT_CHARS = 20000

INSTRUCTIONS = """\
Call Analyzer: the recorded phone calls of a sales and customer service team, transcribed and rated by an AI.
Read-only: you can read and analyze everything, but nothing here changes data or calls anyone.

What a call has: id, date_call (local time, "YYYY-MM-DD HH:MM:SS"), agent (the agent's phone extension), customer
(phone number), duration (seconds), type (IN/OUT), kind and an AI analysis.
- kind "sales": scored 1-10 overall and on opening, discovery, pitch, objection_handling, closing, tone_and_listening;
  outcome is sale, appointment_or_next_step (both count as wins), callback_requested, not_interested, no_decision.
- kind "service": scored 1-10 overall and on greeting, understanding, solution, clarity, empathy_and_tone, resolution;
  outcome (resolution) is resolved, escalated, pending_customer, unresolved.
- kind "other": voicemail, no answer, wrong number, internal: never scored, left out of averages.
Analyses also list strengths, mistakes (quote, problem, better_version), objections, missed opportunities, the top
coaching tip and, when the audio was measured, the agent's voice tone. Human reviewers' feedback and scores outweigh
the AI's when they disagree. Transcripts are mostly Tunisian Derja, French and Arabic.

Dates: since is inclusive, until is exclusive, both "YYYY-MM-DD" (or with a time). Start with get_stats for the
picture, then list_calls / get_agent_profile / score_trends / collect_findings to dig in, and get_call or
get_transcript for the details of one call. get_business_context is the company's own description of its offer and
of a good call, which the AI judged the calls against. Results are paged: follow next_offset rather than asking for
everything at once.
"""

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

SALES_SCORES = ["opening", "discovery", "pitch", "objection_handling", "closing", "tone_and_listening"]
SERVICE_SCORES = ["greeting", "understanding", "solution", "clarity", "empathy_and_tone", "resolution"]
WINS = {"sale", "appointment_or_next_step"}

Since = Annotated[str, Field(description='Only calls on/after this date, "YYYY-MM-DD" (empty: no limit)')]
Until = Annotated[str, Field(description='Only calls before this date (exclusive), "YYYY-MM-DD" (empty: no limit)')]
Agent = Annotated[str, Field(description="Agent extension(s), comma separated, e.g. 102 (empty: all agents)")]
Kind = Literal["sales", "service", "other", ""]


# --- Helpers ---------------------------------------------------------------------------------------------------------

@contextmanager
def _read():
    """A connection whose transaction is read-only: PostgreSQL refuses any write made through it."""
    conn = db.connect()
    conn.raw.execute("BEGIN TRANSACTION READ ONLY")
    try:
        yield conn
    finally:
        conn.rollback()
        conn.close()


def _who() -> str:
    token = get_access_token()
    return (token.subject or token.client_id) if token else "local"


def _logged(fn):
    """Refuse while AI access is turned off in Settings, and log each tool call with who made it (the account an HTTP
    app signed in as, "local" over stdio)."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        from . import mcp_auth
        if not mcp_auth.is_enabled():
            raise ToolError(mcp_auth.OFF_MESSAGE)
        log.info("mcp %s by %s %s", fn.__name__, _who(), {k: v for k, v in kwargs.items() if v not in ("", None)})
        return fn(*args, **kwargs)
    return wrapper


def _limit(value: int, default: int = 25) -> int:
    return max(1, min(int(value or default), MAX_LIMIT))


def _page(total: int, offset: int, count: int) -> int | None:
    return offset + count if offset + count < total else None


def _analysis(row) -> dict | None:
    return json.loads(row["analysis"]) if row["analysis"] else None


def _score_keys(kind: str) -> list[str]:
    return SERVICE_SCORES if kind == "service" else SALES_SCORES


def _avg(values) -> float | None:
    values = [v for v in values if isinstance(v, (int, float))]
    return round(sum(values) / len(values), 1) if values else None


def _date_filter(since: str, until: str, agent: str = "", kind: str = "") -> tuple[str, list]:
    return queries.call_filters(None, since=since, until=until, agent=agent, kind=kind)


def _rated(conn, since: str, until: str, agent: str = "", kind: str = "", outcome: str = "") -> list:
    """The analyzed calls in range, oldest first."""
    where, args = queries.call_filters(None, since=since, until=until, agent=agent, kind=kind, outcome=outcome,
                                       status="analyzed")
    return conn.execute(f"SELECT id, agent, date_call, duration, analysis FROM calls WHERE {where} "
                        "ORDER BY date_call", args).fetchall()


def _compact(item: dict, analysis: dict | None) -> dict:
    keep = {k: item[k] for k in ("id", "date_call", "agent", "customer", "type", "duration", "status", "kind",
                                 "score", "outcome", "interest", "human_score") if item.get(k) is not None}
    if analysis and analysis.get("summary"):
        keep["summary"] = analysis["summary"]
    if item.get("error"):
        keep["error"] = item["error"]
    return keep


def _report_names() -> list[str]:
    if not settings.reports_dir.exists():
        return []
    files = sorted(settings.reports_dir.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [p.name for p in files]


def _business() -> str:
    path = settings.business_context_path
    return path.read_text(encoding="utf-8") if path.exists() else ""


# --- Tools -----------------------------------------------------------------------------------------------------------

def get_stats(since: Since = "", until: Until = "") -> dict[str, Any]:
    """The big picture: how many calls were recorded, transcribed and analyzed, and per agent (extension and name):
    calls, minutes, average sales and service scores and wins; plus the outcome counts and the dates of the first and
    latest call. Start here."""
    with _read() as conn:
        found = queries.stats(conn, None, since, until)
        first, last = conn.execute("SELECT MIN(date_call), MAX(date_call) FROM calls").fetchone()
    found["first_call"], found["last_call"] = first, last
    return found


def list_calls(
    since: Since = "", until: Until = "", agent: Agent = "", kind: Kind = "",
    outcome: Annotated[str, Field(description="Outcome(s), comma separated, e.g. sale,not_interested or resolved")] = "",
    status: Annotated[str, Field(description="Pipeline status(es): new, downloaded, transcribed, analyzed, stale, "
                                             "skipped, error")] = "",
    min_duration: Annotated[int, Field(description="Only calls at least this many seconds long")] = 0,
    min_score: Annotated[float | None, Field(description="Only calls the AI scored at least this (1-10)")] = None,
    max_score: Annotated[float | None, Field(description="Only calls the AI scored at most this (1-10)")] = None,
    search: Annotated[str, Field(description="Text found in the transcript, the customer number or the call id")] = "",
    sort: Annotated[Literal["-date", "date", "-score", "score", "-duration", "duration", "-human", "agent"],
                    Field(description="Order; a leading - is descending")] = "-date",
    limit: Annotated[int, Field(description="Calls per page, at most 100")] = 25,
    offset: int = 0,
) -> dict[str, Any]:
    """Find calls: one line each with date, agent, customer, duration, kind, AI score, outcome, human review score and
    the AI's 2-4 sentence summary. Use get_call for the full analysis of one."""
    limit = _limit(limit)
    with _read() as conn:
        page = queries.list_calls(conn, None, agent=agent, status=status, outcome=outcome, kind=kind, q=search,
                                  since=since, until=until, min_duration=min_duration, min_score=min_score,
                                  max_score=max_score, sort=sort, limit=limit, offset=offset)
        ids = [c["id"] for c in page["calls"]]
        analyses = {r["id"]: _analysis(r) for r in conn.execute(
            f"SELECT id, analysis FROM calls WHERE id IN ({','.join('?' * len(ids))})", ids)} if ids else {}
    calls = [_compact(c, analyses.get(c["id"])) for c in page["calls"]]
    return {"total": page["total"], "offset": offset, "next_offset": _page(page["total"], offset, len(calls)),
            "calls": calls}


def get_call(
    call_id: Annotated[str, Field(description="The call id, from list_calls")],
    include_transcript: Annotated[bool, Field(description="Also return the transcript (first 20000 characters; "
                                                          "get_transcript pages through longer ones)")] = False,
    include_voice_measurements: Annotated[bool, Field(description="Also return the raw audio measurements (emotion, "
                                                                  "loudness, pitch per stretch); large")] = False,
) -> dict[str, Any]:
    """Everything about one call: its details, the AI's full analysis (scores, strengths, mistakes with better
    wording, objections, missed opportunities, coaching tip, voice tone), the human reviewers' feedback and, when it
    was made from the call desk, the desk outcome, campaign and note."""
    from . import desk_stats
    with _read() as conn:
        row = conn.execute(f"SELECT *, {queries.SKIPPED_COL} FROM calls WHERE id = ?", (call_id,)).fetchone()
        if not row:
            raise ToolError(f"No call with id {call_id!r}")
        found = {k: v for k, v in queries.summary(row).items() if v is not None and k != "updated_at"}
        found.update(transcribed_at=row["transcribed_at"], transcribed_by=row["transcribed_by"],
                     analyzed_at=row["analyzed_at"], analyzed_by=row["analyzed_by"], analysis=_analysis(row),
                     feedback=[{k: f[k] for k in ("author_name", "body", "score", "created_at")}
                               for f in queries.call_feedback(conn, call_id)],
                     desk=desk_stats.desk_call_for_recording(conn, call_id))
    if include_transcript and row["transcript"] is not None:
        text = row["transcript"]
        found["transcript"] = text[:TRANSCRIPT_CHARS]
        if len(text) > TRANSCRIPT_CHARS:
            found["transcript_truncated"] = f"{len(text)} characters; get_transcript(offset={TRANSCRIPT_CHARS}) for more"
    if include_voice_measurements and row["voice"]:
        found["voice_measurements"] = json.loads(row["voice"])
    return found


def get_transcript(
    call_id: str,
    offset: Annotated[int, Field(description="Character to start at")] = 0,
    max_chars: Annotated[int, Field(description="At most this many characters, up to 50000")] = TRANSCRIPT_CHARS,
) -> dict[str, Any]:
    """The transcript of a call, one line per turn with mm:ss times and the speaker (agent / customer when the
    recording had them on separate channels)."""
    max_chars = max(1000, min(max_chars, 50000))
    with _read() as conn:
        row = conn.execute("SELECT transcript, agent, date_call FROM calls WHERE id = ?", (call_id,)).fetchone()
    if not row:
        raise ToolError(f"No call with id {call_id!r}")
    text = row["transcript"]
    if text is None:
        return {"call_id": call_id, "transcript": None, "note": "Not transcribed yet"}
    part = text[offset:offset + max_chars]
    return {"call_id": call_id, "agent": row["agent"], "date_call": row["date_call"], "length": len(text),
            "offset": offset, "next_offset": offset + len(part) if offset + len(part) < len(text) else None,
            "transcript": part}


def search_transcripts(
    query: Annotated[str, Field(description="Word or phrase to look for (case-insensitive), e.g. a product or an "
                                            "objection")],
    since: Since = "", until: Until = "", agent: Agent = "", kind: Kind = "",
    limit: Annotated[int, Field(description="Calls per page, at most 100")] = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """Calls whose transcript mentions the text, newest first, each with up to 3 snippets around the matches."""
    if not query.strip():
        raise ToolError("Give something to search for")
    limit = _limit(limit, 20)
    where, args = _date_filter(since, until, agent, kind)
    where += " AND transcript ILIKE ?"
    args.append(f"%{query}%")
    with _read() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM calls WHERE {where}", args).fetchone()[0]
        rows = conn.execute(f"SELECT id, agent, date_call, duration, transcript, analysis FROM calls WHERE {where} "
                            "ORDER BY date_call DESC LIMIT ? OFFSET ?", [*args, limit, offset]).fetchall()
    pattern = re.compile(re.escape(query), re.IGNORECASE)
    results = []
    for r in rows:
        text = r["transcript"]
        snippets = [text[max(0, m.start() - 150):m.end() + 150].replace("\n", " ⏎ ")
                    for m in list(pattern.finditer(text))[:3]]
        analysis = _analysis(r)
        results.append({"id": r["id"], "agent": r["agent"], "date_call": r["date_call"], "duration": r["duration"],
                        "kind": kind_of(analysis) if analysis else None,
                        "score": analysis.get("overall_score") if analysis else None,
                        "outcome": (analysis.get("outcome") or analysis.get("resolution_status")) if analysis else None,
                        "matches": len(pattern.findall(text)), "snippets": snippets})
    return {"total": total, "offset": offset, "next_offset": _page(total, offset, len(results)), "calls": results}


def get_agent_profile(
    agent: Annotated[str, Field(description="The agent's extension, e.g. 102 (get_stats lists them)")],
    since: Since = "", until: Until = "",
) -> dict[str, Any]:
    """One agent's performance: sales and service calls rated, average overall score and score card, outcomes, win
    rate, voice tone, and their latest coaching tips, mistakes and missed opportunities (with call ids), to coach
    them. Human review scores are included."""
    with _read() as conn:
        rows = _rated(conn, since, until, agent)
        name = queries.agent_names(conn).get(agent)
        where, args = _date_filter(since, until, agent)
        human = conn.execute("SELECT ROUND(AVG(score), 1), COUNT(score) FROM feedback "
                             f"WHERE call_id IN (SELECT id FROM calls WHERE {where})", args).fetchone()
    by_kind: dict[str, list[tuple]] = defaultdict(list)
    for r in rows:
        analysis = _analysis(r)
        by_kind[kind_of(analysis)].append((r, analysis))
    profile: dict[str, Any] = {"agent": agent, "name": name, "since": since or None, "until": until or None,
                               "calls_analyzed": len(rows), "other_calls": len(by_kind.get("other", [])),
                               "human_review": {"avg_score": human[0], "reviews": human[1]}}
    for kind in ("sales", "service"):
        items = by_kind.get(kind, [])
        if not items:
            continue
        outcomes = Counter((a.get("outcome") or a.get("resolution_status") or "unknown") for _, a in items)
        section = {
            "calls": len(items),
            "avg_overall": _avg(a.get("overall_score") for _, a in items),
            "scores": {k: _avg((a.get("scores") or {}).get(k) for _, a in items) for k in _score_keys(kind)},
            "outcomes": dict(outcomes.most_common()),
            "voice_tone": dict(Counter(a["voice"]["agent_tone"] for _, a in items
                                       if isinstance(a.get("voice"), dict) and a["voice"].get("agent_tone"))),
            "avg_voice_score": _avg((a.get("voice") or {}).get("score") for _, a in items),
        }
        if kind == "sales":
            section["win_rate"] = round(sum(outcomes[o] for o in WINS) / len(items), 2)
        recent = list(reversed(items))[:15]
        section["recent_coaching_tips"] = [{"call_id": r["id"], "date": r["date_call"], "tip": a["top_coaching_tip"]}
                                           for r, a in recent if a.get("top_coaching_tip")]
        section["recent_mistakes"] = [{"call_id": r["id"], **m} for r, a in recent for m in a.get("mistakes") or []][:20]
        section["recent_missed_opportunities"] = [{"call_id": r["id"], "text": t} for r, a in recent
                                                  for t in a.get("missed_opportunities") or []][:20]
        section["recent_strengths"] = [{"call_id": r["id"], "text": t} for r, a in recent
                                       for t in a.get("strengths") or []][:20]
        profile[kind] = section
    return profile


def score_trends(
    group_by: Annotated[Literal["day", "week", "month", "agent", "category", "outcome"],
                        Field(description="week groups by ISO week (YYYY-Www); category is the call category or "
                                          "service issue")] = "week",
    kind: Annotated[Literal["sales", "service"], Field(description="Sales and service calls are scored on different "
                                                                   "score cards")] = "sales",
    since: Since = "", until: Until = "", agent: Agent = "",
) -> dict[str, Any]:
    """Average AI scores (overall and each score card criterion), calls and wins per day / week / month / agent /
    category / outcome, to spot trends and compare."""
    with _read() as conn:
        rows = _rated(conn, since, until, agent, kind)

    def key(r, a) -> str:
        date = datetime.fromisoformat(r["date_call"]) if r["date_call"] else None
        match group_by:
            case "day":
                return r["date_call"][:10] if date else "unknown"
            case "week":
                return f"{date.isocalendar().year}-W{date.isocalendar().week:02d}" if date else "unknown"
            case "month":
                return r["date_call"][:7] if date else "unknown"
            case "agent":
                return r["agent"] or "unknown"
            case "category":
                return a.get("call_category") or a.get("issue_category") or "unknown"
            case _:
                return a.get("outcome") or a.get("resolution_status") or "unknown"

    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        a = _analysis(r)
        groups[key(r, a)].append(a)
    out = []
    for name in sorted(groups):
        items = groups[name]
        group = {group_by: name, "calls": len(items), "avg_overall": _avg(a.get("overall_score") for a in items),
                 "scores": {k: _avg((a.get("scores") or {}).get(k) for a in items) for k in _score_keys(kind)}}
        if kind == "sales":
            group["wins"] = sum(1 for a in items if a.get("outcome") in WINS)
        else:
            group["resolved"] = sum(1 for a in items if a.get("resolution_status") == "resolved")
        out.append(group)
    return {"kind": kind, "group_by": group_by, "calls": len(rows), "groups": out}


FINDINGS = Literal["mistakes", "objections", "missed_opportunities", "strengths", "top_coaching_tip",
                   "follow_up_action", "voice_coaching_tip"]


def collect_findings(
    field: Annotated[FINDINGS, Field(description="What to collect from the analyses")],
    kind: Annotated[Literal["sales", "service"], Field(description="Sales or service calls")] = "sales",
    since: Since = "", until: Until = "", agent: Agent = "",
    outcome: Annotated[str, Field(description="Only calls with these outcome(s), comma separated, e.g. "
                                              "not_interested")] = "",
    limit: Annotated[int, Field(description="Items per page, at most 100")] = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """One part of the AI's analysis across many calls, newest first, with the call id, agent and outcome of each:
    e.g. every objection with how it was handled and a better answer, or every mistake with the better wording. Use it
    to find the patterns: the most common objections, recurring mistakes, what the best calls do."""
    limit = _limit(limit, 100)
    with _read() as conn:
        rows = _rated(conn, since, until, agent, kind, outcome)
    items = []
    for r in reversed(rows):
        a = _analysis(r)
        base = {"call_id": r["id"], "agent": r["agent"], "date": r["date_call"],
                "outcome": a.get("outcome") or a.get("resolution_status"), "score": a.get("overall_score")}
        if field == "voice_coaching_tip":
            values = [(a.get("voice") or {}).get("coaching_tip")]
        else:
            value = a.get(field)
            values = value if isinstance(value, list) else [value]
        for v in values:
            if v:
                items.append({**base, **(v if isinstance(v, dict) else {"text": v})})
    page = items[offset:offset + limit]
    return {"field": field, "calls": len(rows), "total": len(items), "offset": offset,
            "next_offset": _page(len(items), offset, len(page)), "items": page}


def list_feedback(
    since: Annotated[str, Field(description='Feedback written on/after this date, "YYYY-MM-DD"')] = "",
    until: Annotated[str, Field(description="Feedback written before this date (exclusive)")] = "",
    search: Annotated[str, Field(description="Text in the feedback, a customer number or a call id")] = "",
    author: Annotated[str, Field(description="Only the feedback of this reviewer (username)")] = "",
    limit: Annotated[int, Field(description="At most 100")] = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """What human reviewers wrote about calls (and the 1-10 score they gave), newest first, next to the AI's score of
    the same call. Their judgment outweighs the AI's."""
    limit = _limit(limit, 50)
    with _read() as conn:
        found = queries.list_feedback(conn, None, q=search, author=author, since=since, until=until, limit=limit,
                                      offset=offset)
    found.update(offset=offset, next_offset=_page(found["total"], offset, len(found["feedback"])))
    return found


def list_reports() -> dict[str, Any]:
    """The coaching reports written by the app (team, and per agent; sales and service), newest first."""
    reports = []
    for name in _report_names():
        path = settings.reports_dir / name
        reports.append({"name": name, "modified": datetime.fromtimestamp(path.stat().st_mtime)
                        .isoformat(timespec="minutes")})
    return {"reports": reports}


def get_report(name: Annotated[str, Field(description="The report's file name, from list_reports")]) -> dict[str, Any]:
    """The text (Markdown) of one coaching report."""
    if name not in _report_names():
        raise ToolError(f"No report named {name!r}; list_reports gives the names")
    return {"name": name, "text": (settings.reports_dir / name).read_text(encoding="utf-8")}


def get_business_context() -> dict[str, Any]:
    """The company's own description (business.md): what it sells, who it calls, its ideal call, common objections,
    service procedures and who is on which extension. The AI judged every call against it."""
    return {"text": _business()}


def list_campaigns() -> dict[str, Any]:
    """The call desk campaigns (queues of CRM contacts to call, or incoming calls), with their outcomes."""
    with _read() as conn:
        rows = conn.execute("SELECT id, name, description, kind, active, outcomes FROM op_campaigns "
                            "ORDER BY position, id").fetchall()
    return {"campaigns": [{"id": r["id"], "name": r["name"], "description": r["description"], "kind": r["kind"],
                           "active": bool(r["active"]),
                           "outcomes": [{k: o.get(k) for k in ("value", "label", "reached", "success")}
                                        for o in json.loads(r["outcomes"] or "[]")]} for r in rows]}


def get_desk_kpis(
    since: Annotated[str, Field(description='First day, "YYYY-MM-DD" (default today)')] = "",
    until: Annotated[str, Field(description="Day after the last one (exclusive; default the day after since)")] = "",
    campaign_id: Annotated[int | None, Field(description="Only this campaign (list_campaigns)")] = None,
) -> dict[str, Any]:
    """Call desk KPIs per agent and for the team: calls closed, contacts reached, wins and the rates between them, talk
    and wrap-up time, calls per hour, callbacks, time clocked in and paused, idle prompts, the AI's average score of
    their recorded calls, and the team's calls per day."""
    from . import desk_stats
    # Not a read-only transaction: the KPIs first link new desk calls to their recordings (bookkeeping the web
    # interface does on every view too).
    return desk_stats.kpis(db.connect(), since or None, until or None, campaign_id=campaign_id)


def get_desk_insights(
    since: Annotated[str, Field(description='First day, "YYYY-MM-DD" (default today)')] = "",
    until: Annotated[str, Field(description="Day after the last one (exclusive)")] = "",
    campaign_id: Annotated[int | None, Field(description="Only this campaign (list_campaigns)")] = None,
) -> dict[str, Any]:
    """How the outcomes agents pick on the call desk line up with the AI's rating of the same recorded calls: per
    outcome the average AI score, which score card criteria the won calls do better, win rate per score band, and per
    agent."""
    from . import desk_stats
    return desk_stats.insights(db.connect(), since or None, until or None, campaign_id=campaign_id)


TOOLS = [get_stats, list_calls, get_call, get_transcript, search_transcripts, get_agent_profile, score_trends,
         collect_findings, list_feedback, list_reports, get_report, get_business_context, list_campaigns,
         get_desk_kpis, get_desk_insights]


# --- Prompts ---------------------------------------------------------------------------------------------------------

def weekly_coaching_review(since: str = "", until: str = "") -> str:
    """Review the team's calls over a period and write coaching points per agent."""
    period = f"from {since or 'the start'} until {until or 'now'}"
    return (f"Using the Call Analyzer tools, review the team's calls {period}. Start with get_stats and "
            "get_business_context. For each agent with rated calls, use get_agent_profile and score_trends "
            "(group_by=week) to see where they stand and how they move; open two or three representative calls "
            "with get_call (their best and their worst). Then write, per agent: what they do well, the 2-3 habits "
            "costing them the most (quote the calls, with ids), and one concrete exercise for next week. End with "
            "the team-wide patterns. Weigh human feedback (list_feedback) over the AI's scores.")


def compare_agents(since: str = "", until: str = "") -> str:
    """Compare the agents on scores, outcomes and habits, and say what the best ones do differently."""
    return (f"Compare the agents' calls from {since or 'the start'} until {until or 'now'}. Use get_stats, "
            "score_trends(group_by=agent) for sales and for service, and get_agent_profile for each agent. Show a "
            "table of calls, average score, each score card criterion and win rate; then explain, with quotes and "
            "call ids, what the top performers do that the others don't.")


def objection_playbook(since: str = "", until: str = "") -> str:
    """Build an objection-handling playbook from the objections customers actually raised."""
    return (f"Build an objection-handling playbook from the sales calls from {since or 'the start'} until "
            f"{until or 'now'}. Collect them with collect_findings(field=objections), paging through all of them, "
            "and read get_business_context. Group them into the main objections, ranked by how often they come up "
            "and how often they end the call (outcome). For each: what customers say (original wording), how agents "
            "answer today, and the best answer in the customers' language, citing call ids.")


def why_calls_fail(agent: str = "", since: str = "", until: str = "") -> str:
    """Find out why calls end without a sale, and what to change."""
    who = f"agent {agent}'s" if agent else "the team's"
    return (f"Find out why {who} sales calls from {since or 'the start'} until {until or 'now'} end without a sale. "
            "Use list_calls(kind=sales, outcome=not_interested,no_decision,callback_requested), "
            "collect_findings for mistakes and missed_opportunities on those outcomes, and compare with "
            "collect_findings(field=strengths, outcome=sale,appointment_or_next_step). Open a few calls with get_call "
            "to check. Give the 3-5 root causes with evidence and the fix for each.")


PROMPTS = [weekly_coaching_review, compare_agents, objection_playbook, why_calls_fail]


# --- The server ------------------------------------------------------------------------------------------------------

def build(**kwargs) -> MCPServer:
    """The MCP server with every tool, resource and prompt. kwargs: MCPServer's, e.g. auth for HTTP."""
    server = MCPServer("call-analyzer", title="Call Analyzer", instructions=INSTRUCTIONS,
                       description="Read-only access to recorded calls, transcripts, AI analyses, scores, feedback "
                                   "and coaching reports", log_level=None, **kwargs)
    for fn in TOOLS:
        server.tool(annotations=READ_ONLY, structured_output=False)(_logged(fn))
    for fn in PROMPTS:
        server.prompt()(fn)

    @server.resource("callanalyzer://business-context", name="business-context", mime_type="text/markdown",
                     description="The company's description of its offer and of a good call (business.md)")
    def business_context() -> str:
        return _business()

    @server.resource("callanalyzer://reports/{name}", name="report", mime_type="text/markdown",
                     description="A coaching report (list_reports gives the names)")
    def report(name: str) -> str:
        return get_report(name)["text"]

    @server.resource("callanalyzer://calls/{call_id}", name="call", mime_type="application/json",
                     description="One call with its analysis, feedback and transcript")
    def call(call_id: str) -> str:
        return json.dumps(get_call(call_id, include_transcript=True), ensure_ascii=False, indent=1)

    return server


def run_stdio() -> None:
    """For an AI app on this machine, which starts this as a subprocess: full read access, no sign-in (whoever can
    run it can read the database anyway)."""
    logging.basicConfig(level=logging.WARNING)  # on stderr: stdout carries the protocol
    from . import mcp_auth
    if not mcp_auth.is_enabled():  # also fails now, with a clear message, if the database can't be reached
        raise RuntimeError(mcp_auth.OFF_MESSAGE)
    build().run("stdio")
