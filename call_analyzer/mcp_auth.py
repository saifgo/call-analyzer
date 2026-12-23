"""Signing AI apps in to the MCP server over HTTP (/mcp on the web interface, see mcp_server.py). Two ways:

- OAuth 2.1, for apps that sign in by themselves (claude.ai and Claude Desktop connectors, ChatGPT, VS Code...): the
  app registers itself, opens our consent page, an admin logs in and allows it, and the app gets tokens. Needs the app
  to be reached over HTTPS (PUBLIC_URL), or on localhost.
- API tokens, for apps that take a bearer token (Claude Code, Cursor, n8n...): made by an admin on the Settings page or
  with `python -m call_analyzer mcp-token add <admin>`, sent as "Authorization: Bearer <token>".

Only admin accounts can sign apps in, and their tokens stop working when the account is no longer an admin. Every
token is stored as its SHA-256 only, like the login sessions.
"""
import json
import secrets
import time
from contextlib import asynccontextmanager
from datetime import datetime
from functools import partial
from urllib.parse import urlsplit

import anyio.to_thread
from mcp.server.auth.provider import (AccessToken, AuthorizationCode, AuthorizationParams, RefreshToken,
                                      TokenError, construct_redirect_uri)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from . import auth, db
from .config import settings

SCOPE = "calls:read"
ACCESS_SECONDS = 3600
REFRESH_SECONDS = 60 * 86400
REQUEST_SECONDS = 15 * 60  # time to log in and allow the app on the consent page
CODE_SECONDS = 5 * 60
LAST_USED_EVERY = 300  # seconds between updates of a token's last_used_at
API_CLIENT = "api-token"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _hash(token: str) -> str:
    return auth._token_hash(token)


local_port: int | None = None  # set by `call_analyzer ui --port`


def base_url() -> str:
    """The address apps reach the web interface at: PUBLIC_URL when hosted, else this machine."""
    return settings.public_url or f"http://localhost:{local_port or settings.ui_port}"


def mcp_url() -> str:
    return f"{base_url()}/mcp"


def oauth_available() -> bool:
    """OAuth needs HTTPS, except on this machine."""
    url = urlsplit(base_url())
    return url.scheme == "https" or url.hostname in ("localhost", "127.0.0.1", "::1")


def _is_admin(username: str) -> bool:
    account = auth.get_user(username)
    return bool(account) and account["role"] == "admin"


# --- On / off ------------------------------------------------------------------------------------------------------

# The switch on Settings → AI access, in op_settings: off by default. While off, /mcp, its OAuth endpoints and every
# tool (stdio too) refuse; tokens and signed-in apps are kept for when it's turned back on.
ENABLED_KEY = "mcp_enabled"
ENABLED_CACHE_SECONDS = 5  # other processes (a stdio server, another worker) see a change within this
OFF_MESSAGE = "AI access (MCP) is turned off. An admin can turn it on in Settings > AI access."
_enabled_cache: tuple[float, bool] | None = None


def is_enabled() -> bool:
    global _enabled_cache
    if _enabled_cache and time.monotonic() - _enabled_cache[0] < ENABLED_CACHE_SECONDS:
        return _enabled_cache[1]
    row = db.connect().execute("SELECT value FROM op_settings WHERE key = ?", (ENABLED_KEY,)).fetchone()
    enabled = bool(row) and row[0] == "1"
    _enabled_cache = (time.monotonic(), enabled)
    return enabled


def set_enabled(enabled: bool) -> None:
    global _enabled_cache
    conn = db.connect()
    conn.execute("INSERT INTO op_settings (key, value) VALUES (?, ?) "
                 "ON CONFLICT (key) DO UPDATE SET value = excluded.value", (ENABLED_KEY, "1" if enabled else "0"))
    conn.commit()
    _enabled_cache = (time.monotonic(), enabled)


# --- Tokens ----------------------------------------------------------------------------------------------------------

def _cleanup(conn) -> None:
    now = int(time.time())
    conn.execute("DELETE FROM mcp_tokens WHERE expires_at IS NOT NULL AND expires_at < ?", (now,))
    conn.execute("DELETE FROM mcp_codes WHERE expires_at < ?", (now,))
    conn.execute("DELETE FROM mcp_auth_requests WHERE expires_at < ?", (now,))


def _insert_token(conn, token: str, kind: str, grant_id: str, username: str, client_id: str, scopes: list[str],
                  resource: str | None = None, expires_at: int | None = None, label: str | None = None) -> int:
    cur = conn.execute("INSERT INTO mcp_tokens (token_hash, kind, grant_id, username, client_id, label, scopes, "
                       "resource, expires_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
                       (_hash(token), kind, grant_id, username, client_id, label, " ".join(scopes), resource,
                        expires_at, _now()))
    return cur.fetchone()[0]


