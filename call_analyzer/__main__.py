"""Command line: python -m call_analyzer <command> [filters]"""
import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from . import db
from .config import settings


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _filters(args) -> dict:
    ids = [i.strip() for i in args.ids.split(",") if i.strip()] if args.ids else None
    return dict(since=args.since, until=args.until, agent=args.agent,
                min_duration=args.min_duration, limit=args.limit, ids=ids)


def cmd_sync(args):
    from . import telephony
    conn = db.connect()
    source = telephony.label()
    if args.new_only:
        # Newest first: stop at the first page that holds no new recordings instead of fetching them all.
        fetched = new = page_new = 0
        for i, record in enumerate(telephony.iter_recordings(stop_before=args.since), 1):
            added = db.upsert_recordings(conn, [record])
            fetched, new, page_new = fetched + 1, new + added, page_new + added
            if i % 100 == 0:
                if not page_new:
                    break
                page_new = 0
        print(f"Fetched {fetched} recordings from {source}, {new} new.")
        _link_desk_calls(conn)
        return
    records = list(telephony.iter_recordings(stop_before=args.since))
    new = db.upsert_recordings(conn, records)
    print(f"Fetched {len(records)} recordings from {source}, {new} new.")
    _link_desk_calls(conn)


def _link_desk_calls(conn):
    """Match the call desk's calls to the recordings just fetched (see desk_stats.link_recordings)."""
    from .desk_stats import link_recordings
    if linked := link_recordings(conn):
        print(f"Linked {linked} call desk calls to their recordings.")


def cmd_download(args):
    from .telephony import SessionExpired, adapter
    conn = db.connect()
    phone_system = adapter()
    calls = db.select_calls(conn, where="audio_path IS NULL", **_filters(args))
    print(f"Downloading {len(calls)} recordings...")
    for i, call in enumerate(calls, 1):
        dest = settings.audio_dir / call["filename"]
        try:
            if not dest.exists():
                phone_system.download(call["filename"], dest)
            conn.execute("UPDATE calls SET audio_path=?, error=NULL WHERE id=?", (str(dest), call["id"]))
            print(f"  [{i}/{len(calls)}] {call['filename']}")
        except SessionExpired:
            raise
        except Exception as exc:
            conn.execute("UPDATE calls SET error=? WHERE id=?", (f"download: {exc}", call["id"]))
            print(f"  [{i}/{len(calls)}] FAILED {call['filename']}: {exc}", file=sys.stderr)
        finally:
            conn.commit()


def _parallel(calls, fn, workers, label):
    """Run fn over calls in a thread pool; yield (call, result, error) in the main thread."""
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fn, call): call for call in calls}
        for done, fut in enumerate(as_completed(futures), 1):
            call = futures[fut]
            try:
                result = fut.result()
            except Exception as exc:
                print(f"  [{done}/{len(calls)}] FAILED {call['filename']}: {exc}", file=sys.stderr)
                yield call, None, exc
            else:
                print(f"  [{done}/{len(calls)}] {label} {call['filename']}")
                yield call, result, None


def _chain(args) -> bool:
    """Whether analysis follows this voice or transcription step in the same run (a call is then analyzed as soon
    as its transcript and voice analysis have both arrived from remote agents). Not with --redo: the analyze step
    re-does every call itself."""
    return not args.redo and (getattr(args, "chain", False) or os.getenv("CALL_ANALYZER_CHAIN") == "1")


def cmd_voice(args):
    """Listen to the recordings: emotion, loudness and pitch of the voices (see voice.py). Runs before the
    transcription so the analysis, which uses both, finds it. --redo measures again, e.g. with another VOICE_MODEL."""
    from . import dispatch, voice
    if not settings.voice_analysis:
        print("Voice analysis is off (VOICE_ANALYSIS=false in Settings): skipped.")
        return
    conn = db.connect()
    where = "audio_path IS NOT NULL" + ("" if args.redo else " AND voice IS NULL")
    calls = db.select_calls(conn, where=where, **_filters(args))

    def on_host(batch):
        voice.ensure(conn, batch, redo=True)  # the batch is already the calls that need it

    dispatch.process("voice", calls, on_host, chain=_chain(args))


