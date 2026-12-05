"""Small, explicit value objects shared by the simulation components."""

from __future__ import annotations

from dataclasses import dataclass, field


RATINGS = ("DEFAULT", "B", "BB", "BBB", "A", "AA", "AAA", "SOV")


@dataclass(frozen=True, slots=True)
class Instrument:
    id: str
    kind: str
    issuer: str
    sector: str
    risk: int
    rating: str
    duration_bps: int
    liquidity_days: int
    daily_volume: int
    coupon_bps: int = 0
    maturity_day: int = 9999
    spread_bps: int = 25


@dataclass(frozen=True, slots=True)
class Client:
    id: str
    willingness: int
    capacity: int
    horizon_days: int
    liquidity_days: int
    drawdown_bps: int
    excluded_sectors: frozenset[str] = frozenset()
    kyc_expiry: int = 9999

    @property
    def band(self) -> int:
        return min(self.willingness, self.capacity)


@dataclass(frozen=True, slots=True)
class PendingCash:
    due_day: int
    amount: int
    event_id: str


@dataclass(slots=True)
class Account:
    client_id: str
    settled_cash: int
    holdings: dict[str, int] = field(default_factory=dict)
    receivables: list[PendingCash] = field(default_factory=list)
    payables: list[PendingCash] = field(default_factory=list)
    revision: int = 0
    daily_notional: int = 0
    daily_sides: dict[str, str] = field(default_factory=dict)
    fees_paid: int = 0
    turnover: int = 0
    deposits: int = 0
    withdrawals: int = 0
    high_water: int = 0

    def spendable_cash(self) -> int:
        return self.settled_cash - sum(item.amount for item in self.payables)

    def nav(self, prices: dict[str, int]) -> int:
        return (self.settled_cash
                + sum(item.amount for item in self.receivables)
                - sum(item.amount for item in self.payables)
                + sum(qty * prices[asset] for asset, qty in self.holdings.items()))


@dataclass(frozen=True, slots=True)
class Proposal:
    id: str
    client_id: str
    asset_id: str
    side: str
    quantity: int
    day: int
    source: str
    reason: str
    benefit_bps: int = 0


def proposal_shape_errors(proposal: Proposal) -> tuple[str, ...]:
    """Validate untrusted values before any arithmetic, lookup, or sorting."""
    if (any(type(getattr(proposal, name)) is not str or not getattr(proposal, name)
            for name in ("id", "client_id", "asset_id", "side", "source", "reason"))
            or type(proposal.quantity) is not int or proposal.quantity <= 0
            or type(proposal.day) is not int or proposal.day < 0
            or type(proposal.benefit_bps) is not int):
        return ("ORDER_INVALID",)
    if proposal.side not in {"BUY", "SELL"}:
        return ("ORDER_INVALID",)
    if proposal.side == "BUY" and proposal.source in {"CURE", "WITHDRAWAL"}:
        return ("SOURCE_SIDE_INVALID",)
    return ()


@dataclass(frozen=True, slots=True)
class Decision:
    approved: bool
    reasons: tuple[str, ...]
    account_revision: int
    firm_revision: int
    rules_version: str
    max_cost: int = 0


@dataclass(frozen=True, slots=True)
class Fill:
    id: str
    proposal_id: str
    client_id: str
    asset_id: str
    side: str
    quantity: int
    price: int
    fee: int
    day: int
    approval_account_revision: int
    approval_firm_revision: int


def rating_rank(value: str) -> int:
    try:
        return RATINGS.index(value)
    except ValueError as exc:
        raise ValueError(f"unknown rating: {value}") from exc