def _issue_pair(conn, username: str, client_id: str, scopes: list[str], resource: str | None,
                grant_id: str) -> OAuthToken:
    access, refresh = f"ca_at_{secrets.token_urlsafe(32)}", f"ca_rt_{secrets.token_urlsafe(32)}"
    now = int(time.time())
    _insert_token(conn, access, "access", grant_id, username, client_id, scopes, resource, now + ACCESS_SECONDS)
    _insert_token(conn, refresh, "refresh", grant_id, username, client_id, scopes, resource, now + REFRESH_SECONDS)
    return OAuthToken(access_token=access, expires_in=ACCESS_SECONDS, scope=" ".join(scopes), refresh_token=refresh)


def create_api_token(username: str, label: str = "") -> dict:
    """A token that doesn't expire (until revoked), for apps that take one. Shown once: only its hash is kept."""
    if not _is_admin(username):
        raise ValueError(f"{username!r} is not an admin account: only admins can give AI apps access")
    token = f"ca_mcp_{secrets.token_urlsafe(32)}"
    conn = db.connect()
    token_id = _insert_token(conn, token, "api", secrets.token_hex(8), username, API_CLIENT, [SCOPE],
                             label=label.strip() or None)
    conn.commit()
    return {"id": token_id, "token": token, "label": label.strip() or None, "username": username, "url": mcp_url()}


def list_access() -> dict:
    """The API tokens, and the apps signed in with OAuth (one entry per sign-in)."""
    conn = db.connect()
    _cleanup(conn)
    conn.commit()
    tokens = [dict(r) for r in conn.execute(
        "SELECT id, label, username, created_at, last_used_at FROM mcp_tokens WHERE kind = 'api' ORDER BY id DESC")]
    clients = {r["client_id"]: json.loads(r["info"]) for r in conn.execute("SELECT client_id, info FROM mcp_clients")}
    apps = []
    for r in conn.execute("""SELECT grant_id, client_id, username, MIN(created_at) created_at,
                                    MAX(last_used_at) last_used_at
                             FROM mcp_tokens WHERE kind IN ('access', 'refresh') GROUP BY grant_id, client_id, username
                             ORDER BY MIN(created_at) DESC"""):
        info = clients.get(r["client_id"], {})
        apps.append({**dict(r), "name": info.get("client_name") or r["client_id"]})
    return {"enabled": is_enabled(), "url": mcp_url(), "oauth": oauth_available(), "tokens": tokens,
            "apps": apps}


def revoke_api_token(token_id: int) -> bool:
    conn = db.connect()
    cur = conn.execute("DELETE FROM mcp_tokens WHERE id = ? AND kind = 'api'", (token_id,))
    conn.commit()
    return cur.rowcount > 0


def revoke_grant(grant_id: str) -> bool:
    """Sign an OAuth app out: its access and refresh tokens stop working."""
    conn = db.connect()
    cur = conn.execute("DELETE FROM mcp_tokens WHERE grant_id = ? AND kind != 'api'", (grant_id,))
    conn.commit()
    return cur.rowcount > 0


def verify(token: str) -> AccessToken | None:
    """The access a bearer token gives, or None when it is unknown, expired, or its account is no longer an admin."""
    if not token:
        return None
    conn = db.connect()
    row = conn.execute("SELECT * FROM mcp_tokens WHERE token_hash = ? AND kind IN ('access', 'api') "
                       "AND (expires_at IS NULL OR expires_at > ?)", (_hash(token), int(time.time()))).fetchone()
    if not row or not _is_admin(row["username"]):
        return None
    if not row["last_used_at"] or (datetime.now() - datetime.fromisoformat(row["last_used_at"])).total_seconds() \
            > LAST_USED_EVERY:
        conn.execute("UPDATE mcp_tokens SET last_used_at = ? WHERE id = ?", (_now(), row["id"]))
        conn.commit()
    return AccessToken(token=token, client_id=row["client_id"], scopes=row["scopes"].split(),
                       expires_at=row["expires_at"], resource=row["resource"], subject=row["username"])


# --- The consent page (web/mcp_api.py) -------------------------------------------------------------------------------

