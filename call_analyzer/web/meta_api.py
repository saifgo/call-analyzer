"""HTTP API for the Conversions API (see meta_capi.py): its status on the Settings page, checking the connection,
a test event and a sync on demand. Admins only (not in AGENT_ALLOWED, see server.py)."""
from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool

from .. import meta_capi
from ..adapters.crm.base import CrmError

router = APIRouter()


async def _run(fn):
    try:
        return await run_in_threadpool(fn)
    except (meta_capi.MetaError, CrmError) as exc:
        raise HTTPException(502, str(exc))


@router.get("/api/meta-capi")
async def get_status():
    return await run_in_threadpool(meta_capi.status)


@router.post("/api/meta-capi/check")
async def check():
    return await _run(meta_capi.check_connection)


@router.post("/api/meta-capi/test")
async def test_event():
    return await _run(meta_capi.send_test_event)


@router.post("/api/meta-capi/sync")
async def sync_now():
    return await _run(meta_capi.sync)
