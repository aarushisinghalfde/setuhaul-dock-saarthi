"""Route coverage (deny by default) and the role matrix. Parses gateway/main.py so it runs without FastAPI."""
import re
from pathlib import Path

import pytest

from common.config import load
from gateway import rbac

MAIN = Path(__file__).resolve().parent.parent / "gateway" / "main.py"


def declared_routes() -> set[str]:
    src = MAIN.read_text(encoding="utf-8")
    return {f"{m.upper()} {p}" for m, p in re.findall(r'@app\.(get|post|put|delete|patch)\("([^"]+)"', src)}


def test_every_route_is_in_rbac_and_vice_versa():
    yaml_routes = set(load("rbac")["routes"])
    assert declared_routes() - yaml_routes == set(), "route missing from rbac.yaml"
    assert yaml_routes - declared_routes() == set(), "rbac.yaml lists a route the app does not serve"


def test_every_route_uses_its_own_guard():
    src = MAIN.read_text(encoding="utf-8")
    for m, p in re.findall(r'@app\.(get|post)\("([^"]+)"', src):
        block = src.split(f'@app.{m}("{p}")', 1)[1].split("@app.", 1)[0]
        if p == "/api/health":
            continue
        assert f'guard("{m.upper()} {p}")' in block, f"{m.upper()} {p} does not call its own guard"


def test_unknown_route_denied():
    with pytest.raises(rbac.Forbidden):
        rbac.authorize("GET /api/secret", {"role": "admin", "facility_ids": ["*"]})


DRIVER = {"role": "driver", "sub": "driver:DRV006", "driver_id": "DRV006", "shipment_id": "SHP1006"}
COORD_JAI = {"role": "coordinator", "sub": "staff:neha", "facility_ids": ["FAC-JAI-01"]}
COORD_GGN = {"role": "coordinator", "sub": "staff:rohit", "facility_ids": ["FAC-GGN-01"]}
SM = {"role": "shift_manager", "sub": "staff:anita", "facility_ids": ["FAC-JAI-01"]}
ADMIN = {"role": "admin", "sub": "staff:admin", "facility_ids": ["*"]}


@pytest.mark.parametrize("route,who,ok", [
    ("POST /api/driver/messages", DRIVER, True), ("POST /api/driver/messages", COORD_JAI, False),
    ("GET /api/console/overview", DRIVER, False), ("GET /api/console/overview", COORD_JAI, True),
    ("POST /api/console/dock-events", COORD_JAI, False), ("POST /api/console/dock-events", SM, True),
    ("GET /api/console/tickets", ADMIN, True), ("POST /api/console/approvals/{approval_id}/decide", ADMIN, True),
    ("GET /api/console/metrics", ADMIN, True), ("GET /api/console/turns", ADMIN, True),
    ("GET /api/admin/flags", COORD_JAI, False), ("GET /api/admin/flags", SM, False), ("GET /api/admin/flags", DRIVER, False),
    ("GET /api/console/tickets", DRIVER, False),
    ("POST /api/admin/killswitch", COORD_JAI, False), ("POST /api/admin/killswitch", SM, True),
    ("POST /api/admin/scenario/{name}", SM, False), ("POST /api/admin/scenario/{name}", ADMIN, True),
    ("POST /internal/sweep", ADMIN, False), ("POST /api/driver/messages", None, False),
])
def test_role_matrix(route, who, ok):
    if ok:
        rbac.authorize(route, who)
    else:
        with pytest.raises(rbac.Forbidden):
            rbac.authorize(route, who)


def test_facility_scope():
    rbac.authorize("GET /api/console/timeline", COORD_JAI, "FAC-JAI-01")
    with pytest.raises(rbac.Forbidden):
        rbac.authorize("GET /api/console/timeline", COORD_GGN, "FAC-JAI-01")
    rbac.authorize("GET /api/console/metrics", ADMIN, "FAC-JAI-01")     # admin: everything staff sees ...
    rbac.authorize("GET /api/console/timeline", ADMIN, "FAC-JAI-01")
    with pytest.raises(rbac.Forbidden):
        rbac.authorize("GET /api/admin/flags", COORD_JAI, None)          # ... staff never see the admin extras


def test_ssm_secret_loader_is_noop_locally(monkeypatch):
    from common.secrets import load_ssm_secrets

    for k in ("DATABASE_URL_SSM_PARAM", "OPENROUTER_API_KEY_SSM_PARAM", "REDIS_URL_SSM_PARAM",
              "LANGSMITH_API_KEY_SSM_PARAM", "CLOUDFRONT_SECRET_SSM_PARAM"):
        monkeypatch.delenv(k, raising=False)
    assert load_ssm_secrets() == []


def test_cognito_trigger_flow_without_aws():
    from gateway import cognito_triggers as ct

    ev = {"request": {"session": []}, "response": {}}
    assert ct.define_auth_challenge(ev, None)["response"]["challengeName"] == "CUSTOM_CHALLENGE"
    ev = {"request": {"session": [{"challengeResult": True}]}, "response": {}}
    assert ct.define_auth_challenge(ev, None)["response"]["issueTokens"] is True
    # the challenge carries no secret; an empty answer is refused without touching the DB (nonce flow: test_auth.py)
    ch = ct.create_auth_challenge({"request": {}, "response": {}}, None)["response"]
    assert ch["publicChallengeParameters"] == {"challenge": "HANDOFF"} and ch["privateChallengeParameters"] == {}
    ok = ct.verify_auth_challenge_response({"userName": "DRV006", "request": {"challengeAnswer": ""}, "response": {}}, None)
    assert ok["response"]["answerCorrect"] is False


def test_local_token_issuer_refuses_to_run_in_the_cloud(monkeypatch):
    from common.settings import Settings

    monkeypatch.setenv("APP_ENV", "aws")
    monkeypatch.delenv("AUTH_MODE", raising=False)
    assert Settings().auth_mode == "cognito"  # AgentCore / triggers get Cognito by default
    monkeypatch.setenv("AUTH_MODE", "local")
    with pytest.raises(RuntimeError):
        Settings()
