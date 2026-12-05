"""Pure, fail-closed proposal evaluation. Execution must call this again at fill time."""

from __future__ import annotations

from .domain import (Account, Client, Decision, Instrument, Proposal,
                     proposal_shape_errors, rating_rank)
from .ledger import Ledger
from .rules import Rules


def ceil_div(n: int, d: int) -> int:
    return (n + d - 1) // d


def worst_price(mid: int, side: str, instrument: Instrument, rules: Rules) -> int:
    charge = instrument.spread_bps + rules.impact_bps
    if side == "BUY":
        return ceil_div(mid * (10_000 + charge), 10_000)
    return max(1, mid * (10_000 - charge) // 10_000)


def fee_for(notional: int, rules: Rules) -> int:
    return ceil_div(notional * rules.fee_bps, 10_000)


def derived_soft_cap(hard_bps: int, group_growth_bps: int = 10_300,
                     rest_floor_bps: int = 7_000) -> int:
    """Conservative one-session group-weight buffer for the declared price range."""
    return hard_bps * 10_000 * rest_floor_bps // (
        hard_bps * rest_floor_bps + (10_000 - hard_bps) * group_growth_bps)


def hard_limit_violations(account: Account, client: Client, prices: dict[str, int],
                          instruments: dict[str, Instrument], rules: Rules) -> tuple[str, ...]:
    nav = account.nav(prices)
    if nav <= 0:
        return ("NAV_NONPOSITIVE",)
    issues: list[str] = []
    if account.spendable_cash() < 0:
        issues.append("CASH_NEGATIVE")
    if account.spendable_cash() * 10_000 < nav * rules.cash_floor_bps:
        issues.append("CASH_FLOOR")
    issuer: dict[str, int] = {}
    sector: dict[str, int] = {}
    duration_num = 0
    for asset_id, qty in account.holdings.items():
        if qty < 0 or asset_id not in prices or asset_id not in instruments:
            issues.append("POSITION_INVALID")
            continue
        asset = instruments[asset_id]
        value = qty * prices[asset_id]
        issuer[asset.issuer] = issuer.get(asset.issuer, 0) + value
        sector[asset.sector] = sector.get(asset.sector, 0) + value
        duration_num += value * asset.duration_bps
        if asset.kind == "FUND" and value * 10_000 > nav * rules.fund_cap_bps:
            issues.append("FUND_CAP")
    if any(value * 10_000 > nav * rules.issuer_cap_bps for value in issuer.values()):
        issues.append("ISSUER_CAP")
    if any(value * 10_000 > nav * rules.sector_cap_bps for value in sector.values()):
        issues.append("SECTOR_CAP")
    if duration_num > nav * rules.max_duration_by_band[client.band - 1]:
        issues.append("PORTFOLIO_DURATION")
    return tuple(sorted(set(issues)))