def pending_request(request_id: str) -> dict | None:
    """The sign-in an app asked for, to show on the consent page: the app's name and where it sends the answer."""
    conn = db.connect()
    row = conn.execute("SELECT * FROM mcp_auth_requests WHERE id = ? AND expires_at > ?",
                       (request_id, int(time.time()))).fetchone()
    if not row:
        return None
    client = conn.execute("SELECT info FROM mcp_clients WHERE client_id = ?", (row["client_id"],)).fetchone()
    info = json.loads(client["info"]) if client else {}
    params = AuthorizationParams.model_validate_json(row["params"])
    return {"client_id": row["client_id"], "client_name": info.get("client_name") or row["client_id"],
            "client_uri": info.get("client_uri"), "redirect_uri": str(params.redirect_uri), "params": params}


def answer_request(request_id: str, username: str | None) -> str | None:
    """Allow (username: the admin who allowed it) or deny (None) a pending sign-in. Returns the address to send the
    browser back to the app with the answer, or None when the request expired."""
    found = pending_request(request_id)
    if not found:
        return None
    params: AuthorizationParams = found["params"]
    conn = db.connect()
    conn.execute("DELETE FROM mcp_auth_requests WHERE id = ?", (request_id,))
    if username is None:
        conn.commit()
        return construct_redirect_uri(str(params.redirect_uri), error="access_denied",
                                      error_description="An admin refused the access", state=params.state)
    if not _is_admin(username):
        raise PermissionError("Only admins can give AI apps access")
    code = secrets.token_urlsafe(32)
    data = AuthorizationCode(
        code=code, scopes=params.scopes or [SCOPE], expires_at=time.time() + CODE_SECONDS,
        client_id=found["client_id"], code_challenge=params.code_challenge, redirect_uri=params.redirect_uri,
        redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly, resource=params.resource,
        subject=username)
    conn.execute("INSERT INTO mcp_codes (code_hash, client_id, username, data, expires_at) VALUES (?, ?, ?, ?, ?)",
                 (_hash(code), found["client_id"], username, data.model_dump_json(), int(data.expires_at)))
    conn.commit()
    return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)


# --- The OAuth authorization server (the MCP SDK serves /authorize, /token, /register, /revoke with it) ---------------

class Provider:
    """OAuthAuthorizationServerProvider over the mcp_* tables. The SDK calls these on the event loop: the database
    work runs in worker threads."""

    @staticmethod
    async def _run(fn, *args):
        return await anyio.to_thread.run_sync(partial(fn, *args))

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        def load():
            row = db.connect().execute("SELECT info FROM mcp_clients WHERE client_id = ?", (client_id,)).fetchone()
            return OAuthClientInformationFull.model_validate_json(row["info"]) if row else None
        return await self._run(load)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        def save():
            conn = db.connect()
            conn.execute("INSERT INTO mcp_clients (client_id, info, created_at) VALUES (?, ?, ?)",
                         (client_info.client_id, client_info.model_dump_json(exclude_none=True), _now()))
            conn.commit()
        await self._run(save)

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        request_id = secrets.token_urlsafe(24)

        def save():
            conn = db.connect()
            _cleanup(conn)
            conn.execute("INSERT INTO mcp_auth_requests (id, client_id, params, expires_at) VALUES (?, ?, ?, ?)",
                         (request_id, client.client_id, params.model_dump_json(), int(time.time()) + REQUEST_SECONDS))
            conn.commit()
        await self._run(save)
        return f"{base_url()}/oauth/consent?request={request_id}"

    async def load_authorization_code(self, client: OAuthClientInformationFull,
                                      authorization_code: str) -> AuthorizationCode | None:
        def load():
            row = db.connect().execute("SELECT data FROM mcp_codes WHERE code_hash = ? AND client_id = ?",
                                       (_hash(authorization_code), client.client_id)).fetchone()
            return AuthorizationCode.model_validate_json(row["data"]) if row else None
        return await self._run(load)

    async def exchange_authorization_code(self, client: OAuthClientInformationFull,
                                          authorization_code: AuthorizationCode) -> OAuthToken:
        def exchange():
            conn = db.connect()
            used = conn.execute("DELETE FROM mcp_codes WHERE code_hash = ?", (_hash(authorization_code.code),))
            if not used.rowcount:  # already exchanged (codes are single use)
                conn.commit()
                raise TokenError("invalid_grant", "This authorization code was already used")
            username = authorization_code.subject or ""
            if not _is_admin(username):
                conn.commit()
                raise TokenError("invalid_grant", "The account that allowed this app is no longer an admin")
            tokens = _issue_pair(conn, username, client.client_id, authorization_code.scopes,
                                 authorization_code.resource, secrets.token_hex(8))
            conn.commit()
            return tokens
        return await self._run(exchange)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        def load():
            row = db.connect().execute(
                "SELECT * FROM mcp_tokens WHERE token_hash = ? AND kind = 'refresh' AND client_id = ? "
                "AND expires_at > ?", (_hash(refresh_token), client.client_id, int(time.time()))).fetchone()
            if not row:
                return None
            return RefreshToken(token=refresh_token, client_id=row["client_id"], scopes=row["scopes"].split(),
                                expires_at=row["expires_at"], resource=row["resource"], subject=row["username"])
        return await self._run(load)

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: RefreshToken,
                                     scopes: list[str]) -> OAuthToken:
        def exchange():
            conn = db.connect()
            row = conn.execute("SELECT grant_id FROM mcp_tokens WHERE token_hash = ? AND kind = 'refresh'",
                               (_hash(refresh_token.token),)).fetchone()
            if not row:
                raise TokenError("invalid_grant", "This refresh token was already used or revoked")
            # Rotate: the old refresh token and the access tokens given with it stop working.
            conn.execute("DELETE FROM mcp_tokens WHERE grant_id = ? AND kind != 'api'", (row["grant_id"],))
            username = refresh_token.subject or ""
            if not _is_admin(username):
                conn.commit()
                raise TokenError("invalid_grant", "The account that allowed this app is no longer an admin")
            tokens = _issue_pair(conn, username, client.client_id, scopes or refresh_token.scopes,
                                 refresh_token.resource, row["grant_id"])
            conn.commit()
            return tokens
        return await self._run(exchange)

    async def load_access_token(self, token: str) -> AccessToken | None:
        return await self._run(verify, token)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        def revoke():
            conn = db.connect()
            row = conn.execute("SELECT grant_id FROM mcp_tokens WHERE token_hash = ? AND kind != 'api'",
                               (_hash(token.token),)).fetchone()
            if row:
                conn.execute("DELETE FROM mcp_tokens WHERE grant_id = ? AND kind != 'api'", (row["grant_id"],))
                conn.commit()
        await self._run(revoke)


