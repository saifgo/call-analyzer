"""Reading the calls: the filters, summaries and totals shared by the web interface (web/server.py) and the MCP server
(mcp_server.py), so both always agree on what a call's status, kind, score and outcome are.

`agents` is the scope of the caller: the agent extensions it may see, or None for all of them (admins)."""
import json

from .analyze import KIND_SQL, SCORE_SQL, json_sql, kind_of

STATUS_SQL = {
    "new": "audio_path IS NULL AND NOT skip_listed(caller, called)",
    "downloaded": "audio_path IS NOT NULL AND transcript IS NULL AND NOT skip_listed(caller, called)",
    # Not processed because a number is in SKIP_NUMBERS (calls processed before it was added keep their status).
    "skipped": "transcript IS NULL AND analysis IS NULL AND skip_listed(caller, called)",
    "transcribed": "transcript IS NOT NULL AND analysis IS NULL",
    "analyzed": "analysis IS NOT NULL",
    "stale": "analysis IS NOT NULL AND transcribed_at > analyzed_at",
    "error": "error IS NOT NULL",
}

# `sort` query values -> ORDER BY expressions. Prefix with "-" for descending.
SORT_SQL = {
    "date": "date_call",
    "agent": "agent",
    "customer": "customer",
    "duration": "duration",
    "score": SCORE_SQL,
    "human": "(SELECT AVG(score) FROM feedback WHERE feedback.call_id = calls.id)",
    "updated": "updated_at",
}

# Rows passed to summary carry this column.
SKIPPED_COL = "skip_listed(caller, called) AS skipped"

OUTCOME_SQL = f"COALESCE({json_sql('outcome')}, {json_sql('resolution_status')})"


def scope_sql(agents: list[str] | None, column: str = "agent") -> tuple[str, list[str]]:
    if agents is None:
        return "1=1", []
    if not agents:
        return "0", []
    return f"{column} IN ({','.join('?' * len(agents))})", list(agents)


def summary(row) -> dict:
    analysis = json.loads(row["analysis"]) if row["analysis"] else None
    if row["analysis"]:
        status = "stale" if (row["transcribed_at"] or "") > (row["analyzed_at"] or "") else "analyzed"
    elif row["transcript"] is not None:
        status = "transcribed"
    elif row["skipped"]:
        status = "skipped"
    elif row["audio_path"]:
        status = "downloaded"
    else:
        status = "new"
    return {
        "id": row["id"], "type": row["type"], "agent": row["agent"], "customer": row["customer"],
        "date_call": row["date_call"], "duration": row["duration"], "filename": row["filename"],
        "status": status, "error": row["error"],
        "kind": kind_of(analysis) if analysis else None,
        "score": analysis.get("overall_score") if analysis and kind_of(analysis) != "other" else None,
        # A service call has a resolution (resolved, escalated...) where a sales call has an outcome.
        "outcome": (analysis.get("outcome") or analysis.get("resolution_status")) if analysis else None,
        "interest": analysis.get("customer_interest") if analysis else None,
        "updated_at": row["updated_at"],
    }


def csv(value: str) -> list[str]:
    """Filter values passed as "a,b,c" (several choices of one filter)."""
    return [v for v in (x.strip() for x in (value or "").split(",")) if v]


def in_(column: str, values: list[str]) -> str:
    return f"{column} IN ({','.join('?' * len(values))})"


def length_sql(length: str) -> tuple[str | None, list[int]]:
    """`length` is comma-separated second ranges "min-max" (max exclusive, either side may be empty), OR-ed."""
    parts, args = [], []
    for r in csv(length):
        lo, _, hi = r.partition("-")
        cond = []
        if lo.isdigit():
            cond.append("duration >= ?")
            args.append(int(lo))
        if hi.isdigit():
            cond.append("duration < ?")
            args.append(int(hi))
        if cond:
            parts.append(f"({' AND '.join(cond)})")
    return (f"({' OR '.join(parts)})" if parts else None), args


