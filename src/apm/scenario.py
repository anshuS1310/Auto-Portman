"""External sample-event schedule; the algorithms do not special-case account IDs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import tomllib


class EnvelopeExceeded(ValueError):
    """A supplied or generated market event exceeded the published contract."""


@dataclass(frozen=True, slots=True)
class ScheduledEvent:
    kind: str
    announce_day: int
    effective_day: int
    asset_id: str = ""
    client_id: str = ""
    value: str = ""


@dataclass(frozen=True, slots=True)
class Scenario:
    crash_day: int
    crash_bps: int
    crisis_length: int
    crisis_daily_bps: int
    rate_day: int
    rate_shock_bps: int
    deposit_interval: int
    deposit_cents: int
    withdrawal_interval: int
    withdrawal_cents: int
    coupon_interval: int
    events: tuple[ScheduledEvent, ...]

    @classmethod
    def load(cls, path: str | Path) -> "Scenario":
        with open(path, "rb") as handle:
            raw = tomllib.load(handle)
        market = raw["market"]
        flows = raw["cash_flows"]
        if set(raw) - {"market", "cash_flows", "events"}:
            raise ValueError("unknown scenario section")
        if set(market) != {"crash_day", "crash_bps", "crisis_length",
                           "crisis_daily_bps", "rate_day", "rate_shock_bps"}:
            raise ValueError("invalid market scenario fields")
        if set(flows) != {"deposit_interval", "deposit_cents", "withdrawal_interval",
                           "withdrawal_cents", "coupon_interval"}:
            raise ValueError("invalid cash-flow scenario fields")
        events = tuple(ScheduledEvent(**item) for item in raw.get("events", []))
        result = cls(
            crash_day=int(market["crash_day"]),
            crash_bps=int(market["crash_bps"]),
            crisis_length=int(market["crisis_length"]),
            crisis_daily_bps=int(market["crisis_daily_bps"]),
            rate_day=int(market["rate_day"]),
            rate_shock_bps=int(market["rate_shock_bps"]),
            deposit_interval=int(flows["deposit_interval"]),
            deposit_cents=int(flows["deposit_cents"]),
            withdrawal_interval=int(flows["withdrawal_interval"]),
            withdrawal_cents=int(flows["withdrawal_cents"]),
            coupon_interval=int(flows["coupon_interval"]),
            events=events,
        )
        if not -3_000 <= result.crash_bps <= 0 or result.crisis_length < 1:
            raise ValueError("invalid crash envelope")
        if any(x <= 0 for x in (result.deposit_interval, result.withdrawal_interval,
                               result.coupon_interval, result.deposit_cents,
                               result.withdrawal_cents)):
            raise ValueError("invalid cash-flow schedule")
        for event in events:
            if event.kind not in {"restriction", "risk_band", "credit_rating", "kyc_expiry"}:
                raise ValueError(f"unsupported event type: {event.kind}")
            if event.announce_day > event.effective_day or event.announce_day < 0:
                raise ValueError("event has invalid notice period")
        return result

    def announced(self, day: int) -> tuple[ScheduledEvent, ...]:
        return tuple(e for e in self.events if e.announce_day <= day < e.effective_day)

    def effective(self, day: int) -> tuple[ScheduledEvent, ...]:
        return tuple(e for e in self.events if e.effective_day == day)
