"""FastAPI app: HTTP parsing, auth, RBAC, idempotency, rate limits, RFC 7807 errors. All logic lives in
gateway/service.py and capacity/. Lambda: `handler = Mangum(app)`; local: `uvicorn gateway.main:app`.

Unverified in this sandbox (FastAPI is not installed here); the service layer it calls is tested.
Every route below must appear in config/rbac.yaml (tests/test_rbac.py parses this file to check).
"""
from __future__ import annotations

import json
import os
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.staticfiles import StaticFiles

from capacity import engine
from common.db import DB
from common.logs import get_logger, new_request_id, request_id
from common.settings import get_settings
from gateway import agent_client, auth, rbac, service
from gateway import schemas as S

log = get_logger("gateway")
app = FastAPI(title="DockSaarthi gateway", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
_db: DB | None = None


def db() -> DB:
    global _db
    _db = _db or DB()
    return _db


# ------------------------------------------------------------------------------------------- errors
STATUS = {"SLOT_TAKEN": 409, "OFFER_EXPIRED": 410, "HOLD_EXPIRED": 410, "NOT_FOUND": 404, "FORBIDDEN_SCOPE": 403,
          "VALIDATION": 422, "NEEDS_APPROVAL": 409, "RATE_LIMITED": 429}


def problem(status: int, code: str, detail: str, **extra) -> JSONResponse:
    return JSONResponse({"type": f"https://docksaarthi.example/errors/{code.lower()}", "title": code.replace("_", " ").title(),
                         "status": status, "detail": detail, "code": code, **extra}, status_code=status,
                        media_type="application/problem+json")


@app.exception_handler(engine.EngineError)
async def _engine_err(_, e: engine.EngineError):
    return problem(STATUS.get(e.code, 422), e.code, e.detail, **e.extra)


@app.exception_handler(auth.AuthError)
async def _auth_err(_, e: auth.AuthError):
    return problem(e.status, "UNAUTHORIZED" if e.status == 401 else "FORBIDDEN" if e.status == 403 else "RATE_LIMITED",
                   e.detail)


@app.exception_handler(rbac.Forbidden)
async def _forbidden(_, e: rbac.Forbidden):
    return problem(403, "FORBIDDEN_SCOPE", e.detail)


@app.exception_handler(RequestValidationError)
async def _invalid_body(_, e: RequestValidationError):
    # The Pydantic request model rejected the body before the handler ran. Field names and reasons only: never echo
    # the submitted values (they can be passwords or OTPs).
    errs = [{"field": ".".join(str(x) for x in err.get("loc", ()) if x != "body"), "reason": err.get("msg", "invalid")}
            for err in e.errors()]
    detail = "; ".join(f"{x['field'] or 'body'}: {x['reason']}" for x in errs[:3]) or "invalid request body"
    return problem(422, "VALIDATION", detail, errors=errs[:10])


def _origin_ok(req: Request) -> bool:
    """In the cloud only CloudFront may call /api/* (it adds a secret header); /internal/* is IAM-authorized."""
    import hmac
    import os

    header, secret = os.environ.get("ORIGIN_SECRET_HEADER"), os.environ.get("CLOUDFRONT_SECRET")
    if not header or not secret or req.url.path.startswith("/internal/"):
        return True
    return hmac.compare_digest(req.headers.get(header, ""), secret)


@app.middleware("http")
async def _ctx(req: Request, call_next):
    rid = req.headers.get("x-request-id") or new_request_id()
    request_id.set(rid)
    t0 = time.perf_counter()
    if not _origin_ok(req):
        return problem(403, "FORBIDDEN", "Direct access is not allowed.")
    try:
        resp = await call_next(req)
    except Exception:  # noqa: BLE001 - never leak internals
        log.exception("unhandled")
        resp = problem(500, "INTERNAL", "Something went wrong. Please try again.")
    resp.headers["x-request-id"] = rid
    log.info("request", extra={"path": req.url.path, "method": req.method, "status": resp.status_code,
                               "ms": round((time.perf_counter() - t0) * 1000, 1)})
    return resp


# ------------------------------------------------------------------------------------------- auth deps
def claims_of(authorization: str | None = Header(None)) -> dict | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    return auth.verify_token(authorization.split(" ", 1)[1])


def guard(route: str):
    def dep(req: Request, c: dict | None = Depends(claims_of)) -> dict:
        rbac.authorize(route, c, req.query_params.get("facility"))
        if c and c.get("role") == "driver" and not auth.trip_still_active(db(), c["shipment_id"]):
            raise auth.AuthError("Your trip is no longer active. Please contact your dispatch.", 403)
        if c:
            _rate_limit(c["sub"])
        return c or {}
    return dep


_hits: dict[str, deque] = defaultdict(deque)


def _rate_limit(sub: str, limit: int = 30, window_s: int = 60):
    """Per-user sliding window (in-process; Upstash Redis in the cloud)."""
    # Local demo sessions are interactive and often rapid-fire; throttling here hurts UX more than it helps.
    if get_settings().app_env == "local":
        return
    q, now = _hits[sub], time.time()
    while q and q[0] < now - window_s:
        q.popleft()
    if len(q) >= limit:
        raise _RateLimited()
    q.append(now)


class _RateLimited(engine.EngineError):
    code = "RATE_LIMITED"

    def __init__(self):
        super().__init__("Too many requests. Please wait a minute.")


def idempotent(scope: str, key: str | None, fn):
    """Required on every write. A repeat with the same key returns the first response."""
    if not key:
        raise engine.EngineError("Idempotency-Key header is required")
    d = db()
    row = d.query("SELECT response FROM idempotency WHERE key = :k AND scope = :s", {"k": key, "s": scope})
    if row:
        return json.loads(row[0]["response"])
    out = fn()
    with d.tx() as t:
        t.run("INSERT INTO idempotency (key, scope, response, created_at) VALUES (:k, :s, :r, :now)",
              {"k": key, "s": scope, "r": json.dumps(out, default=str), "now": service.now_of(d)})
    return out


IK = Header(None, alias="Idempotency-Key")

# ------------------------------------------------------------------------------------------- public
@app.get("/api/health")
def health():
    st = get_settings()
    return {"ok": True, "version": os.environ.get("APP_VERSION", app.version), "region": os.environ.get("AWS_REGION", "local"), "clock_now": service.now_of(db()),
            "mode": {"auth": st.auth_mode, "llm_fake": st.llm_fake, "agent": agent_client.mode(),
                     "clock": "real" if service.Clock(db()).is_real() else "pinned"},
            "last_turn": dict(agent_client.LAST)}


@app.post("/api/auth/driver/signin")
def driver_signin(body: S.DriverSignin, _: dict = Depends(guard("POST /api/auth/driver/signin"))):
    return auth.driver_signin(db(), body.driver_id, body.booking_code, service.now_of(db()))


@app.post("/api/auth/driver/start")
def driver_start(body: S.DriverStart, _: dict = Depends(guard("POST /api/auth/driver/start"))):
    return auth.driver_start(db(), body.driver_id, body.booking_code, service.now_of(db()), body.method)


@app.post("/api/auth/driver/verify")
def driver_verify(body: S.DriverVerify, _: dict = Depends(guard("POST /api/auth/driver/verify"))):
    return auth.driver_verify(db(), body.session, service.now_of(db()), otp=body.otp, password=body.password,
                              trip_choice=body.shipment_id)


@app.post("/api/auth/staff/login")
def staff_login(body: S.StaffLogin, _: dict = Depends(guard("POST /api/auth/staff/login"))):
    return auth.staff_login(db(), body.username, body.password, service.now_of(db()))


@app.post("/api/auth/staff/verify")
def staff_verify(body: S.StaffVerify, _: dict = Depends(guard("POST /api/auth/staff/verify"))):
    return auth.staff_verify(db(), body.session, body.otp, service.now_of(db()))


@app.post("/api/auth/admin/login")
def admin_login(body: S.StaffLogin, _: dict = Depends(guard("POST /api/auth/admin/login"))):
    return auth.admin_login(db(), body.username, body.password, service.now_of(db()))


@app.post("/api/auth/admin/verify")
def admin_verify(body: S.AdminVerify, _: dict = Depends(guard("POST /api/auth/admin/verify"))):
    return auth.admin_verify(db(), body.session, body.code, service.now_of(db()))


@app.get("/api/me")
def me(c: dict = Depends(guard("GET /api/me"))):
    out = {k: c.get(k) for k in ("role", "driver_id", "facility_ids", "name")}
    if c.get("role") == "driver":
        out["trip"] = service.trip(db(), c)
        out["lang"] = service._lang(db(), c)
    return out


# ------------------------------------------------------------------------------------------- driver
@app.get("/api/driver/trip")
def d_trip(c: dict = Depends(guard("GET /api/driver/trip"))):
    return service.trip(db(), c)


@app.get("/api/driver/messages")
def d_msgs(c: dict = Depends(guard("GET /api/driver/messages"))):
    return service.messages(db(), c)


@app.get("/api/driver/offers")
def d_offers(c: dict = Depends(guard("GET /api/driver/offers"))):
    return service.live_offers(db(), c)


@app.post("/api/driver/messages")
def d_send(body: S.DriverMessage, key: str | None = IK, c: dict = Depends(guard("POST /api/driver/messages"))):
    return idempotent(f"msg:{c['sub']}", key, lambda: service.send_message(db(), c, body.text))


@app.post("/api/driver/location")
def d_location(body: S.LocationShare, key: str | None = IK, c: dict = Depends(guard("POST /api/driver/location"))):
    return idempotent(f"loc:{c['sub']}", key, lambda: service.share_location(db(), c, body.model_dump(exclude_none=True)))


@app.get("/api/driver/events")
def d_events(since: int = 0, c: dict = Depends(guard("GET /api/driver/events"))):
    return service.events(db(), c, since)


@app.post("/api/driver/offers/{offer_id}/hold")
def d_hold(offer_id: str, key: str | None = IK, c: dict = Depends(guard("POST /api/driver/offers/{offer_id}/hold"))):
    return idempotent(f"hold:{offer_id}", key, lambda: service.tap_hold(db(), c, offer_id))


@app.post("/api/driver/holds/{hold_id}/confirm")
def d_confirm(hold_id: str, key: str | None = IK, c: dict = Depends(guard("POST /api/driver/holds/{hold_id}/confirm"))):
    return idempotent(f"confirm:{hold_id}", key, lambda: service.tap_confirm(db(), c, hold_id))


@app.post("/api/driver/holds/{hold_id}/release")
def d_release(hold_id: str, key: str | None = IK, c: dict = Depends(guard("POST /api/driver/holds/{hold_id}/release"))):
    return idempotent(f"release:{hold_id}", key, lambda: service.tap_release(db(), c, hold_id))


@app.post("/api/driver/callback")
def d_callback(body: S.CallbackRequest | None = None, key: str | None = IK,
               c: dict = Depends(guard("POST /api/driver/callback"))):
    return idempotent(f"cb:{c['sub']}", key, lambda: service.callback(db(), c, (body or S.CallbackRequest()).preferred_window))


@app.post("/api/driver/feedback")
def d_feedback(body: S.Feedback, key: str | None = IK, c: dict = Depends(guard("POST /api/driver/feedback"))):
    return idempotent(f"fb:{c['sub']}", key, lambda: service.feedback(db(), c, body.solved, body.reason))


# ------------------------------------------------------------------------------------------- console
@app.get("/api/console/overview")
def c_overview(facility: str | None = None, c: dict = Depends(guard("GET /api/console/overview"))):
    return service.overview(db(), c, facility)


@app.get("/api/console/timeline")
def c_timeline(facility: str = "FAC-JAI-01", c: dict = Depends(guard("GET /api/console/timeline"))):
    return service.timeline(db(), c, facility)


@app.get("/api/console/approvals")
def c_approvals(c: dict = Depends(guard("GET /api/console/approvals"))):
    return service.approvals(db(), c)


@app.post("/api/console/approvals/{approval_id}/decide")
def c_decide(approval_id: str, body: S.ApprovalDecision, key: str | None = IK,
             c: dict = Depends(guard("POST /api/console/approvals/{approval_id}/decide"))):
    return idempotent(f"decide:{approval_id}", key,
                      lambda: service.decide(db(), c, approval_id, body.decision, body.reason))


@app.get("/api/console/fyi")
def c_fyi(c: dict = Depends(guard("GET /api/console/fyi"))):
    return service.fyi(db(), c)


@app.post("/api/console/fyi/{flag_id}/ack")
def c_fyi_ack(flag_id: str, key: str | None = IK, c: dict = Depends(guard("POST /api/console/fyi/{flag_id}/ack"))):
    return idempotent(f"fyi:{flag_id}", key, lambda: service.ack_fyi(db(), c, flag_id))


@app.get("/api/console/tickets")
def c_tickets(c: dict = Depends(guard("GET /api/console/tickets"))):
    return service.tickets(db(), c)


@app.get("/api/console/conversations")
def c_conversations(c: dict = Depends(guard("GET /api/console/conversations"))):
    return service.conversations(db(), c)


@app.get("/api/console/conversations/{session_key}")
def c_conversation(session_key: str, c: dict = Depends(guard("GET /api/console/conversations/{session_key}"))):
    return service.conversation(db(), c, session_key)


@app.get("/api/console/turns")
def c_turns(c: dict = Depends(guard("GET /api/console/turns"))):
    return service.turns(db(), c)


@app.get("/api/console/tickets/{ticket_id}")
def c_ticket(ticket_id: str, c: dict = Depends(guard("GET /api/console/tickets/{ticket_id}"))):
    return service.ticket(db(), c, ticket_id)


@app.post("/api/console/tickets/{ticket_id}/take")
def c_take(ticket_id: str, key: str | None = IK, c: dict = Depends(guard("POST /api/console/tickets/{ticket_id}/take"))):
    return idempotent(f"take:{ticket_id}", key, lambda: service.take(db(), c, ticket_id, "take"))


@app.post("/api/console/tickets/{ticket_id}/close")
def c_close(ticket_id: str, key: str | None = IK, c: dict = Depends(guard("POST /api/console/tickets/{ticket_id}/close"))):
    return idempotent(f"close:{ticket_id}", key, lambda: service.take(db(), c, ticket_id, "close"))


@app.post("/api/console/tickets/{ticket_id}/handback")
def c_handback(ticket_id: str, key: str | None = IK,
               c: dict = Depends(guard("POST /api/console/tickets/{ticket_id}/handback"))):
    return idempotent(f"handback:{ticket_id}", key, lambda: service.take(db(), c, ticket_id, "handback"))


@app.post("/api/console/tickets/{ticket_id}/decision")
def c_ticket_decision(ticket_id: str, body: S.TicketDecision, key: str | None = IK,
                      c: dict = Depends(guard("POST /api/console/tickets/{ticket_id}/decision"))):
    return idempotent(f"ticket_decision:{ticket_id}:{body.decision}", key,
                      lambda: service.ticket_decision(db(), c, ticket_id, body.decision, body.reason))


@app.post("/api/console/shipments/{shipment_id}/cancel")
def c_cancel_shipment(shipment_id: str, body: S.CancelShipment, key: str | None = IK,
                      c: dict = Depends(guard("POST /api/console/shipments/{shipment_id}/cancel"))):
    return idempotent(f"cancel:{shipment_id}", key,
                      lambda: service.cancel_shipment(db(), c, shipment_id, body.reason))


@app.post("/api/console/threads/{ticket_id}/messages")
def c_preview(ticket_id: str, body: S.StaffPreview, key: str | None = IK,
              c: dict = Depends(guard("POST /api/console/threads/{ticket_id}/messages"))):
    return idempotent(f"preview:{key}", key, lambda: service.staff_preview(db(), c, ticket_id, body.text_en))


@app.post("/api/console/threads/{ticket_id}/send")
def c_send(ticket_id: str, body: S.StaffSend, key: str | None = IK,
           c: dict = Depends(guard("POST /api/console/threads/{ticket_id}/send"))):
    return idempotent(f"send:{body.preview_id}", key, lambda: service.staff_send(db(), c, ticket_id, body.preview_id))


@app.post("/api/console/assist/{ticket_id}/extract")
def c_extract(ticket_id: str, key: str | None = IK, c: dict = Depends(guard("POST /api/console/assist/{ticket_id}/extract"))):
    return service.assist_extract(db(), c, ticket_id)


@app.post("/api/console/assist/{ticket_id}/recommend")
def c_recommend(ticket_id: str, body: S.AssistForm, key: str | None = IK,
                c: dict = Depends(guard("POST /api/console/assist/{ticket_id}/recommend"))):
    return idempotent(f"recommend:{key}", key, lambda: service.assist_recommend(db(), c, ticket_id, body.model_dump()))


@app.post("/api/console/assist/{ticket_id}/explain")
def c_explain(ticket_id: str, body: S.AssistExplain, key: str | None = IK,
              c: dict = Depends(guard("POST /api/console/assist/{ticket_id}/explain"))):
    return service.assist_explain(db(), c, ticket_id, body.offer_ids)


@app.post("/api/console/assist/{ticket_id}/book")
def c_book(ticket_id: str, body: S.AssistBook, key: str | None = IK,
           c: dict = Depends(guard("POST /api/console/assist/{ticket_id}/book"))):
    return idempotent(f"assist:{ticket_id}", key,
                      lambda: service.assist_book(db(), c, ticket_id, body.offer_id, body.override_reason))


@app.post("/api/console/eta-override")
def c_eta(body: S.EtaOverride, key: str | None = IK, c: dict = Depends(guard("POST /api/console/eta-override"))):
    return idempotent(f"eta:{key}", key, lambda: service.eta_override(db(), c, body.shipment_id, body.eta, body.source,
                                                                      body.reason))


@app.post("/api/console/swaps")
def c_swap(body: S.Swap, key: str | None = IK, c: dict = Depends(guard("POST /api/console/swaps"))):
    return idempotent(f"swap:{key}", key, lambda: service.propose_swap(db(), c, body.shipment_a, body.shipment_b,
                                                                     body.why))


@app.post("/api/console/dock-events")
def c_dock_event(body: S.DockEvent, key: str | None = IK, c: dict = Depends(guard("POST /api/console/dock-events"))):
    return idempotent(f"dockevt:{key}", key, lambda: service.dock_event(db(), c, body.dock_id, body.event_type,
                                                                        body.start, body.end, body.reason))


@app.get("/api/console/alerts")
def c_alerts(c: dict = Depends(guard("GET /api/console/alerts"))):
    return service.alerts(db(), c)


@app.post("/api/console/alerts/{alert_id}/ack")
def c_alert_ack(alert_id: str, key: str | None = IK, c: dict = Depends(guard("POST /api/console/alerts/{alert_id}/ack"))):
    return idempotent(f"alert:{alert_id}", key, lambda: service.ack_alert(db(), c, alert_id))


@app.get("/api/console/metrics")
def c_metrics(detail: int = 0, c: dict = Depends(guard("GET /api/console/metrics"))):
    try:
        return _json_safe(service.metrics(db(), c, detail=bool(detail)))
    except Exception as e:  # noqa: BLE001 - show the reason on the page instead of a bare 500
        log.exception("metrics failed")
        return {"measures": {}, "gates": [], "tiers": [], "section_errors": {"metrics": f"{type(e).__name__}: {e}"[:300]}}


def _json_safe(x):
    """Metrics mixes DB rows and result files: make it strict-JSON (NaN/inf -> null, Decimal/dates -> str/float)."""
    import json
    import math

    def clean(v):
        if isinstance(v, float):
            return v if math.isfinite(v) else None
        if isinstance(v, dict):
            return {str(k): clean(i) for k, i in v.items()}
        if isinstance(v, list | tuple | set):
            return [clean(i) for i in v]
        return v

    return clean(json.loads(json.dumps(x, default=lambda o: float(o) if type(o).__name__ == "Decimal" else str(o))))


@app.get("/api/console/notifications")
def c_notifications(c: dict = Depends(guard("GET /api/console/notifications"))):
    return service.notifications(db(), c)


@app.post("/api/admin/killswitch")
def a_kill(body: S.Killswitch, key: str | None = IK, c: dict = Depends(guard("POST /api/admin/killswitch"))):
    return idempotent(f"kill:{key}", key, lambda: service.killswitch(db(), c, body.on))


@app.get("/api/admin/flags")
def a_flags(c: dict = Depends(guard("GET /api/admin/flags"))):
    return service.flags(db(), c)


@app.post("/api/admin/flags")
def a_set_flag(body: S.SetFlag, c: dict = Depends(guard("POST /api/admin/flags"))):
    return service.set_flag(db(), c, body.name, body.value)


@app.post("/api/admin/test-runs")
def a_test_create(body: S.TestRunCreate, c: dict = Depends(guard("POST /api/admin/test-runs"))):
    from gateway import testruns

    try:
        return testruns.create(db(), c, body.file_name or "upload.csv", body.csv)
    except testruns.BadFile as e:
        return problem(422, "BAD_FILE", str(e))


@app.get("/api/admin/test-runs")
def a_test_list(c: dict = Depends(guard("GET /api/admin/test-runs"))):
    from gateway import testruns

    return testruns.list_runs(db())


@app.get("/api/admin/test-runs/{run_id}")
def a_test_get(run_id: str, c: dict = Depends(guard("GET /api/admin/test-runs/{run_id}"))):
    from gateway import testruns

    try:
        return testruns.get(db(), run_id)
    except KeyError:
        return problem(404, "NOT_FOUND", "no such test run")


@app.post("/api/admin/scenario/{name}")
def a_scenario(name: str, key: str | None = IK, c: dict = Depends(guard("POST /api/admin/scenario/{name}"))):
    return idempotent(f"scn:{key}", key, lambda: service.run_scenario(db(), c, name))


# ------------------------------------------------------------------------------------------- internal (scheduler)
@app.post("/internal/sweep")
def i_sweep(c: dict = Depends(guard("POST /internal/sweep"))):
    return engine.sweep(db(), service.now_of(db()))


@app.post("/internal/contention-tick")
def i_tick(c: dict = Depends(guard("POST /internal/contention-tick"))):
    return service.contention_tick(db())


# ------------------------------------------------------------------------------------------- web app (no CloudFront)
# While CloudFront is unavailable (account verification), API Gateway is the single public entry:
# the gateway also serves the built React app (web_dist/ in the image) with the headers CloudFront would add.
_SPA = Path(__file__).resolve().parent.parent / "web_dist"
_COGNITO_DOMAIN = os.environ.get("COGNITO_DOMAIN_URL", "")
_REGION = os.environ.get("COGNITO_REGION", "ap-south-1")
_WEB_HEADERS = {
    "Content-Security-Policy": "; ".join([
        "default-src 'self'", "script-src 'self'",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com", "font-src 'self' https://fonts.gstatic.com",
        "img-src 'self' data:", f"connect-src 'self' {_COGNITO_DOMAIN} https://cognito-idp.{_REGION}.amazonaws.com".strip(),
        "frame-ancestors 'none'", "base-uri 'self'", f"form-action 'self' {_COGNITO_DOMAIN}".strip(),
    ]),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}

if (_SPA / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=_SPA / "assets"), name="assets")