def call_filters(agents: list[str] | None = None, *, agent: str = "", status: str = "", outcome: str = "",
                 kind: str = "", q: str = "", since: str = "", until: str = "", length: str = "",
                 min_duration: int = 0, min_score: float | None = None,
                 max_score: float | None = None) -> tuple[str, list]:
    """The WHERE clause of a call search. agent, status, outcome and length take several comma-separated values; a
    call matches any of them. until is exclusive."""
    scope, scope_args = scope_sql(agents)
    clauses, args = [scope], list(scope_args)
    if wanted := csv(agent):
        clauses.append(in_("agent", wanted))
        args += wanted
    if statuses := [STATUS_SQL[v] for v in csv(status) if v in STATUS_SQL]:
        clauses.append(f"(({') OR ('.join(statuses)}))")
    if outcomes := csv(outcome):
        clauses.append(in_(OUTCOME_SQL, outcomes))
        args += outcomes
    if kind in ("sales", "service", "other"):
        clauses.append(f"{KIND_SQL} = ?")
        args.append(kind)
    if q:
        clauses.append("(customer ILIKE ? OR id = ? OR transcript ILIKE ?)")
        args += [f"%{q}%", q, f"%{q}%"]
    if since:
        clauses.append("date_call >= ?")
        args.append(since)
    if until:
        clauses.append("date_call < ?")
        args.append(until)
    lengths, length_args = length_sql(length)
    if lengths:
        clauses.append(lengths)
        args += length_args
    if min_duration:
        clauses.append("duration >= ?")
        args.append(min_duration)
    if min_score is not None:
        clauses.append(f"{SCORE_SQL} >= ?")
        args.append(min_score)
    if max_score is not None:
        clauses.append(f"{SCORE_SQL} <= ?")
        args.append(max_score)
    return " AND ".join(clauses), args


def list_calls(conn, agents: list[str] | None = None, *, sort: str = "-date", limit: int = 200, offset: int = 0,
               **filters) -> dict:
    """A page of calls matching the filters (see call_filters), with their human review score, the total that match
    and the agents in scope."""
    where, args = call_filters(agents, **filters)
    if sort.lstrip("-") not in SORT_SQL:
        sort = "-date"
    desc = sort.startswith("-")
    col = SORT_SQL[sort.lstrip("-")]
    # Unscored/empty values always go last; newest-first breaks ties.
    order = f"{col} IS NULL, {col} {'DESC' if desc else 'ASC'}, date_call DESC"
    total = conn.execute(f"SELECT COUNT(*) FROM calls WHERE {where}", args).fetchone()[0]
    rows = conn.execute(f"SELECT *, {SKIPPED_COL} FROM calls WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
                        [*args, limit, offset]).fetchall()
    scope, scope_args = scope_sql(agents)
    in_scope = [r[0] for r in conn.execute(f"SELECT DISTINCT agent FROM calls WHERE {scope} ORDER BY agent",
                                           scope_args)]
    # Human score = average of the scores reviewers gave the call (feedback without a score doesn't count).
    human = {r[0]: r[1] for r in conn.execute(
        f"SELECT call_id, AVG(score) FROM feedback WHERE score IS NOT NULL AND call_id IN ({','.join('?' * len(rows))}) "
        "GROUP BY call_id", [r["id"] for r in rows])} if rows else {}
    calls = []
    for r in rows:
        item = summary(r)
        avg = human.get(r["id"])
        item["human_score"] = round(avg, 1) if avg is not None else None
        calls.append(item)
    return {"total": total, "calls": calls, "agents": in_scope}


def agent_names(conn) -> dict[str, str]:
    """Agent extension -> the name of the person, from the accounts linked to it (the agent's own account first)."""
    names = {}
    for username, display_name, agent in conn.execute("""
            SELECT u.username, u.display_name, ua.agent FROM user_agents ua JOIN users u USING (username)
            ORDER BY u.role = 'agent' DESC, u.username"""):
        names.setdefault(agent, display_name or username)
    return names