def cmd_transcribe(args):
    from . import dispatch
    from .transcribe import transcribe, transcriber_label
    conn = db.connect()
    where = "audio_path IS NOT NULL" + ("" if args.redo else " AND transcript IS NULL")
    calls = db.select_calls(conn, where=where, **_filters(args))

    def on_host(batch):
        print(f"Transcribing {len(batch)} recordings with {settings.transcribe_provider}...")
        for call, text, exc in _parallel(batch, lambda c: transcribe(Path(c["audio_path"])), args.workers,
                                         "transcribed"):
            if exc:
                conn.execute("UPDATE calls SET error=? WHERE id=?", (f"transcribe: {exc}", call["id"]))
            else:
                conn.execute("UPDATE calls SET transcript=?, transcribed_at=?, transcribed_by=?, error=NULL WHERE id=?",
                             (text, _now(), transcriber_label(), call["id"]))
            conn.commit()

    dispatch.process("transcribe", calls, on_host, chain=_chain(args))


def cmd_analyze(args):
    from . import dispatch
    from .analyze import analyze_call
    conn = db.connect()
    where = "transcript IS NOT NULL AND transcript != ''" + ("" if args.redo else " AND analysis IS NULL")
    calls = db.select_calls(conn, where=where, **_filters(args))
    if settings.analysis_backend == "cursor":
        who = f"Cursor ({settings.cursor_model})"
    elif settings.analysis_backend == "auto":
        who = f"Claude ({settings.claude_model}), falling back to Cursor ({settings.cursor_model})"
    else:
        who = f"Claude ({settings.claude_model})"

    def on_host(batch):
        print(f"Analyzing {len(batch)} calls with {who}...")
        for call, result, exc in _parallel(batch, analyze_call, args.workers, "analyzed"):
            if exc:
                conn.execute("UPDATE calls SET error=? WHERE id=?", (f"analyze: {exc}", call["id"]))
            else:
                analysis, by = result
                conn.execute("UPDATE calls SET analysis=?, analyzed_at=?, analyzed_by=?, error=NULL WHERE id=?",
                             (analysis.model_dump_json(), _now(), by, call["id"]))
            conn.commit()

    dispatch.process("analyze", calls, on_host)


def cmd_report(args):
    from .analyze import coaching_report, kind_of
    conn = db.connect()
    calls = db.select_calls(conn, where="analysis IS NOT NULL", **_filters(args))
    by_kind = {"sales": [], "service": []}  # voicemail, wrong numbers... (kind "other") are in no report
    for call in calls:
        analysis = json.loads(call["analysis"])
        kind = kind_of(analysis)
        if kind in by_kind and (kind == "service" or analysis.get("is_sales_conversation")):
            by_kind[kind].append(call)
    if not any(by_kind.values()):
        print("No analyzed sales or service calls match these filters. Run `analyze` first.")
        return

    settings.reports_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    for kind, kind_calls in by_kind.items():
        if not kind_calls:
            continue
        # Service reports are named service-team / service-agent-<ext>, so they never overwrite the sales ones.
        prefix = "service-" if kind == "service" else ""
        if args.agent:
            groups = {f"agent-{args.agent}": kind_calls}
        else:
            groups = {"team": kind_calls}
            if not args.team_only:
                for call in kind_calls:
                    groups.setdefault(f"agent-{call['agent']}", []).append(call)
        for name, group in groups.items():
            if name == "team":
                title = "the whole customer service team" if kind == "service" else "the whole sales team"
            else:
                title = f"agent extension {name.removeprefix('agent-')}" + (" (customer service)" if kind == "service" else "")
            print(f"Writing {kind} report for {title} ({len(group)} calls)...")
            text = coaching_report(title, group, db.feedback_by_call(conn, [c["id"] for c in group]), kind=kind)
            path = settings.reports_dir / f"{stamp}-{prefix}{name}.md"
            path.write_text(f"# Coaching report: {title}\n\n{text}\n", encoding="utf-8")
            print(f"  -> {path}")


