"""AI access (MCP): the OAuth consent page an admin allows an app on, and the Settings page's API tokens and signed-in
apps (see mcp_auth.py). Admin only: the login middleware keeps agent accounts out of every path here."""
from html import escape
from urllib.parse import parse_qs, urlsplit

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from .. import mcp_auth

router = APIRouter()

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Allow AI access - Call Analyzer</title><link rel="icon" href="/static/favicon.svg">
<style>
body{{font-family:system-ui,sans-serif;background:#f6f6f4;color:#1c1c1a;display:grid;place-items:center;min-height:100vh;
margin:0;padding:1rem;box-sizing:border-box}}
main{{background:#fff;border:1px solid #e4e4e0;border-radius:12px;max-width:28rem;padding:1.75rem}}
h1{{font-size:1.2rem;margin:0 0 .75rem}} p,li{{line-height:1.5;font-size:.95rem}} ul{{padding-left:1.2rem}}
code{{background:#f0f0ec;padding:.1rem .3rem;border-radius:4px;word-break:break-all}}
.row{{display:flex;gap:.5rem;margin-top:1.25rem}}
button{{flex:1;font:inherit;padding:.6rem;border-radius:8px;border:1px solid #d0d0ca;background:#fff;cursor:pointer}}
button.allow{{background:#1c1c1a;color:#fff;border-color:#1c1c1a}}
@media (prefers-color-scheme:dark){{body{{background:#161615;color:#ececea}}main{{background:#1f1f1d;border-color:#333}}
code{{background:#2a2a28}}button{{background:#1f1f1d;color:inherit;border-color:#444}}
button.allow{{background:#ececea;color:#161615}}}}
</style></head><body><main>{body}</main></body></html>"""


def _page(body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(PAGE.format(body=body), status_code=status)


EXPIRED = ("<h1>This sign-in has expired</h1><p>Start again from the AI app: connect it to Call Analyzer once more."
           "</p>")


@router.get("/oauth/consent", response_class=HTMLResponse)
async def consent_page(request: Request, request_id: str = Query("", alias="request")):
    found = await run_in_threadpool(mcp_auth.pending_request, request_id)
    if not found:
        return _page(EXPIRED, 410)
    back_to = urlsplit(found["redirect_uri"])
    where = f"{back_to.scheme}://{back_to.netloc}" if back_to.netloc else found["redirect_uri"]
    body = f"""<h1>Allow {escape(found['client_name'])} to read your call data?</h1>
<p>Signed in as <b>{escape(request.state.user)}</b>. The app will be able to <b>read</b>:</p>
<ul><li>the calls, their transcripts and the AI's analyses and scores</li>
<li>the reviewers' feedback, the coaching reports and the call desk KPIs</li></ul>
<p>It cannot change anything, call anyone or start jobs. You can sign it out at any time in Settings → AI access.</p>
<p>It will be sent back to <code>{escape(where)}</code>. Only allow apps you are connecting yourself.</p>
<form method="post" action="/oauth/consent"><input type="hidden" name="request" value="{escape(request_id)}">
<div class="row"><button name="decision" value="deny">Deny</button>
<button class="allow" name="decision" value="allow">Allow</button></div></form>"""
    return _page(body)


@router.post("/oauth/consent")
async def answer_consent(request: Request):
    # A plain form post (no multipart dependency): request=<id>&decision=allow|deny
    form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
    username = request.state.user if form.get("decision") == "allow" else None
    try:
        target = await run_in_threadpool(mcp_auth.answer_request, form.get("request", ""), username)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    if not target:
        return _page(EXPIRED, 410)
    return RedirectResponse(target, status_code=303)


# --- Settings → AI access --------------------------------------------------------------------------------------------

class TokenBody(BaseModel):
    label: str = ""


class SwitchBody(BaseModel):
    enabled: bool


@router.get("/api/mcp")
def get_access():
    return mcp_auth.list_access()


@router.put("/api/mcp")
def switch(body: SwitchBody):
    mcp_auth.set_enabled(body.enabled)
    return mcp_auth.list_access()


@router.post("/api/mcp/tokens")
def create_token(body: TokenBody, request: Request):
    try:
        return mcp_auth.create_api_token(request.state.user, body.label)
    except ValueError as exc:
        raise HTTPException(403, str(exc))


@router.delete("/api/mcp/tokens/{token_id}")
def delete_token(token_id: int):
    if not mcp_auth.revoke_api_token(token_id):
        raise HTTPException(404, "Token not found")
    return {"ok": True}


@router.delete("/api/mcp/apps/{grant_id}")
def sign_out_app(grant_id: str):
    if not mcp_auth.revoke_grant(grant_id):
        raise HTTPException(404, "App not found")
    return {"ok": True}
