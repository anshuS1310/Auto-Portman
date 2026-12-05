"""Seeded market, role-separated proposers, and deterministic daily orchestration."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, replace
import json
from pathlib import Path
import statistics
import time

from .domain import Client, Fill, Instrument, Proposal, proposal_shape_errors, rating_rank
from .gate import ComplianceGate, derived_soft_cap, fee_for, hard_limit_violations, worst_price
from .ledger import Ledger
from .rules import Rules
from .scenario import EnvelopeExceeded, Scenario, ScheduledEvent


class IntegerRandom:
    def __init__(self, seed: int) -> None:
        self.state = seed & ((1 << 64) - 1) or 1

    def next(self) -> int:
        x = self.state
        x ^= (x << 13) & ((1 << 64) - 1)
        x ^= x >> 7
        x ^= (x << 17) & ((1 << 64) - 1)
        self.state = x & ((1 << 64) - 1)
        return self.state


def rounded_div(numerator: int, denominator: int) -> int:
    """Integer half-away-from-zero rounding avoids systematic floor drift."""
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    if numerator < 0:
        return -((-numerator + denominator // 2) // denominator)
    return (numerator + denominator // 2) // denominator


def total_return_bps(start_price: int, end_price: int, coupon_per_lot: int = 0) -> int:
    if start_price <= 0:
        raise ValueError("start price must be positive")
    return rounded_div((end_price + coupon_per_lot - start_price) * 10_000,
                       start_price)


def make_universe() -> dict[str, Instrument]:
    universe: dict[str, Instrument] = {}
    for i in range(5):
        aid = f"GOV{i:02d}"
        universe[aid] = Instrument(aid, "SOVEREIGN", "SOVEREIGN", "SOVEREIGN",
                                   1, "SOV", 50 + i * 35, 1, 20_000,
                                   coupon_bps=250 + i * 25, maturity_day=1500 + i * 100,
                                   spread_bps=5)
    ratings = ("AAA", "AAA", "AA", "AA", "A", "AAA", "A", "BBB", "AA", "AAA",
               "BBB", "AA", "A", "AAA", "BBB")
    for i in range(15):
        aid = f"BND{i:02d}"
        risk = 2 if ratings[i] == "AAA" else 3 if ratings[i] == "AA" else 4 if ratings[i] == "A" else 5
        universe[aid] = Instrument(aid, "CORPORATE", f"ISSUER{i:02d}",
                                   ("FINANCE", "INDUSTRIAL", "UTILITY")[i % 3],
                                   risk, ratings[i], 100 + (i % 4) * 55, 2 + i % 3,
                                   8_000, coupon_bps=400 + i * 20,
                                   maturity_day=900 + i * 40, spread_bps=15 + i % 5)
    for i in range(10):
        aid = f"EQ{i:02d}"
        universe[aid] = Instrument(aid, "EQUITY", f"EQISSUER{i:02d}",
                                   ("TECH", "HEALTH", "CONSUMER", "ENERGY")[i % 4],
                                   3 + i % 3, "SOV", 0, 1, 20_000,
                                   spread_bps=12 + i % 5)
    for i in range(5):
        aid = f"FND{i:02d}"
        universe[aid] = Instrument(aid, "FUND", f"FUND{i:02d}", "DIVERSIFIED",
                                   2 + i % 3, "SOV", 0, 1, 20_000,
                                   spread_bps=8)
    return universe


def make_clients(count: int) -> dict[str, Client]:
    result: dict[str, Client] = {}
    for i in range(count):
        band = i % 5 + 1
        cid = f"C{i:03d}"
        result[cid] = Client(cid, band, band, 1200 + band * 100,
                             2 + band, 900 + band * 550,
                             frozenset({"ENERGY"}) if i % 13 == 0 else frozenset())
    return result


class Market:
    def __init__(self, instruments: dict[str, Instrument], seed: int,
                 scenario: Scenario) -> None:
        self.instruments = instruments
        self.random = IntegerRandom(seed)
        self.scenario = scenario
        self.prices = {aid: 10_000 + i * 71 for i, aid in enumerate(sorted(instruments))}
        self.initial_prices = dict(self.prices)

    def advance(self, day: int, override: dict[str, int] | None = None) -> dict[str, int]:
        if override is not None:
            if set(override) != set(self.instruments) or any(
                    type(v) is not int or v <= 0 for v in override.values()):
                raise ValueError("external price snapshot must contain every asset at a positive integer price")
            if day > 0:
                for aid, price in override.items():
                    prior = self.prices[aid]
                    coupon = (self.instruments[aid].coupon_bps // 4
                              if day % self.scenario.coupon_interval == 0 else 0)
                    if price < max(1, prior * 7_000 // 10_000 - coupon) or price > prior * 10_300 // 10_000 + 1:
                        raise EnvelopeExceeded(f"day {day} asset {aid}: external price outside envelope")
            self.prices = dict(override)
            if day == 0:
                self.initial_prices = dict(override)
            return dict(override)
        updated: dict[str, int] = {}
        for aid in sorted(self.instruments):
            asset = self.instruments[aid]
            common = int(self.random.next() % 61) - 30
            idiosyncratic = int(self.random.next() % 81) - 40
            move = common + idiosyncratic
            if day == self.scenario.crash_day and asset.kind in {"EQUITY", "FUND"}:
                move += self.scenario.crash_bps
            elif (self.scenario.crash_day < day
                  < self.scenario.crash_day + self.scenario.crisis_length
                  and asset.kind in {"EQUITY", "FUND"}):
                move += self.scenario.crisis_daily_bps
            if day == self.scenario.rate_day and asset.kind in {"SOVEREIGN", "CORPORATE"}:
                move -= asset.duration_bps * self.scenario.rate_shock_bps // 100
            # Bounded, integer-only prices keep replay portable.
            if not -3_000 <= move <= 300:
                raise EnvelopeExceeded(f"day {day} asset {aid}: market shock {move} bps outside envelope")
            new_price = max(1, rounded_div(self.prices[aid] * (10_000 + move), 10_000))
            if day > 0 and day % self.scenario.coupon_interval == 0 and asset.coupon_bps:
                new_price = max(1, new_price - asset.coupon_bps // 4)
            updated[aid] = new_price
        self.prices = updated
        return dict(updated)


class ResearchAgent:
    def score(self, asset: Instrument, price: int, initial_price: int) -> int:
        momentum = (price - initial_price) * 10_000 // initial_price
        carry = asset.coupon_bps if asset.kind in {"CORPORATE", "SOVEREIGN"} else 0
        return 100 + min(150, max(-150, momentum // 20)) + carry // 20


class RiskAgent:
    def allow_risk(self, client: Client, nav: int, high_water: int) -> int:
        if high_water > 0 and (high_water - nav) * 10_000 > high_water * client.drawdown_bps * 7 // 10:
            return max(1, client.band - 1)
        return client.band


class ConstructionAgent:
    def __init__(self, research: ResearchAgent, risk: RiskAgent) -> None:
        self.research = research
        self.risk = risk

    def propose(self, day: int, client: Client, ledger: Ledger, market: Market,
                rules: Rules, sequence: int) -> Proposal | None:
        a = ledger.accounts[client.id]
        nav = a.nav(market.prices)
        if nav <= 0 or day > client.kyc_expiry:
            return None
        risk_ceiling = self.risk.allow_risk(client, nav, a.high_water)
        invested = sum(q * market.prices[aid] for aid, q in a.holdings.items())
        target_bps = rules.target_invested_bps_by_band[client.band - 1]
        if invested * 10_000 >= nav * (target_bps - 100):
            return None
        candidates: list[tuple[int, str]] = []
        for aid in sorted(market.instruments):
            asset = market.instruments[aid]
            if asset.risk > risk_ceiling or aid in rules.restricted:
                continue
            if asset.sector in client.excluded_sectors:
                continue
            owned_value = a.holdings.get(aid, 0) * market.prices[aid]
            score = (self.research.score(asset, market.prices[aid], market.initial_prices[aid])
                     - owned_value * 10_000 // nav)
            candidates.append((score, aid))
        if not candidates:
            return None
        candidates.sort(key=lambda row: (-row[0], row[1]))
        aid = candidates[0][1]
        buy_budget = min(nav * min(rules.max_order_bps, 400) // 10_000,
                         nav * target_bps // 10_000 - invested)
        if buy_budget < market.prices[aid]:
            return None
        qty = buy_budget // market.prices[aid]
        return Proposal(f"P{day:04d}-{client.id}-{sequence}", client.id, aid, "BUY",
                        qty, day, "CONSTRUCTION", "target allocation and research signal", 150)


class RebalanceAgent:
    def __init__(self, risk: RiskAgent) -> None:
        self.risk = risk

    def propose_cure(self, day: int, client: Client, ledger: Ledger, market: Market,
                     rules: Rules, announced: tuple[ScheduledEvent, ...],
                     sequence: int) -> Proposal | None:
        a = ledger.accounts[client.id]
        for aid in sorted(a.holdings):
            item = market.instruments[aid]
            announced_problem = False
            for event in announced:
                if event.kind == "restriction" and event.asset_id == aid:
                    announced_problem = True
                elif (event.kind == "risk_band" and event.client_id == client.id
                      and item.risk > int(event.value)):
                    announced_problem = True
                elif (event.kind == "credit_rating" and event.asset_id == aid
                      and item.kind == "CORPORATE"
                      and rating_rank(event.value) - rules.max_cumulative_downgrade
                      < rating_rank(rules.min_rating_by_band[client.band - 1])):
                    announced_problem = True
            if aid in rules.restricted or item.risk > client.band or announced_problem:
                qty = min(a.holdings[aid], max(1, a.nav(market.prices) * rules.max_order_bps
                                               // (10_000 * market.prices[aid])))
                return Proposal(f"C{day:04d}-{client.id}-{sequence}", client.id, aid,
                                "SELL", qty, day, "CURE", "sell restricted or unsuitable holding")
        nav = a.nav(market.prices)
        if nav > 0:
            risk_ceiling = self.risk.allow_risk(client, nav, a.high_water)
            if risk_ceiling < client.band:
                for aid in sorted(a.holdings):
                    if market.instruments[aid].risk > risk_ceiling:
                        qty = min(a.holdings[aid], max(1, nav * rules.max_order_bps
                                                       // (10_000 * market.prices[aid])))
                        return Proposal(f"RISK{day:04d}-{client.id}-{sequence}", client.id,
                                        aid, "SELL", qty, day, "RISK",
                                        "observed drawdown approached tolerance")
            for aid in sorted(a.holdings):
                item = market.instruments[aid]
                value = sum(q * market.prices[other] for other, q in a.holdings.items()
                            if market.instruments[other].issuer == item.issuer)
                if value * 10_000 > nav * derived_soft_cap(rules.issuer_cap_bps):
                    excess = value - nav * derived_soft_cap(rules.issuer_cap_bps) // 10_000
                    qty = min(a.holdings[aid], max(1,
                              (excess + market.prices[aid] - 1) // market.prices[aid]))
                    return Proposal(f"C{day:04d}-{client.id}-{sequence}", client.id,
                                    aid, "SELL", qty, day, "CURE", "issuer soft-buffer drift")
        return None

    def propose_withdrawal_sell(self, day: int, client: Client, ledger: Ledger,
                                market: Market, rules: Rules, amount_due: int,
                                sequence: int) -> Proposal | None:
        account = ledger.accounts[client.id]
        nav = account.nav(market.prices)
        shortfall = amount_due + nav * rules.cash_floor_bps // 10_000 - account.spendable_cash()
        if shortfall <= 0 or nav <= 0:
            return None
        ranked = sorted(account.holdings, key=lambda aid: (
            market.instruments[aid].liquidity_days,
            market.instruments[aid].spread_bps,
            market.instruments[aid].risk, aid))
        for aid in ranked:
            price = market.prices[aid]
            order_limit = nav * rules.max_order_bps // (10_000 * price)
            qty = min(account.holdings[aid], order_limit,
                      max(1, (shortfall + price - 1) // price))
            if qty > 0:
                return Proposal(f"WSELL{day:04d}-{client.id}-{sequence}", client.id,
                                aid, "SELL", qty, day, "WITHDRAWAL",
                                "raise settled cash for pending withdrawal")
        return None

    def propose_rebalance(self, day: int, client: Client, ledger: Ledger,
                          market: Market, rules: Rules, sequence: int) -> Proposal | None:
        account = ledger.accounts[client.id]
        nav = account.nav(market.prices)
        if nav <= 0:
            return None
        invested = sum(qty * market.prices[aid] for aid, qty in account.holdings.items())
        target_bps = rules.target_invested_bps_by_band[client.band - 1]
        if invested * 10_000 <= nav * (target_bps + 100):
            return None
        excess = invested - nav * target_bps // 10_000
        ranked = sorted(account.holdings,
                        key=lambda aid: (-account.holdings[aid] * market.prices[aid], aid))
        for aid in ranked:
            price = market.prices[aid]
            qty = min(account.holdings[aid],
                      max(1, (excess + price - 1) // price),
                      nav * rules.max_order_bps // (10_000 * price))
            if qty > 0:
                return Proposal(f"REB{day:04d}-{client.id}-{sequence}", client.id,
                                aid, "SELL", qty, day, "REBALANCE",
                                f"restore band {client.band} invested target")
        return None


def prorata(orders: list[tuple[Proposal, int]], capacity: int, day: int) -> list[tuple[Proposal, int]]:
    orders = sorted(orders, key=lambda row: (row[0].client_id, row[0].id))
    total = sum(qty for _, qty in orders)
    if total <= capacity:
        return orders
    allocated = [(order, qty * capacity // total) for order, qty in orders]
    remaining = capacity - sum(q for _, q in allocated)
    order_idx = sorted(range(len(orders)), key=lambda i: ((i + day) % len(orders), orders[i][0].client_id))
    for i in order_idx:
        if remaining == 0:
            break
        if allocated[i][1] < orders[i][1]:
            allocated[i] = (allocated[i][0], allocated[i][1] + 1)
            remaining -= 1
    return [(order, qty) for order, qty in allocated if qty > 0]


def percentile(values: list[int], percent: int) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, (len(ordered) - 1) * percent // 100)]


def run_simulation(rules_path: str | Path, accounts: int = 50, sessions: int = 504,
                   seed: int = 2026, audit=None,
                   scenario_path: str | Path = "scenarios/default.toml",
                   proposals_path: str | Path | None = None,
                   clients_path: str | Path | None = None,
                   prices_path: str | Path | None = None) -> dict:
    rules = Rules.load(rules_path)
    scenario = Scenario.load(scenario_path)
    instruments = make_universe()
    if clients_path is None:
        clients = make_clients(accounts)
    else:
        raw_clients = json.loads(Path(clients_path).read_text(encoding="utf-8"))
        if not isinstance(raw_clients, list) or len(raw_clients) != accounts:
            raise ValueError("client file must be an array matching --accounts")
        clients = {}
        for raw_client in raw_clients:
            raw_client["excluded_sectors"] = frozenset(raw_client.get("excluded_sectors", []))
            client = Client(**raw_client)
            if not 1 <= client.willingness <= 5 or not 1 <= client.capacity <= 5:
                raise ValueError("client risk band outside 1..5")
            if client.id in clients:
                raise ValueError("duplicate client id")
            clients[client.id] = client
    initial_bands = {cid: clients[cid].band for cid in clients}
    market = Market(instruments, seed, scenario)
    baseline_coupons = {aid: 0 for aid in instruments}
    ledger = Ledger()
    gate = ComplianceGate(rules, instruments)
    risk_agent = RiskAgent()
    constructor = ConstructionAgent(ResearchAgent(), risk_agent)
    rebalancer = RebalanceAgent(risk_agent)
    external_orders: dict[int, list[Proposal]] = defaultdict(list)
    input_rejections: list[dict] = []
    seen_proposal_ids: set[str] = set()
    external_prices: dict[int, dict[str, int]] = {}
    if prices_path is not None:
        for line_number, raw_line in enumerate(Path(prices_path).read_text(encoding="utf-8").splitlines(), 1):
            if not raw_line.strip():
                continue
            item = json.loads(raw_line)
            if (not isinstance(item, dict) or set(item) != {"day", "prices"}
                    or type(item["day"]) is not int or item["day"] in external_prices):
                raise ValueError(f"invalid or duplicate price row on line {line_number}")
            external_prices[item["day"]] = item["prices"]
        if set(external_prices) != set(range(sessions)):
            raise ValueError("external prices require exactly one complete row per session")
        market.advance(0, external_prices[0])
    if proposals_path is not None:
        for line_number, raw_line in enumerate(Path(proposals_path).read_text(encoding="utf-8").splitlines(), 1):
            if not raw_line.strip():
                continue
            try:
                order = Proposal(**json.loads(raw_line))
            except (TypeError, ValueError):
                input_rejections.append({"line": line_number, "reason": "ORDER_INVALID"})
                continue
            if type(order.source) is not str or not order.source:
                input_rejections.append({"line": line_number, "reason": "ORDER_INVALID"})
                continue
            # Provenance is assigned by the runtime; proposer supplied labels are ignored.
            order = replace(order, source="EXTERNAL")
            errors = proposal_shape_errors(order)
            if errors:
                input_rejections.append({"line": line_number, "reason": errors[0]})
                continue
            if order.id in seen_proposal_ids:
                input_rejections.append({"line": line_number, "reason": "DUPLICATE_PROPOSAL_ID"})
                continue
            seen_proposal_ids.add(order.id)
            if not 0 <= order.day < sessions or order.client_id not in clients:
                input_rejections.append({"line": line_number, "reason": "ORDER_INVALID"})
                continue
            external_orders[order.day].append(order)
    initial_cash = 10_000_000
    for cid in sorted(clients):
        ledger.add_account(cid, initial_cash)
    gate_latencies: list[int] = []
    rejections: dict[str, int] = defaultdict(int)
    for rejected in input_rejections:
        rejections[rejected["reason"]] += 1
    daily_returns: dict[int, list[int]] = defaultdict(list)
    wealth_index = {cid: 1_000_000 for cid in clients}
    peak_index = dict(wealth_index)
    max_drawdown = {cid: 0 for cid in clients}
    crash_start: dict[str, int] = {}
    crash_end: dict[str, int] = {}
    eligible_baseline: dict[int, list[str]] = {}
    model_index = {band: 1_000_000 for band in range(1, 6)}
    for band in range(1, 6):
        eligible_baseline[band] = [aid for aid in sorted(instruments)
                                   if instruments[aid].risk <= band
                                   and instruments[aid].duration_bps <= rules.max_duration_by_band[band - 1]
                                   and (instruments[aid].kind != "CORPORATE" or
                                        rating_rank(instruments[aid].rating)
                                        - rules.max_cumulative_downgrade
                                        >= rating_rank(rules.min_rating_by_band[band - 1]))]
    fill_count = 0
    strict_breaches = 0
    event_time_breaches = 0
    holdings_exceptions = 0
    unfilled_withdrawals = 0
    pending_withdrawals: dict[str, list[tuple[int, int]]] = defaultdict(list)
    start = time.perf_counter()
    if audit:
        audit.append({"type": "config", "seed": seed, "sessions": sessions,
                      "policy": asdict(rules), "clients": [asdict(clients[c]) for c in sorted(clients)],
                      "instruments": [asdict(instruments[i]) for i in sorted(instruments)],
                      "scenario": asdict(scenario)})
        for rejected in input_rejections:
            audit.append({"type": "input_rejection", **rejected})
    recorded_events = 0
    for day in range(sessions):
        ledger.start_day()
        ledger.settle(day)
        prior_nav = {cid: ledger.accounts[cid].nav(market.prices) for cid in clients}
        prior_prices = dict(market.prices)
        prices = market.advance(day, external_prices.get(day) if prices_path is not None else None)
        for event in scenario.effective(day):
            if event.kind == "credit_rating" and event.asset_id in instruments:
                instruments[event.asset_id] = replace(instruments[event.asset_id], rating=event.value)
            elif event.kind == "restriction" and event.asset_id in instruments:
                rules = replace(rules, restricted=rules.restricted | {event.asset_id},
                                version=f"{rules.version}+d{day}")
                gate = ComplianceGate(rules, instruments)
            elif event.kind == "risk_band" and event.client_id in clients:
                clients[event.client_id] = replace(clients[event.client_id],
                                                   willingness=int(event.value),
                                                   capacity=int(event.value))
            elif event.kind == "kyc_expiry" and event.client_id in clients:
                clients[event.client_id] = replace(clients[event.client_id],
                                                   kyc_expiry=day - 1)
        if audit:
            audit.append({"type": "market", "day": day, "prices": prices,
                          "ratings": {aid: instruments[aid].rating for aid in sorted(instruments)},
                          "restricted": sorted(rules.restricted),
                          "bands": {cid: clients[cid].band for cid in sorted(clients)},
                          "kyc_expiry": {cid: clients[cid].kyc_expiry for cid in sorted(clients)}})
        flow = {cid: 0 for cid in clients}
        if day > 0 and day % scenario.deposit_interval == 0:
            for cid in sorted(clients):
                amount = scenario.deposit_cents
                ledger.deposit(cid, amount, f"D{day}-{cid}", day)
                flow[cid] += amount
        if day > 0 and day % scenario.withdrawal_interval == 0:
            for cid in sorted(clients):
                pending_withdrawals[cid].append((day, scenario.withdrawal_cents))
        for cid in sorted(clients):
            queue = pending_withdrawals[cid]
            account = ledger.accounts[cid]
            while queue:
                due_day, amount = queue[0]
                cash_floor = account.nav(prices) * rules.cash_floor_bps // 10_000
                if account.spendable_cash() - amount < cash_floor:
                    break
                if not ledger.withdraw(cid, amount, f"W{due_day}-{cid}", day):
                    raise AssertionError("queued withdrawal could not be booked")
                flow[cid] -= amount
                queue.pop(0)
        if day > 0 and day % scenario.coupon_interval == 0:
            for aid, item in instruments.items():
                baseline_coupons[aid] += item.coupon_bps // 4
            for cid in sorted(clients):
                a = ledger.accounts[cid]
                for aid, qty in sorted(a.holdings.items()):
                    item = instruments[aid]
                    if item.coupon_bps:
                        amount = qty * 10_000 * item.coupon_bps // (10_000 * 4)
                        if amount:
                            ledger.income(cid, amount, f"I{day}-{cid}-{aid}", day)
        for cid in sorted(clients):
            if hard_limit_violations(ledger.accounts[cid], clients[cid], prices, instruments, rules):
                event_time_breaches += 1
        proposals: list[Proposal] = []
        if proposals_path is not None:
            proposals.extend(sorted(external_orders.get(day, []), key=lambda x: (x.client_id, x.id)))
        else:
            for cid in sorted(clients):
                client = clients[cid]
                cure = rebalancer.propose_cure(day, client, ledger, market, rules,
                                              scenario.announced(day), 0)
                if cure:
                    proposals.append(cure)
                elif pending_withdrawals[cid]:
                    order = rebalancer.propose_withdrawal_sell(
                        day, client, ledger, market, rules,
                        sum(amount for _, amount in pending_withdrawals[cid]), 0)
                    if order:
                        proposals.append(order)
                else:
                    order = rebalancer.propose_rebalance(day, client, ledger, market, rules, 0)
                    if order is None:
                        order = constructor.propose(day, client, ledger, market, rules, 0)
                    if order:
                        proposals.append(order)
        approved: list[tuple[Proposal, int]] = []
        for order in proposals:
            tick = time.perf_counter_ns()
            decision = gate.evaluate(order, clients[order.client_id], ledger, prices, day)
            gate_latencies.append(time.perf_counter_ns() - tick)
            if audit:
                audit.append({"type": "decision", "day": day, "proposal": asdict(order),
                              "approved": decision.approved, "reasons": decision.reasons})
            if decision.approved:
                approved.append((order, order.quantity))
            else:
                for reason in decision.reasons:
                    rejections[reason] += 1
        groups: dict[tuple[str, str], list[tuple[Proposal, int]]] = defaultdict(list)
        for order, qty in approved:
            groups[(order.asset_id, order.side)].append((order, qty))
        for aid, side in sorted(groups):
            item = instruments[aid]
            capacity = max(1, item.daily_volume * rules.participation_bps // 10_000)
            for order, qty in prorata(groups[(aid, side)], capacity, day):
                partial = replace(order, quantity=qty)
                tick = time.perf_counter_ns()
                final = gate.evaluate(partial, clients[order.client_id], ledger, prices, day)
                gate_latencies.append(time.perf_counter_ns() - tick)
                if not final.approved:
                    for reason in final.reasons:
                        rejections[reason] += 1
                    continue
                px = worst_price(prices[aid], side, item, rules)
                fee = fee_for(px * qty, rules)
                fill = Fill(f"F-{order.id}", order.id, order.client_id, aid, side,
                            qty, px, fee, day, final.account_revision,
                            final.firm_revision)
                if not ledger.apply_fill(fill, final.account_revision, final.firm_revision):
                    rejections["DUPLICATE_FILL"] += 1
                    continue
                if hard_limit_violations(ledger.accounts[order.client_id],
                                         clients[order.client_id], prices, instruments, rules):
                    raise AssertionError("approved fill created a hard-limit breach")
                fill_count += 1
                if audit:
                    audit.append({"type": "fill", "day": day, "fill": asdict(fill),
                                  "mid": prices[aid], "client_band": clients[order.client_id].band,
                                  "min_rating": rules.min_rating_by_band[clients[order.client_id].band - 1],
                                  "kyc_expiry": clients[order.client_id].kyc_expiry,
                                  "restricted": aid in rules.restricted})
        for cid in sorted(clients):
            a = ledger.accounts[cid]
            client = clients[cid]
            for aid in sorted(a.holdings):
                item = instruments[aid]
                if (aid in rules.restricted or item.risk > client.band
                        or item.kind == "CORPORATE" and
                        rating_rank(item.rating) - rules.max_cumulative_downgrade
                        < rating_rank(rules.min_rating_by_band[client.band - 1])):
                    holdings_exceptions += 1
                    if audit:
                        audit.append({"type": "holding_exception", "day": day,
                                      "client": cid, "asset": aid})
            violations = hard_limit_violations(a, clients[cid], prices, instruments, rules)
            if violations:
                strict_breaches += 1
                if audit:
                    audit.append({"type": "breach", "day": day, "client": cid,
                                  "rules": violations})
            nav = a.nav(prices)
            if nav > a.high_water:
                a.high_water = nav
            before = prior_nav[cid]
            if before > 0:
                daily_bps = rounded_div((nav - flow[cid] - before) * 10_000, before)
                daily_returns[initial_bands[cid]].append(daily_bps)
                wealth_index[cid] = max(0, rounded_div(
                    wealth_index[cid] * (10_000 + daily_bps), 10_000))
                peak_index[cid] = max(peak_index[cid], wealth_index[cid])
                max_drawdown[cid] = max(max_drawdown[cid],
                                        (peak_index[cid] - wealth_index[cid]) * 10_000
                                        // peak_index[cid])
            if day == scenario.crash_day - 1:
                crash_start[cid] = wealth_index[cid]
            if day == scenario.crash_day + scenario.crisis_length - 1:
                crash_end[cid] = wealth_index[cid]
        for band in range(1, 6):
            eligible = eligible_baseline[band]
            if eligible:
                day_coupon = (day > 0 and day % scenario.coupon_interval == 0)
                asset_return_bps = rounded_div(sum(total_return_bps(
                    prior_prices[aid], prices[aid],
                    instruments[aid].coupon_bps // 4 if day_coupon else 0)
                    for aid in eligible), len(eligible))
                model_index[band] = rounded_div(
                    model_index[band] * (10_000 + rounded_div(asset_return_bps * 7, 10)),
                    10_000)
        if audit:
            for event in ledger.events[recorded_events:]:
                audit.append({"type": "ledger", "event": event})
            recorded_events = len(ledger.events)
            audit.append({"type": "day_end", "day": day})
    if audit:
        audit.append({"type": "final_state", "accounts": {
            cid: {"cash": ledger.accounts[cid].settled_cash,
                  "holdings": dict(sorted(ledger.accounts[cid].holdings.items())),
                  "receivables": sum(x.amount for x in ledger.accounts[cid].receivables),
                  "payables": sum(x.amount for x in ledger.accounts[cid].payables)}
            for cid in sorted(clients)}})
    unfilled_withdrawals = sum(len(queue) for queue in pending_withdrawals.values())
    elapsed = time.perf_counter() - start
    final_nav = sum(a.nav(market.prices) for a in ledger.accounts.values())
    deposits = sum(a.deposits for a in ledger.accounts.values())
    withdrawals = sum(a.withdrawals for a in ledger.accounts.values())
    invested = sum(q * market.prices[aid] for a in ledger.accounts.values()
                   for aid, q in a.holdings.items())
    band_stats = {}
    for band, returns in sorted(daily_returns.items()):
        mean = statistics.fmean(returns) if returns else 0
        vol = statistics.pstdev(returns) if len(returns) > 1 else 0
        members = [cid for cid in clients if initial_bands[cid] == band]
        member_nav = sum(ledger.accounts[cid].nav(market.prices) for cid in members)
        member_invested = sum(qty * market.prices[aid]
                              for cid in members
                              for aid, qty in ledger.accounts[cid].holdings.items())
        average_return = sum((wealth_index[cid] - 1_000_000) * 10_000 // 1_000_000
                             for cid in members) // max(1, len(members))
        worst_drawdown = max((max_drawdown[cid] for cid in members), default=0)
        crash_members = [cid for cid in members if cid in crash_start and cid in crash_end]
        crash_return = (sum((crash_end[cid] - crash_start[cid]) * 10_000
                            // max(1, crash_start[cid]) for cid in crash_members)
                        // len(crash_members) if crash_members else None)
        eligible = eligible_baseline[band]
        buy_hold_return = (sum(rounded_div(
            total_return_bps(market.initial_prices[aid], market.prices[aid],
                             baseline_coupons[aid]) * 7,
            10 * len(eligible)) for aid in eligible) if eligible else 0)
        band_stats[str(band)] = {"mean_daily_return_bps": round(mean, 2),
                                "daily_volatility_bps": round(vol, 2),
                                "sharpe_annualized": round(mean / vol * (252 ** .5), 3) if vol else 0,
                                "time_weighted_return_bps": average_return,
                                "max_drawdown_bps": worst_drawdown,
                                "client_drawdown_tolerance_bps": min((clients[cid].drawdown_bps
                                                                      for cid in members), default=0),
                                "invested_fraction_bps": (member_invested * 10_000
                                                           // member_nav if member_nav else 0),
                                "crash_window_return_bps": crash_return,
                                "cash_baseline_return_bps": 0,
                                "buy_hold_baseline_return_bps": buy_hold_return,
                                "fixed_mix_baseline_return_bps": (model_index[band] - 1_000_000)
                                                                 * 10_000 // 1_000_000}
    result = {"seed": seed, "accounts": accounts, "sessions": sessions,
              "instruments": len(instruments), "rules_version": rules.version,
              "fills": fill_count, "rejections": dict(sorted(rejections.items())),
              "strict_breaches": strict_breaches,
              "event_time_breaches": event_time_breaches,
              "holding_suitability_exceptions": holdings_exceptions,
              "unfilled_withdrawals": unfilled_withdrawals,
              "ending_nav_cents": final_nav, "net_contributions_cents": deposits - withdrawals,
              "invested_fraction_bps": invested * 10_000 // final_nav,
              "fees_cents": sum(a.fees_paid for a in ledger.accounts.values()),
              "turnover_cents": sum(a.turnover for a in ledger.accounts.values()),
              "gate_latency_ns": {"p50": percentile(gate_latencies, 50),
                                  "p95": percentile(gate_latencies, 95),
                                  "p99": percentile(gate_latencies, 99)},
              "runtime_seconds": round(elapsed, 3), "risk_bands": band_stats}
    return result
