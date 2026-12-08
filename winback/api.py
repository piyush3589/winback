"""FastAPI surface for the Winback engine."""
from __future__ import annotations

import hashlib
import hmac
import time
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel

from winback import campaigns, pipeline, replies, segments
from winback.config import settings
from winback.logging_utils import configure_logging, request_id_var
from winback.metrics import metrics
from winback.ratelimit import rate_limiter
from winback.store import get_store

configure_logging()

app = FastAPI(title="winback", version="0.1.0")

_origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins or ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or f"req_{int(time.time() * 1000)}"
    token = request_id_var.set(request_id)
    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - start) * 1000
    metrics.observe("http_ms", elapsed_ms)
    metrics.incr(f"http_{response.status_code}")
    response.headers["x-request-id"] = request_id
    request_id_var.reset(token)
    return response


def require_api_key(x_api_key: Optional[str] = Header(default=None)) -> None:
    """Enforce X-API-Key on write endpoints when WINBACK_API_KEY is configured."""
    if not settings.api_key:
        return
    if x_api_key != settings.api_key:
        raise HTTPException(status_code=401, detail="invalid or missing API key")


class ImportRequest(BaseModel):
    seed: bool = True
    customers_path: Optional[str] = None
    orders_path: Optional[str] = None


class CampaignRequest(BaseModel):
    name: str
    segment: str = "lapsed"
    offer: Optional[str] = None
    channel: Optional[str] = None
    dispatch: bool = True


class WebhookBody(BaseModel):
    phone: str
    text: str
    message_id: Optional[str] = None


class HealthResponse(BaseModel):
    status: str
    backend: str


class ImportResponse(BaseModel):
    imported: dict
    customers: int


class SegmentOverviewResponse(BaseModel):
    segments: dict
    total_customers: int


class CampaignCreateResponse(BaseModel):
    campaign_id: str
    name: str
    segment: str
    offer: str
    channel: str
    recipients: int
    status: str


class ReportResponse(BaseModel):
    campaign_id: str
    total: int
    by_status: dict
    delivered: int
    failed: int
    replied: int
    converted: int
    unsubscribed: int
    reply_rate: float
    conversion_rate: float
    campaign: dict
    events: list


@app.get("/healthz", response_model=HealthResponse)
def healthz() -> dict:
    return {"status": "ok", "backend": get_store().backend}


@app.get("/readiness", response_model=HealthResponse)
def readiness() -> dict:
    store = get_store()
    store.get_customers()  # touch the store to confirm it is reachable
    return {"status": "ready", "backend": store.backend}


@app.get("/metrics")
def metrics_endpoint() -> Response:
    return Response(content=metrics.prometheus(), media_type="text/plain; version=0.0.4")


@app.get("/metrics/json")
def metrics_json() -> dict:
    return metrics.snapshot()


@app.post("/customers/import", response_model=ImportResponse)
def import_customers(req: ImportRequest, _auth: None = Depends(require_api_key)) -> dict:
    store = get_store()
    if req.customers_path and req.orders_path:
        imported = pipeline.ingest_csv(store, req.customers_path, req.orders_path)
    else:
        imported = pipeline.seed_demo(store)
    return {"imported": imported, "customers": len(store.get_customers())}


@app.get("/segments", response_model=SegmentOverviewResponse)
def segment_overview(lapsed_days: Optional[int] = None) -> dict:
    return segments.segment_summary(get_store(), lapsed_days=lapsed_days)


@app.get("/segments/{segment}")
def segment_detail(segment: str, lapsed_days: Optional[int] = None, limit: int = 100) -> dict:
    try:
        people = segments.select_segment(get_store(), segment, lapsed_days=lapsed_days)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid segment")
    return {"segment": segment, "count": len(people), "customers": people[:limit]}


@app.get("/customers")
def list_customers() -> dict:
    return {"customers": get_store().get_customers()}


@app.post("/campaigns", status_code=201, response_model=CampaignCreateResponse)
def create_campaign(req: CampaignRequest, _auth: None = Depends(require_api_key)) -> dict:
    if not rate_limiter.allow("campaigns"):
        raise HTTPException(status_code=429, detail="rate limit exceeded")
    store = get_store()
    try:
        created = campaigns.create_campaign(
            store, req.name, req.segment, offer=req.offer, channel=req.channel
        )
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid segment")
    if req.dispatch:
        campaigns.dispatch_campaign(store, created["campaign_id"])
    campaign = store.get_campaign(created["campaign_id"])
    created["status"] = campaign["status"] if campaign else "draft"
    return created


@app.get("/campaigns")
def list_campaigns() -> dict:
    return {"campaigns": get_store().list_campaigns()}


@app.get("/campaigns/{campaign_id}")
def get_campaign(campaign_id: str) -> dict:
    campaign = get_store().get_campaign(campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="campaign not found")
    return campaign


@app.post("/campaigns/{campaign_id}/dispatch")
def dispatch_campaign(campaign_id: str, _auth: None = Depends(require_api_key)) -> dict:
    if not rate_limiter.allow("dispatch"):
        raise HTTPException(status_code=429, detail="rate limit exceeded")
    store = get_store()
    if not store.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="campaign not found")
    return campaigns.dispatch_campaign(store, campaign_id)


@app.get("/campaigns/{campaign_id}/messages")
def campaign_messages(campaign_id: str) -> dict:
    store = get_store()
    if not store.get_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="campaign not found")
    return {"messages": store.get_messages(campaign_id)}


@app.get("/campaigns/{campaign_id}/report", response_model=ReportResponse)
def campaign_report(campaign_id: str) -> dict:
    try:
        return campaigns.get_report(get_store(), campaign_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="campaign not found")


@app.get("/webhooks/whatsapp")
def whatsapp_verify(
    hub_mode: Optional[str] = Query(default=None, alias="hub.mode"),
    hub_verify_token: Optional[str] = Query(default=None, alias="hub.verify_token"),
    hub_challenge: Optional[str] = Query(default=None, alias="hub.challenge"),
) -> Response:
    if (
        hub_mode == "subscribe"
        and settings.whatsapp_verify_token
        and hub_verify_token == settings.whatsapp_verify_token
    ):
        return PlainTextResponse(hub_challenge or "")
    raise HTTPException(status_code=403, detail="verification failed")


@app.post("/webhooks/whatsapp")
async def whatsapp_webhook(request: Request, body: WebhookBody) -> dict:
    if settings.whatsapp_secret:
        raw = await request.body()
        provided = request.headers.get("x-hub-signature-256", "")
        expected = "sha256=" + hmac.new(
            settings.whatsapp_secret.encode(), raw, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(provided, expected):
            raise HTTPException(status_code=401, detail="invalid signature")

    store = get_store()
    if body.message_id and not store.claim_idempotency(f"inbound:{body.message_id}"):
        return {"handled": True, "duplicate": True, "message_id": body.message_id}

    result = replies.handle_inbound(store, body.phone, body.text)
    if not result.get("handled"):
        raise HTTPException(status_code=404, detail="unknown customer")
    return result
