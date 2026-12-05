"""Request bodies as Pydantic models: FastAPI validates every POST body against these BEFORE the handler runs, so a
malformed request (missing field, wrong type, a value outside the allowed set, text too long) is rejected with a
422 problem response and never reaches the service layer. Allowed values are a contract, not a suggestion."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Id = Field(min_length=1, max_length=64)


class _Body(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


# ---------------------------------------------------------------- auth
class DriverSignin(_Body):
    driver_id: str = Field(min_length=1, max_length=32)
    booking_code: str = Field(default="", max_length=40)


class DriverStart(DriverSignin):
    method: Literal["OTP", "PASSWORD"] = "OTP"


class DriverVerify(_Body):
    session: str = Field(min_length=1, max_length=200)
    otp: str | None = Field(default=None, pattern=r"^\d{6}$")
    password: str | None = Field(default=None, max_length=200)
    shipment_id: str | None = Field(default=None, max_length=64)


class StaffLogin(_Body):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)


class StaffVerify(_Body):
    session: str = Field(min_length=1, max_length=200)
    otp: str = Field(pattern=r"^\d{6}$")


class AdminVerify(_Body):
    session: str = Field(min_length=1, max_length=200)
    code: str = Field(pattern=r"^\d{6}$")


# ---------------------------------------------------------------- driver
class DriverMessage(_Body):
    text: str = Field(min_length=1, max_length=1000)


class LocationShare(_Body):
    status: Literal["ok", "denied", "unavailable", "error", "timeout"] = "ok"
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0)
    captured_at: str | None = Field(default=None, max_length=40)


class CallbackRequest(_Body):
    preferred_window: str | None = Field(default=None, max_length=40)


class Feedback(_Body):
    solved: bool
    reason: str | None = Field(default=None, max_length=200)


# ---------------------------------------------------------------- console
class ApprovalDecision(_Body):
    decision: Literal["approve", "reject"]
    reason: str = Field(default="", max_length=500)


class TicketDecision(_Body):
    decision: Literal["approve", "callback", "reject", "close"]
    reason: str | None = Field(default=None, max_length=500)


class CancelShipment(_Body):
    reason: str | None = Field(default=None, max_length=500)


class StaffPreview(_Body):
    text_en: str = Field(min_length=1, max_length=1000)


class StaffSend(_Body):
    preview_id: str = Id


class AssistForm(_Body):
    model_config = ConfigDict(extra="allow", str_strip_whitespace=True)  # the extracted form round-trips as is
    eta: str | None = Field(default=None, max_length=40)
    confidence: Literal["HIGH", "MEDIUM", "LOW"] = "MEDIUM"
    latest_finish: str | None = Field(default=None, max_length=40)


class AssistExplain(_Body):
    offer_ids: list[str] = Field(default_factory=list, max_length=10)


class AssistBook(_Body):
    offer_id: str = Id
    override_reason: str | None = Field(default=None, max_length=500)


class EtaOverride(_Body):
    shipment_id: str = Id
    eta: str = Field(min_length=16, max_length=40)
    source: Literal["OPS_OVERRIDE", "WAREHOUSE_ESTIMATE"] = "OPS_OVERRIDE"
    reason: str = Field(default="", max_length=500)


class Swap(_Body):
    shipment_a: str = Id
    shipment_b: str = Id
    why: str = Field(default="", max_length=500)


class DockEvent(_Body):
    dock_id: str = Id
    event_type: Literal["MAINTENANCE", "BREAKDOWN", "CAPACITY_REDUCTION", "REOPENED", "MANUAL_BLOCK"]
    start: str = Field(min_length=16, max_length=40)
    end: str | None = Field(default=None, max_length=40)
    reason: str = Field(default="", max_length=500)


# ---------------------------------------------------------------- admin
class Killswitch(_Body):
    on: bool


class SetFlag(_Body):
    name: str = Field(min_length=1, max_length=64)
    value: str = Field(default="", max_length=500)


class TestRunCreate(_Body):
    file_name: str = Field(default="upload.csv", max_length=200)
    csv: str = Field(min_length=1, max_length=2_000_000)