def stats(conn, agents: list[str] | None = None, since: str = "", until: str = "") -> dict:
    """Pipeline progress, and per agent: calls, analyzed, average scores and wins; the outcomes. The latest call ignores
    the date range; everything else only counts calls in it."""
    scope, scope_args = scope_sql(agents)
    last_call = conn.execute(f"SELECT MAX(date_call) FROM calls WHERE {scope}", scope_args).fetchone()[0]
    if since:
        scope += " AND date_call >= ?"
        scope_args = [*scope_args, since]
    if until:
        scope += " AND date_call < ?"
        scope_args = [*scope_args, until]

    def count(where: str) -> int:
        return conn.execute(f"SELECT COUNT(*) FROM calls WHERE {scope} AND {where}", scope_args).fetchone()[0]

    score = f"{json_sql('overall_score')}::numeric"
    per_agent = [dict(r) for r in conn.execute(f"""
        SELECT agent, COUNT(*) calls, COUNT(analysis) analyzed,
               ROUND(AVG(CASE WHEN {KIND_SQL} = 'sales' THEN {score} END), 1) avg_score,
               COUNT(*) FILTER (WHERE {json_sql('outcome')} IN ('sale', 'appointment_or_next_step')) wins,
               COUNT(CASE WHEN {KIND_SQL} = 'sales' THEN {score} END) scored,
               COUNT(*) FILTER (WHERE {KIND_SQL} = 'service') service_calls,
               ROUND(AVG(CASE WHEN {KIND_SQL} = 'service' THEN {score} END), 1) service_score,
               ROUND(SUM(duration) / 60.0) minutes
        FROM calls WHERE {scope} GROUP BY agent ORDER BY calls DESC""", scope_args)]
    outcomes = [dict(r) for r in conn.execute(f"""
        SELECT {json_sql('outcome')} outcome, COUNT(*) n FROM calls
        WHERE {scope} AND {json_sql('outcome')} IS NOT NULL GROUP BY 1 ORDER BY n DESC""", scope_args)]
    names = agent_names(conn)
    for a in per_agent:
        a["name"] = names.get(a["agent"])
    return {
        "total": count("1=1"),
        "downloaded": count("audio_path IS NOT NULL"),
        "transcribed": count("transcript IS NOT NULL"),
        "analyzed": count("analysis IS NOT NULL"),
        "stale": count(STATUS_SQL["stale"]),
        "errors": count("error IS NOT NULL"),
        "last_call": last_call,
        "agents": per_agent,
        "outcomes": outcomes,
    }


FEEDBACK_SELECT = f"""
    SELECT f.id, f.call_id, f.author, u.display_name AS author_name, f.body, f.score, f.created_at, f.updated_at,
           c.customer, c.agent, c.type, c.date_call, c.duration, {SCORE_SQL} AS ai_score
    FROM feedback f JOIN calls c ON c.id = f.call_id LEFT JOIN users u ON u.username = f.author"""


def feedback_item(row) -> dict:
    return {
        "id": row["id"], "call_id": row["call_id"], "author": row["author"],
        "author_name": row["author_name"] or row["author"], "body": row["body"], "score": row["score"],
        "created_at": row["created_at"], "updated_at": row["updated_at"],
        "call": {"id": row["call_id"], "customer": row["customer"], "agent": row["agent"], "type": row["type"],
                 "date_call": row["date_call"], "duration": row["duration"], "score": row["ai_score"]},
    }


def list_feedback(conn, agents: list[str] | None = None, *, q: str = "", author: str = "", since: str = "",
                  until: str = "", limit: int = 200, offset: int = 0) -> dict:
    """Human feedback with the call each one is about, newest first. since/until: when the feedback was written."""
    scope, scope_args = scope_sql(agents, "c.agent")
    clauses, args = [scope], list(scope_args)
    if author:
        clauses.append("f.author = ?")
        args.append(author)
    if q:
        clauses.append("(f.body ILIKE ? OR c.customer ILIKE ? OR c.id = ?)")
        args += [f"%{q}%", f"%{q}%", q]
    if since:
        clauses.append("f.created_at >= ?")
        args.append(since)
    if until:
        clauses.append("f.created_at < ?")
        args.append(until)
    where = " AND ".join(clauses)
    total = conn.execute(f"SELECT COUNT(*) FROM feedback f JOIN calls c ON c.id = f.call_id WHERE {where}",
                         args).fetchone()[0]
    rows = conn.execute(f"{FEEDBACK_SELECT} WHERE {where} ORDER BY f.created_at DESC, f.id DESC LIMIT ? OFFSET ?",
                        [*args, limit, offset]).fetchall()
    authors = [r[0] for r in conn.execute(
        "SELECT DISTINCT f.author FROM feedback f JOIN calls c ON c.id = f.call_id "
        f"WHERE {scope} ORDER BY f.author", scope_args)]
    return {"total": total, "feedback": [feedback_item(r) for r in rows], "authors": authors}


def call_feedback(conn, call_id: str) -> list[dict]:
    rows = conn.execute(f"{FEEDBACK_SELECT} WHERE f.call_id = ? ORDER BY f.created_at DESC, f.id DESC",
                        (call_id,)).fetchall()
    return [feedback_item(r) for r in rows]
