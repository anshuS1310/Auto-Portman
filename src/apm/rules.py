"""Validated, data-driven policy. Rule keys are stable audit identifiers."""

from __future__ import annotations

from dataclasses import dataclass, fields
from pathlib import Path
import tomllib

from .domain import RATINGS


@dataclass(frozen=True, slots=True)
class Rules:
    version: str
    issuer_cap_bps: int
    sector_cap_bps: int
    fund_cap_bps: int
    cash_floor_bps: int
    max_order_bps: int
    daily_turnover_bps: int
    max_firm_exit_days: int
    participation_bps: int
    max_daily_loss_bps: int
    max_rate_shock_bps: int
    max_cumulative_downgrade: int
    fee_bps: int
    impact_bps: int
    min_trade_benefit_bps: int
    min_rating_by_band: tuple[str, ...]
    max_duration_by_band: tuple[int, ...]
    target_invested_bps_by_band: tuple[int, ...]
    restricted: frozenset[str]

    @classmethod
    def load(cls, path: str | Path) -> "Rules":
        with open(path, "rb") as handle:
            raw = tomllib.load(handle)
        p = raw["policy"]
        b = raw["bands"]
        expected_policy = {field.name for field in fields(cls)} - {
            "min_rating_by_band", "max_duration_by_band",
            "target_invested_bps_by_band", "restricted"}
        if set(raw) - {"policy", "bands", "restricted"} or set(p) - expected_policy:
            raise ValueError("unknown rulebook field")
        if set(b) != {"min_rating", "max_duration_bps", "target_invested_bps"}:
            raise ValueError("invalid risk-band fields")
        if set(raw.get("restricted", {})) - {"assets"}:
            raise ValueError("unknown restricted-list field")
        result = cls(
            version=str(p["version"]),
            issuer_cap_bps=int(p["issuer_cap_bps"]),
            sector_cap_bps=int(p["sector_cap_bps"]),
            fund_cap_bps=int(p["fund_cap_bps"]),
            cash_floor_bps=int(p["cash_floor_bps"]),
            max_order_bps=int(p["max_order_bps"]),
            daily_turnover_bps=int(p["daily_turnover_bps"]),
            max_firm_exit_days=int(p["max_firm_exit_days"]),
            participation_bps=int(p["participation_bps"]),
            max_daily_loss_bps=int(p["max_daily_loss_bps"]),
            max_rate_shock_bps=int(p["max_rate_shock_bps"]),
            max_cumulative_downgrade=int(p["max_cumulative_downgrade"]),
            fee_bps=int(p["fee_bps"]),
            impact_bps=int(p["impact_bps"]),
            min_trade_benefit_bps=int(p["min_trade_benefit_bps"]),
            min_rating_by_band=tuple(b["min_rating"]),
            max_duration_by_band=tuple(int(x) for x in b["max_duration_bps"]),
            target_invested_bps_by_band=tuple(int(x) for x in b["target_invested_bps"]),
            restricted=frozenset(raw.get("restricted", {}).get("assets", [])),
        )
        result.validate()
        return result

    def validate(self) -> None:
        if (len(self.min_rating_by_band) != 5 or len(self.max_duration_by_band) != 5
                or len(self.target_invested_bps_by_band) != 5):
            raise ValueError("exactly five band policies required")
        if any(r not in RATINGS for r in self.min_rating_by_band):
            raise ValueError("invalid rating in band policy")
        for name in ("issuer_cap_bps", "sector_cap_bps", "fund_cap_bps", "cash_floor_bps",
                     "max_order_bps", "daily_turnover_bps", "participation_bps"):
            value = getattr(self, name)
            if not 0 < value <= 10_000:
                raise ValueError(f"{name} must be in (0, 10000]")
        if self.cash_floor_bps + self.issuer_cap_bps > 10_000 and self.issuer_cap_bps == 10_000:
            raise ValueError("no feasible cash buffer")
        if self.max_firm_exit_days <= 0 or self.max_cumulative_downgrade < 0:
            raise ValueError("invalid cure or downgrade bound")
        targets = self.target_invested_bps_by_band
        if (any(not 0 < value < 10_000 for value in targets)
                or any(left > right for left, right in zip(targets, targets[1:]))
                or any(value > 10_000 - self.cash_floor_bps for value in targets)):
            raise ValueError("investment targets must rise by band and leave the cash floor")
        if self.fee_bps < 0 or self.impact_bps < 0 or self.min_trade_benefit_bps < 0:
            raise ValueError("negative cost parameter")