class _TokenVerifier:
    """Bearer tokens only (API tokens), for when OAuth isn't available (plain HTTP on another address)."""

    async def verify_token(self, token: str) -> AccessToken | None:
        return await anyio.to_thread.run_sync(verify, token)


# --- Serving /mcp inside the web interface ---------------------------------------------------------------------------

# Paths the MCP app answers; everything else goes to the web interface. /.well-known/ holds the OAuth metadata.
MCP_PATHS = {"/mcp", "/mcp/", "/authorize", "/token", "/register", "/revoke"}
_app = None  # the MCP Starlette app, while the web interface runs (see serving)


def _build():
    from mcp.server.transport_security import TransportSecuritySettings

    from . import mcp_server
    base = base_url()
    auth_settings = AuthSettings(
        issuer_url=base, resource_server_url=f"{base}/mcp", validate_token_resource=False, scopes_supported=[SCOPE],
        client_registration_options=ClientRegistrationOptions(enabled=True, default_scopes=[SCOPE]),
        revocation_options=RevocationOptions(enabled=True))
    if oauth_available():
        server = mcp_server.build(auth_server_provider=Provider(), auth=auth_settings)
    else:
        server = mcp_server.build(token_verifier=_TokenVerifier(), auth=auth_settings)
    # Every request needs a bearer token, which a web page can't take from the browser: DNS rebinding protection
    # (which would refuse any Host but localhost) adds nothing, and the app is reached by its public name.
    app = server.streamable_http_app(
        stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    return server, app


@asynccontextmanager
async def serving():
    """Run the MCP HTTP app for as long as the web interface runs (entered in its lifespan)."""
    global _app
    server, app = _build()
    async with server.session_manager.run():
        _app = app
        try:
            yield
        finally:
            _app = None


async def _refuse(send, status: int, message: str) -> None:
    body = json.dumps({"detail": message}).encode()
    await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json")]})
    await send({"type": "http.response.body", "body": body})


class Dispatch:
    """ASGI middleware, outermost on the web interface: sends the MCP and OAuth paths to the MCP app, which checks the
    bearer token itself, before the web interface's login check."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] == "http" and (path in MCP_PATHS or path.startswith("/.well-known/")):
            if not await anyio.to_thread.run_sync(is_enabled):
                await _refuse(send, 404, OFF_MESSAGE)
                return
            if _app is None:
                await _refuse(send, 503, "The MCP server is starting")
                return
            await _app(scope, receive, send)
            return
        await self.app(scope, receive, send)