@app.exception_handler(StarletteHTTPException)
async def _web_or_404(req: Request, exc: StarletteHTTPException):
    """GET on a non-API path that matched no route: serve the file from web_dist/ or the SPA's index.html."""
    path = req.url.path
    if exc.status_code == 404 and req.method == "GET" and (_SPA / "index.html").is_file() \
            and not path.startswith(("/api", "/internal")):
        f = (_SPA / path.lstrip("/")).resolve()
        if path != "/" and f.is_file() and _SPA.resolve() in f.parents:
            return FileResponse(f, headers=_WEB_HEADERS)
        return FileResponse(_SPA / "index.html", headers={**_WEB_HEADERS, "Cache-Control": "no-cache"})
    return problem(exc.status_code, "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR", str(exc.detail))


def _lambda_event(event, context):
    """EventBridge Scheduler payloads ({"job": "warm"|"sweep"|"tick"|"judge"}) arrive without HTTP."""
    job = (event or {}).get("job")
    if job == "warm":
        from agent.warm import warm_up

        return {"ok": True, **warm_up()}  # keeps this container warm; a fresh one loads everything here
    if job == "sweep":
        return engine.sweep(db(), service.now_of(db()))
    if job == "tick":
        return service.contention_tick(db())
    if job == "judge":  # online evals: the LLM judge scores a sample of live turns
        from evals import online

        return online.run(db())
    if job == "test_run":
        from gateway import testruns

        return {"run_id": event["run_id"], "status": testruns.process(db(), event["run_id"])["status"]}
    from mangum import Mangum

    return Mangum(app, lifespan="off")(event, context)


handler = _lambda_event