def cmd_show(args):
    conn = db.connect()
    row = conn.execute("SELECT * FROM calls WHERE id=?", (args.id,)).fetchone()
    if not row:
        sys.exit(f"No call with id {args.id}")
    print(f"{row['date_call']}  {row['type']}  agent {row['agent']} <-> {row['customer']}  {row['duration']}s")
    print(f"\n--- transcript ---\n{row['transcript'] or '(none)'}")
    if row["analysis"]:
        print(f"\n--- feedback ---\n{json.dumps(json.loads(row['analysis']), ensure_ascii=False, indent=2)}")
    if row["error"]:
        print(f"\n--- last error ---\n{row['error']}")


def cmd_stats(args):
    from .analyze import SCORE_SQL  # voicemails and the like are not rated, so not in the average
    conn = db.connect()

    def count(where: str) -> int:
        return conn.execute(f"SELECT COUNT(*) FROM calls WHERE {where}").fetchone()[0]

    print(f"calls in DB:  {count('1=1')}")
    print(f"downloaded:   {count('audio_path IS NOT NULL')}")
    print(f"transcribed:  {count('transcript IS NOT NULL')}")
    print(f"voice:        {count('voice IS NOT NULL')}")
    print(f"analyzed:     {count('analysis IS NOT NULL')}")
    print(f"with errors:  {count('error IS NOT NULL')}")
    print("\nagent    calls  analyzed  avg score")
    for row in conn.execute(f"""SELECT agent, COUNT(*) n, COUNT(analysis) a, ROUND(AVG({SCORE_SQL}), 1) score
                                FROM calls GROUP BY agent ORDER BY n DESC"""):
        score = row["score"] if row["score"] is not None else "-"
        print(f"{row['agent']:<8} {row['n']:>5}  {row['a']:>8}  {score:>9}")


def cmd_check(args):
    """Verify the phone system's login, Claude CLI and Whisper setup."""
    import shutil
    import subprocess

    ok = True
    from .telephony import adapter
    try:
        phone_system = adapter()
        print(f"{phone_system.label}:")
        print(f"  OK - logged in, {phone_system.check()} recordings available")
        for line in phone_system.diagnostics():
            print(f"  {line}")
    except Exception as exc:
        ok = False
        print(f"  FAILED - {exc}")

    def claude_ready() -> bool:
        print(f"Claude ({settings.claude_backend}):")
        if settings.claude_backend == "subscription":
            exe = shutil.which("claude")
            if exe:
                version = subprocess.run([exe, "--version"], capture_output=True, text=True).stdout.strip()
                print(f"  OK - claude CLI {version}")
                return True
            print("  FAILED - `claude` CLI not found on PATH")
            return False
        if settings.claude_backend == "api":
            if os.getenv("ANTHROPIC_API_KEY"):
                print("  OK - API key set")
                return True
            print("  FAILED - ANTHROPIC_API_KEY is empty")
            return False
        print(f"  FAILED - unknown CLAUDE_BACKEND={settings.claude_backend!r}")
        return False

    def cursor_ready() -> bool:
        print(f"Cursor ({settings.cursor_model}):")
        if not settings.cursor_api_key:
            print("  FAILED - CURSOR_API_KEY is empty")
            return False
        try:
            import cursor_sdk  # noqa: F401
        except ImportError:
            print("  FAILED - cursor-sdk is not installed (pip install cursor-sdk)")
            return False
        print("  OK - API key set")
        return True

    from .config import runs_on
    from . import workers
    online = workers.online_workers(db.connect())
    print(f"Processing: transcribe on {runs_on('transcribe')}, voice on {runs_on('voice')}, analyze on {runs_on('analyze')}; "
          f"{len(online)} remote agent(s) online" + (f" ({', '.join(w['name'] for w in online)})" if online else ""))

    print("Voice analysis:")
    if not settings.voice_analysis:
        print("  off (VOICE_ANALYSIS=false)")
    elif runs_on("voice") == "agent":
        print("  skipped - runs on remote agents only (each agent checks its own setup: agent status)")
    else:
        try:
            import torch  # noqa: F401
            import transformers  # noqa: F401
            print(f"  OK - emotion model {settings.voice_model} (downloaded on first use)")
        except ImportError:
            print("  NOTE - torch/transformers are not installed: only loudness and pitch are measured "
                  "(pip install -r requirements-voice.txt)")

    print(f"Analysis ({settings.analysis_backend}):")
    if runs_on("analyze") == "agent":
        print("  skipped - runs on remote agents only (each agent checks its own setup: agent status)")
    elif settings.analysis_backend == "cursor":
        ok = cursor_ready() and ok
    elif settings.analysis_backend == "auto":
        ok = claude_ready() and ok
        ok = cursor_ready() and ok
    elif settings.analysis_backend == "claude":
        ok = claude_ready() and ok
    else:
        ok = False
        print(f"  FAILED - unknown ANALYSIS_BACKEND={settings.analysis_backend!r}")

    print(f"Transcription ({settings.transcribe_provider}):")
    if runs_on("transcribe") == "agent":
        print("  skipped - runs on remote agents only (each agent checks its own setup: agent status)")
    elif settings.transcribe_provider == "local":
        try:
            import ctranslate2
            gpus = ctranslate2.get_cuda_device_count()
            from .whisper_models import DIALECT_MODELS, is_installed
            if settings.whisper_model in DIALECT_MODELS and not is_installed(settings.whisper_model):
                print(f"  NOTE - {settings.whisper_model} is not installed yet: it is downloaded and converted "
                      "at the first transcription (or now with `install-model`)")
            print(f"  OK - faster-whisper installed, model {settings.whisper_model}, "
                  f"{'GPU available' if gpus else 'CPU only'}, models in {settings.whisper_model_dir}")
        except Exception as exc:
            ok = False
            print(f"  FAILED - {exc}")
    else:
        key = settings.elevenlabs_api_key if settings.transcribe_provider == "elevenlabs" else settings.openai_api_key
        print("  OK - API key set" if key else "  FAILED - API key is empty")
        ok = ok and bool(key)
    if not ok:
        sys.exit(1)