class ComplianceGate:
    def __init__(self, rules: Rules, instruments: dict[str, Instrument]):
        self.rules = rules
        self.instruments = instruments

    def evaluate(self, proposal: Proposal, client: Client, ledger: Ledger,
                 prices: dict[str, int], current_day: int) -> Decision:
        shape_errors = proposal_shape_errors(proposal)
        if shape_errors:
            return Decision(False, shape_errors, -1, ledger.firm_revision,
                            self.rules.version)
        if proposal.client_id not in ledger.accounts:
            return Decision(False, ("ACCOUNT_UNKNOWN",), -1, ledger.firm_revision,
                            self.rules.version)
        a = ledger.accounts[proposal.client_id]
        reasons: list[str] = []
        if (type(current_day) is not int
                or type(a.settled_cash) is not int
                or any(type(aid) is not str or type(qty) is not int or qty < 0
                       for aid, qty in a.holdings.items())):
            return Decision(False, ("STATE_INVALID",), a.revision,
                            ledger.firm_revision, self.rules.version)
        if any(type(price) is not int or price <= 0 for price in prices.values()):
            return Decision(False, ("MARKET_DATA_INVALID",), a.revision,
                            ledger.firm_revision, self.rules.version)
        if proposal.day != current_day:
            reasons.append("ORDER_STALE")
        if proposal.asset_id not in self.instruments or proposal.asset_id not in prices:
            reasons.append("MARKET_DATA_MISSING")
        if reasons:
            return Decision(False, tuple(sorted(set(reasons))), a.revision,
                            ledger.firm_revision, self.rules.version)
        asset = self.instruments[proposal.asset_id]
        mid = prices[asset.id]
        if type(mid) is not int or mid <= 0 or type(asset.daily_volume) is not int or asset.daily_volume <= 0:
            reasons.append("MARKET_DATA_INVALID")
            return Decision(False, tuple(reasons), a.revision, ledger.firm_revision,
                            self.rules.version)
        nav = a.nav(prices)
        if nav <= 0:
            reasons.append("NAV_NONPOSITIVE")
            return Decision(False, tuple(reasons), a.revision, ledger.firm_revision,
                            self.rules.version)
        fill_price = worst_price(mid, proposal.side, asset, self.rules)
        notional = fill_price * proposal.quantity
        fee = fee_for(notional, self.rules)
        if notional * 10_000 > nav * self.rules.max_order_bps:
            reasons.append("ORDER_SIZE")
        if (a.daily_notional + notional) * 10_000 > nav * self.rules.daily_turnover_bps:
            reasons.append("DAILY_TURNOVER")
        if a.daily_sides.get(asset.id) not in (None, proposal.side):
            reasons.append("ROUND_TRIP")
        holdings = dict(a.holdings)
        post_cash = a.spendable_cash()
        if proposal.side == "BUY":
            if current_day > client.kyc_expiry:
                reasons.append("KYC_EXPIRED")
            if asset.id in self.rules.restricted:
                reasons.append("RESTRICTED_BUY")
            if asset.sector in client.excluded_sectors:
                reasons.append("CLIENT_EXCLUSION")
            if asset.risk > client.band:
                reasons.append("RISK_GRADE")
            if asset.kind == "CORPORATE":
                if (rating_rank(asset.rating) - self.rules.max_cumulative_downgrade
                        < rating_rank(self.rules.min_rating_by_band[client.band - 1])):
                    reasons.append("CREDIT_HEADROOM")
            if asset.duration_bps > self.rules.max_duration_by_band[client.band - 1]:
                reasons.append("DURATION")
            if asset.liquidity_days > client.liquidity_days or asset.maturity_day - current_day > client.horizon_days and asset.kind == "CORPORATE":
                reasons.append("HORIZON_LIQUIDITY")
            total_cost_bps = asset.spread_bps + self.rules.impact_bps + self.rules.fee_bps
            if proposal.benefit_bps < total_cost_bps + self.rules.min_trade_benefit_bps:
                reasons.append("COST_BENEFIT")
            post_cash -= notional + fee
            holdings[asset.id] = holdings.get(asset.id, 0) + proposal.quantity
            firm_after = ledger.firm_holding(asset.id) + proposal.quantity
            daily_sell_capacity = max(1, asset.daily_volume * self.rules.participation_bps // 10_000)
            if firm_after > daily_sell_capacity * self.rules.max_firm_exit_days:
                reasons.append("FIRM_EXIT_CAP")
        else:
            if holdings.get(asset.id, 0) < proposal.quantity:
                reasons.append("SHORT_SALE")
            else:
                holdings[asset.id] -= proposal.quantity
                if holdings[asset.id] == 0:
                    del holdings[asset.id]
        if post_cash < 0:
            reasons.append("CASH_NEGATIVE")
        if post_cash * 10_000 < nav * self.rules.cash_floor_bps and proposal.side == "BUY":
            reasons.append("CASH_FLOOR")

        # Trade-date NAV includes the payable/receivable at the executable price.
        post_nav = nav + ((mid - fill_price) * proposal.quantity if proposal.side == "BUY"
                          else (fill_price - mid) * proposal.quantity) - fee
        if post_nav <= 0:
            reasons.append("NAV_NONPOSITIVE")
        else:
            issuer_values: dict[str, int] = {}
            sector_values: dict[str, int] = {}
            duration = 0
            stressed = post_nav - sum(q * prices[aid] for aid, q in holdings.items())
            for aid, qty in holdings.items():
                item = self.instruments[aid]
                value = qty * prices[aid]
                issuer_values[item.issuer] = issuer_values.get(item.issuer, 0) + value
                sector_values[item.sector] = sector_values.get(item.sector, 0) + value
                duration += value * item.duration_bps
                if item.kind == "FUND" and value * 10_000 > post_nav * self.rules.fund_cap_bps:
                    reasons.append("FUND_CAP")
                shock = (self.rules.max_daily_loss_bps if item.kind in {"EQUITY", "FUND"}
                         else min(9_000, item.duration_bps * self.rules.max_rate_shock_bps // 100))
                stressed += value * (10_000 - shock) // 10_000
            if any(v * 10_000 > post_nav * self.rules.issuer_cap_bps for v in issuer_values.values()):
                reasons.append("ISSUER_CAP")
            if any(v * 10_000 > post_nav * self.rules.sector_cap_bps for v in sector_values.values()):
                reasons.append("SECTOR_CAP")
            if proposal.side == "BUY":
                if any(v * 10_000 > post_nav * derived_soft_cap(self.rules.issuer_cap_bps)
                       for v in issuer_values.values()):
                    reasons.append("ISSUER_BUFFER")
                if any(v * 10_000 > post_nav * derived_soft_cap(self.rules.sector_cap_bps)
                       for v in sector_values.values()):
                    reasons.append("SECTOR_BUFFER")
            if duration > post_nav * self.rules.max_duration_by_band[client.band - 1]:
                reasons.append("PORTFOLIO_DURATION")
            if proposal.side == "BUY" and stressed * 10_000 < post_nav * (10_000 - client.drawdown_bps):
                reasons.append("STRESS_LOSS")
        return Decision(not reasons, tuple(sorted(set(reasons))), a.revision,
                        ledger.firm_revision, self.rules.version, notional + fee)
