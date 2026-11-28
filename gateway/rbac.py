"""Deny-by-default RBAC from config/rbac.yaml, plus scope checks (own trip, facility)."""
from __future__ import annotations

from common.config import load


class Forbidden(Exception):
    def __init__(self, detail="Not allowed."):
        super().__init__(detail)
        self.detail = detail


def rule(route: str) -> dict:
    r = load("rbac")["routes"].get(route)
    if r is None:
        raise Forbidden(f"route not in rbac.yaml: {route}")  # deny by default
    return r


def authorize(route: str, claims: dict | None, facility_id: str | None = None) -> None:
    r = rule(route)
    if "public" in r["roles"]:
        return
    if not claims or claims.get("role") not in r["roles"]:
        raise Forbidden()
    if r.get("scope") == "facility" and facility_id is not None:
        facs = claims.get("facility_ids") or []
        if "*" not in facs and facility_id not in facs:
            raise Forbidden("Outside your facility.")


def facility_filter(claims: dict) -> list[str] | None:
    """None = all facilities (admin / '*'); else the list a coordinator may see."""
    facs = claims.get("facility_ids") or []
    return None if "*" in facs else facs