def cmd_install_model(args):
    """Download + convert a Tunisian/dialect Whisper model now instead of at the first transcription."""
    from .whisper_models import DIALECT_MODELS, install, is_installed

    name = args.name or settings.whisper_model
    if name not in DIALECT_MODELS:
        print("Dialect models (WHISPER_MODEL=<name>):")
        for key, m in DIALECT_MODELS.items():
            print(f"  {key:24} {'installed' if is_installed(key) else 'not installed':14} {m.label}  [{m.repo}]")
        if args.name:
            sys.exit(f"Error: unknown dialect model {name!r}")
        print(f"{name} is a standard Whisper model: it downloads by itself on first use.")
        return
    install(name)


def cmd_install_voice_model(args):
    """Download + convert the voice step's emotion model now instead of at the first voice step."""
    from .voice_models import VOICE_MODELS, install, is_installed

    name = args.name or settings.voice_model
    if args.name and name not in VOICE_MODELS:
        sys.exit(f"Error: unknown voice model {name!r}")
    if not args.name:
        print("Voice models (VOICE_MODEL=<name>):")
        for key, m in VOICE_MODELS.items():
            print(f"  {key:60} {'installed' if is_installed(key) else 'not installed':14} {m.label}")
    install(name)
    print(f"Voice model {name} is installed.")


def cmd_ui(args):
    import webbrowser

    import uvicorn

    port = args.port or settings.ui_port
    from . import mcp_auth
    mcp_auth.local_port = port  # the address AI apps reach /mcp at, when there's no PUBLIC_URL
    url = f"http://127.0.0.1:{port}"
    print(f"Call Analyzer UI running at {url}  (Ctrl+C to stop)")
    host = args.host or "127.0.0.1"
    if settings.share_on_lan and not args.host:
        from .web.server import _lan_ip
        host = "0.0.0.0"  # other computers need to log in; only /share/... pages are open to anyone
        print(f"Reachable on your network at http://{_lan_ip()}:{port}")
    if not args.no_browser:
        webbrowser.open(url)
    uvicorn.run("call_analyzer.web.server:app", host=host, port=port, log_level="warning")


def cmd_agent(args):
    """Run this PC as a remote agent: it does the transcription / analysis the hosted server asks for."""
    from . import agent
    agent.main(args)


def cmd_mcp(args):
    """The MCP server over stdio, for an AI app on this machine (it starts this command itself); or turn AI access on
    or off (the switch on Settings → AI access)."""
    from . import mcp_auth
    if args.action in ("on", "off"):
        mcp_auth.set_enabled(args.action == "on")
    if args.action != "serve":
        print(f"AI access (MCP) is {'on' if mcp_auth.is_enabled() else 'off'}.")
        return
    from .mcp_server import run_stdio
    run_stdio()


def cmd_mcp_token(args):
    from . import mcp_auth
    if args.action == "add":
        if not args.username:
            sys.exit("Give the admin account the token acts as: mcp-token add <username> [--label ...]")
        try:
            found = mcp_auth.create_api_token(args.username, args.label or "")
        except ValueError as exc:
            sys.exit(f"Error: {exc}")
        print(f"Token (shown once, keep it secret): {found['token']}")
        print(f"MCP address: {found['url']}   header:  Authorization: Bearer <token>")
    elif args.action == "list":
        access = mcp_auth.list_access()
        print(f"MCP address: {access['url']}   OAuth sign-in: {'on' if access['oauth'] else 'off (needs HTTPS)'}")
        for t in access["tokens"]:
            print(f"  token #{t['id']}  {t['label'] or '-'}  as {t['username']}  created {t['created_at']}  "
                  f"last used {t['last_used_at'] or 'never'}")
        for a in access["apps"]:
            print(f"  app {a['name']}  as {a['username']}  since {a['created_at']}  (grant {a['grant_id']})")
        if not access["tokens"] and not access["apps"]:
            print("  No tokens or signed-in apps.")
    else:  # revoke
        if not args.username or not args.username.isdigit():
            sys.exit("Give the token number from `mcp-token list`: mcp-token revoke <number>")
        print("Revoked." if mcp_auth.revoke_api_token(int(args.username)) else "No such token.")


def cmd_user(args):
    """Manage the accounts that can sign in to the web interface."""
    from getpass import getpass

    from . import auth
    agents = [a.strip() for a in args.agents.split(",")] if args.agents is not None else None
    if args.action == "list":
        accounts = auth.list_accounts()
        for a in accounts:
            name = f"  ({a['display_name']})" if a["display_name"] else ""
            linked = f"  agents: {', '.join(a['agents'])}" if a["agents"] else ""
            print(f"{a['username']:<20} {a['role']:<6}{name}{linked}")
        if not accounts:
            print("No users yet.")
        return
    if not args.username:
        sys.exit(f"Usage: call_analyzer user {args.action} <username>")
    try:
        if args.action == "delete":
            print("Deleted." if auth.delete_user(args.username) else f"No user {args.username!r}.")
            return
        if args.action == "set":
            auth.update_user(args.username, role=args.role, display_name=args.name, agents=agents)
            print("Updated.")
            return
    except ValueError as exc:
        sys.exit(str(exc))
    exists = auth.user_exists(args.username)
    if args.action == "add" and exists:
        sys.exit(f"User {args.username!r} already exists; use `user passwd` to change the password.")
    if args.action == "passwd" and not exists:
        sys.exit(f"No user {args.username!r}; use `user add` to create it.")
    password = os.getenv("NEW_PASSWORD") or getpass(f"Password for {args.username}: ")
    if not os.getenv("NEW_PASSWORD") and getpass("Repeat password: ") != password:
        sys.exit("Passwords don't match.")
    try:
        if args.action == "add":
            auth.create_user(args.username, password, args.role or "admin", args.name or "", agents or [])
        else:
            auth.set_password(args.username, password)
    except ValueError as exc:
        sys.exit(str(exc))
    print("User created." if args.action == "add" else "Password changed; the user was signed out everywhere.")


def cmd_backup(args):
    from .backup import BackupError, backups_dir, create, new_name
    out = Path(args.out) if args.out else backups_dir() / new_name()
    if out.is_dir():
        out = out / new_name()
    print(f"Writing {out}" + (" (with recordings)" if args.audio else ""))
    part = out.with_name(out.name + ".part")  # renamed when complete: Settings > Backup never lists half a file
    try:
        manifest = create(part, include_audio=args.audio, since=args.since, until=args.until,
                          progress=lambda step: print(f"  {step}"))
    except BackupError as exc:
        part.unlink(missing_ok=True)
        sys.exit(f"Backup failed: {exc}")
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    part.replace(out)
    files = manifest["files_summary"]
    size = out.stat().st_size
    print(f"{manifest['tables'].get('calls', 0)} calls, {files['transcripts']} transcripts, "
          f"{files['recordings']} recordings, {files['coaching_reports']} coaching reports; "
          + (f"{size / 1e6:.1f} MB." if size >= 100_000 else f"{size // 1000} kB."))
    if files["recordings_missing"]:
        print(f"{files['recordings_missing']} recordings were missing on disk.")


def cmd_db_copy(args):
    from .db_copy import CopyError, copy
    target = args.to or db.database_url()
    print(f"Copying {args.source} into {target.rsplit('@', 1)[-1]}" + (" (dry run)" if args.dry_run else ""))
    try:
        reports = copy(args.source, target, replace=args.replace, dry_run=args.dry_run)
    except CopyError as exc:
        sys.exit(f"Copy failed: {exc}")
    width = max(len(r.name) for r in reports)
    for r in reports:
        status = f"{r.rows:>8} rows" + ("" if args.dry_run else f"  copied {r.copied:>8}  match")
        print(f"  {r.name:<{width}}  {status}")
        for note in r.notes:
            print(f"  {'':<{width}}  note: {note}")
    if not args.dry_run:
        print(f"Done: {sum(r.copied for r in reports)} rows copied, every table matches.")


def cmd_run(args):
    args.chain = True
    cmd_sync(args)
    cmd_download(args)
    cmd_voice(args)
    cmd_transcribe(args)
    cmd_analyze(args)
    cmd_report(args)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Arabic/French text on Windows consoles
    parser = argparse.ArgumentParser(prog="call_analyzer",
                                     description="Analyze sales call recordings with Claude")
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name, fn, help_text):
        p = sub.add_parser(name, help=help_text)
        p.set_defaults(fn=fn)
        p.add_argument("--since", help="Only calls on/after this date, e.g. 2026-09-01")
        p.add_argument("--until", help="Only calls before this date, e.g. 2026-10-01")
        p.add_argument("--agent", help="Only this agent extension, e.g. 102")
        p.add_argument("--min-duration", type=int, default=30,
                       help="Skip calls shorter than N seconds (default 30)")
        p.add_argument("--limit", type=int, help="Process at most N calls")
        p.add_argument("--ids", help="Only these call ids, comma separated (ignores --min-duration)")
        p.add_argument("--workers", type=int, default=4, help="Parallel transcriptions/analyses (default 4)")
        p.add_argument("--redo", action="store_true", help="transcribe/analyze: redo calls that are already done")
        p.add_argument("--team-only", action="store_true", help="report: only the team report")
        p.add_argument("--new-only", action="store_true",
                       help="sync: stop at the first page of recordings that are all known already")

    add("sync", cmd_sync, "Fetch the recordings list from the phone system (GoVoice...) into the local DB")
    add("download", cmd_download, "Download mp3 files")
    add("voice", cmd_voice, "Listen to the recordings: voice tone (audio emotion model)")
    add("transcribe", cmd_transcribe, "Transcribe downloaded recordings")
    add("analyze", cmd_analyze, "Get per-call feedback from Claude")
    add("report", cmd_report, "Write coaching reports (team + per agent) to reports/")
    add("run", cmd_run, "sync + download + voice + transcribe + analyze + report")
    add("stats", cmd_stats, "Show pipeline progress")
    sub.add_parser("check", help="Check the phone system login, Claude and Whisper setup").set_defaults(fn=cmd_check)
    im = sub.add_parser("install-model", help="Download + convert a Tunisian Derja Whisper model (lists them without a name)")
    im.add_argument("name", nargs="?", help="Default: WHISPER_MODEL")
    im.set_defaults(fn=cmd_install_model)
    ivm = sub.add_parser("install-voice-model", help="Download + convert the voice analysis emotion model (VOICE_MODEL)")
    ivm.add_argument("name", nargs="?", help="Default: VOICE_MODEL")
    ivm.set_defaults(fn=cmd_install_voice_model)
    ui = sub.add_parser("ui", help="Open the web interface")
    ui.add_argument("--port", type=int, help="Default: UI_PORT from .env (8765)")
    ui.add_argument("--host", help="Address to listen on, e.g. 0.0.0.0 in Docker (default: 127.0.0.1)")
    ui.add_argument("--no-browser", action="store_true")
    ui.set_defaults(fn=cmd_ui)
    ag = sub.add_parser("agent", help="Run this PC as a remote agent of a hosted server: login | run | status | autostart")
    ag.add_argument("action", choices=["login", "run", "status", "autostart"])
    ag.add_argument("--code", help="login: the connection code from the server's Remote agents page")
    ag.add_argument("--server", help="login: address of the hosted server, e.g. https://calls.example.com")
    ag.add_argument("--token", help="login: the token shown when the agent was added on the server's Agents page")
    ag.add_argument("--off", action="store_true", help="autostart: remove the Windows startup entry")
    ag.set_defaults(fn=cmd_agent)
    user = sub.add_parser("user", help="Manage web interface logins: list | add | set | passwd | delete")
    user.add_argument("action", choices=["list", "add", "set", "passwd", "delete"])
    user.add_argument("username", nargs="?")
    user.add_argument("--role", choices=["admin", "agent"],
                      help="admin: full access (default for add); agent: only sees the calls of --agents")
    user.add_argument("--agents", help="Agent extensions linked to the account, comma separated, e.g. 102,103")
    user.add_argument("--name", help="Display name, e.g. the agent's full name")
    user.set_defaults(fn=cmd_user)
    bk = sub.add_parser("backup", help="Write a backup ZIP: calls, transcripts, analyses, contacts, desk calls, feedback")
    bk.add_argument("--out", help="The ZIP file or a folder (default: data/backups/)")
    bk.add_argument("--audio", action="store_true", help="Include the recordings (much bigger)")
    bk.add_argument("--since", help="Only calls on/after this date, e.g. 2026-09-01 (contacts are always all)")
    bk.add_argument("--until", help="Only calls before this date, e.g. 2026-10-01")
    bk.set_defaults(fn=cmd_backup)
    cp = sub.add_parser("db-copy", help="Copy a SQLite calls.db into the PostgreSQL database (DATABASE_URL) and verify it")
    cp.add_argument("--from", dest="source", required=True, help="The SQLite file, e.g. data/calls.db")
    cp.add_argument("--to", help="PostgreSQL URL (default: DATABASE_URL)")
    cp.add_argument("--replace", action="store_true", help="Overwrite a PostgreSQL database that already has data")
    cp.add_argument("--dry-run", action="store_true", help="Only check every value fits; write nothing")
    cp.set_defaults(fn=cmd_db_copy)
    mc = sub.add_parser("mcp", help="MCP server over stdio, for an AI app on this machine to read the calls and analyses; "
                                    "or turn AI access on | off | status")
    mc.add_argument("action", nargs="?", default="serve", choices=["serve", "on", "off", "status"])
    mc.set_defaults(fn=cmd_mcp)
    mt = sub.add_parser("mcp-token", help="API tokens for AI apps reading /mcp over HTTP: add <admin> | list | revoke <n>")
    mt.add_argument("action", choices=["add", "list", "revoke"])
    mt.add_argument("username", nargs="?", help="add: the admin account the token acts as; revoke: the token number")
    mt.add_argument("--label", help="add: what the token is for, e.g. Cursor on my laptop")
    mt.set_defaults(fn=cmd_mcp_token)
    show = sub.add_parser("show", help="Show transcript + feedback for one call")
    show.add_argument("id")
    show.set_defaults(fn=cmd_show)

    args = parser.parse_args()
    from .telephony import EXIT_AUTH, SessionExpired
    try:
        args.fn(args)
    except SessionExpired as exc:  # the UI recognises this exit code and asks to log in to the phone system
        print(f"Phone system login needed: {exc}", file=sys.stderr)
        sys.exit(EXIT_AUTH)
    except RuntimeError as exc:  # config problems
        sys.exit(f"Error: {exc}")


if __name__ == "__main__":
    main()
