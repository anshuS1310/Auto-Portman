from __future__ import annotations

from dataclasses import replace
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apm.audit import AuditFailure, AuditLog, ReferenceAuditor, canonical
from apm.domain import Client, Decision, Fill, Proposal
from apm.gate import (ComplianceGate, derived_soft_cap, fee_for,
                      hard_limit_violations, worst_price)
from apm.ledger import Ledger
from apm.rules import Rules
from apm.scenario import Scenario
from apm.sim import (Market, RebalanceAgent, RiskAgent, make_universe, prorata,
                     rounded_div, run_simulation, total_return_bps)


ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "rules" / "default.toml"


class CoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = Rules.load(RULES)
        self.assets = make_universe()
        self.prices = {aid: 10_000 for aid in self.assets}
        self.ledger = Ledger()
        self.ledger.add_account("X", 1_000_000)
        self.gate = ComplianceGate(self.rules, self.assets)

    def order(self, aid="GOV00", side="BUY", quantity=1, day=0):
        return Proposal("P1", "X", aid, side, quantity, day, "TEST", "golden case", 200)

    def test_golden_suitability_and_restriction(self):
        conservative = Client("X", 1, 1, 1000, 3, 1500)
        self.assertTrue(self.gate.evaluate(self.order("GOV00"), conservative,
                                           self.ledger, self.prices, 0).approved)
        self.assertIn("CREDIT_HEADROOM", self.gate.evaluate(
            self.order("BND00"), conservative, self.ledger, self.prices, 0).reasons)
        restricted = replace(self.rules, restricted=frozenset({"GOV00"}))
        self.assertIn("RESTRICTED_BUY", ComplianceGate(restricted, self.assets).evaluate(
            self.order("GOV00"), conservative, self.ledger, self.prices, 0).reasons)

    def test_no_short_and_stale_order(self):
        client = Client("X", 5, 5, 2000, 6, 3500)
        self.assertIn("SHORT_SALE", self.gate.evaluate(self.order(side="SELL"),
                                                       client, self.ledger, self.prices, 0).reasons)
        self.assertIn("ORDER_STALE", self.gate.evaluate(self.order(day=1),
                                                        client, self.ledger, self.prices, 0).reasons)

    def test_exact_lots_prices_ids_and_source_cannot_be_forged(self):
        client = Client("X", 5, 5, 2000, 6, 3500)
        for bad_quantity in (2.5, "5", None, True):
            with self.subTest(quantity=bad_quantity):
                order = replace(self.order(), quantity=bad_quantity)
                self.assertIn("ORDER_INVALID", self.gate.evaluate(
                    order, client, self.ledger, self.prices, 0).reasons)
        self.assertIn("ORDER_INVALID", self.gate.evaluate(
            replace(self.order(), id=2), client, self.ledger, self.prices, 0).reasons)
        self.assertIn("SOURCE_SIDE_INVALID", self.gate.evaluate(
            replace(self.order(), source="CURE", benefit_bps=0),
            client, self.ledger, self.prices, 0).reasons)
        self.assertIn("MARKET_DATA_INVALID", self.gate.evaluate(
            self.order(), client, self.ledger, {**self.prices, "GOV00": 10_000.0}, 0).reasons)
        fill = Fill("F", "P", "X", "GOV00", "BUY", 2.5, 10_000, 1, 0, 0, 0)
        with self.assertRaisesRegex(ValueError, "exact integers"):
            self.ledger.apply_fill(fill, 0, 0)

    def test_rounded_market_math_has_no_floor_bias_at_half_steps(self):
        self.assertEqual(rounded_div(10_000 * 10_001, 10_000), 10_001)
        self.assertEqual(rounded_div(10_000 * 9_999, 10_000), 9_999)
        self.assertEqual(rounded_div(9_999 * 10_001, 10_000), 10_000)
        self.assertEqual(rounded_div(-5, 10), -1)
        self.assertEqual(rounded_div(5, 10), 1)
        self.assertEqual(total_return_bps(10_000, 9_938, 62), 0)

    def test_rebalance_agent_sells_excess_investment(self):
        client = Client("X", 2, 2, 2000, 6, 2000)
        account = self.ledger.accounts["X"]
        account.settled_cash = 2_000_000
        account.holdings = {f"EQ{i:02d}": 100 for i in range(8)}
        market = Market(self.assets, 2026, Scenario.load(ROOT / "scenarios" / "default.toml"))
        proposal = RebalanceAgent(RiskAgent()).propose_rebalance(
            0, client, self.ledger, market, self.rules, 0)
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal.side, "SELL")
        self.assertEqual(proposal.source, "REBALANCE")
        self.assertTrue(self.gate.evaluate(proposal, client, self.ledger,
                                           market.prices, 0).approved)

    def test_cash_raising_settles_before_large_withdrawal(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            scenario = (ROOT / "scenarios" / "default.toml").read_text().replace(
                "withdrawal_cents = 500000", "withdrawal_cents = 9500000")
            (root / "scenario.toml").write_text(scenario)
            log = AuditLog(root / "audit.jsonl")
            report = run_simulation(RULES, 1, 70, 2026, log, root / "scenario.toml")
            log.close()
            records = [json.loads(line)["payload"] for line in
                       (root / "audit.jsonl").read_text().splitlines()]
            sources = {item["proposal"]["id"]: item["proposal"]["source"]
                       for item in records if item["type"] == "decision"}
            filled_sources = [sources[item["fill"]["proposal_id"]]
                              for item in records if item["type"] == "fill"]
            self.assertIn("WITHDRAWAL", filled_sources)
            self.assertEqual(report["unfilled_withdrawals"], 0)
            self.assertEqual(ReferenceAuditor().verify(root / "audit.jsonl")
                             ["suitability_disagreements"], 0)

    def test_malformed_duplicate_and_rogue_input_does_not_abort_run(self):
        from dataclasses import asdict
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            good = self.order()
            good = replace(good, client_id="C000")
            lines = [json.dumps(asdict(good)),
                     json.dumps({**asdict(good), "asset_id": "EQ00"}),
                     json.dumps({**asdict(good), "id": "BAD-FLOAT", "quantity": 2.5}),
                     json.dumps({**asdict(good), "id": "BAD-TEXT", "quantity": "5"}),
                     json.dumps({**asdict(good), "id": "BAD-NULL", "quantity": None}),
                     json.dumps({**asdict(good), "id": "BAD-SOURCE", "source": "CURE",
                                 "benefit_bps": 0}),
                     "{invalid-json"]
            (root / "orders.jsonl").write_text("\n".join(lines) + "\n")
            log = AuditLog(root / "audit.jsonl")
            report = run_simulation(RULES, 1, 1, 2026, log,
                                    ROOT / "scenarios" / "default.toml",
                                    root / "orders.jsonl")
            log.close()
            self.assertEqual(report["fills"], 1)
            self.assertEqual(report["rejections"]["DUPLICATE_PROPOSAL_ID"], 1)
            self.assertEqual(report["rejections"]["ORDER_INVALID"], 4)
            self.assertGreaterEqual(report["rejections"].get("COST_BENEFIT", 0), 1)
            external = [json.loads(line)["payload"]["proposal"]
                        for line in (root / "audit.jsonl").read_text().splitlines()
                        if json.loads(line)["payload"]["type"] == "decision"]
            self.assertTrue(all(order["source"] == "EXTERNAL" for order in external))
            self.assertEqual(ReferenceAuditor().verify(root / "audit.jsonl")
                             ["fills_rechecked"], 1)

    def test_t_plus_one_and_idempotency(self):
        client = Client("X", 2, 2, 2000, 6, 2000)
        order = self.order()
        decision = self.gate.evaluate(order, client, self.ledger, self.prices, 0)
        self.assertTrue(decision.approved, decision.reasons)
        price = worst_price(10_000, "BUY", self.assets["GOV00"], self.rules)
        fill = Fill("F1", "P1", "X", "GOV00", "BUY", 1, price,
                    fee_for(price, self.rules), 0, decision.account_revision,
                    decision.firm_revision)
        self.assertTrue(self.ledger.apply_fill(fill, decision.account_revision,
                                                decision.firm_revision))
        before = self.ledger.accounts["X"].settled_cash
        self.assertLess(self.ledger.accounts["X"].spendable_cash(), before)
        self.assertFalse(self.ledger.apply_fill(fill, decision.account_revision,
                                                 decision.firm_revision))
        self.ledger.settle(1)
        self.assertEqual(self.ledger.accounts["X"].settled_cash, before - price - fill.fee)

    def test_firm_revision_invalidates_approval(self):
        self.ledger.add_account("Y", 1_000_000)
        client_x = Client("X", 2, 2, 2000, 6, 2000)
        client_y = replace(client_x, id="Y")
        first = self.gate.evaluate(self.order(), client_x, self.ledger, self.prices, 0)
        second_order = replace(self.order(), id="P2", client_id="Y")
        second = self.gate.evaluate(second_order, client_y, self.ledger, self.prices, 0)
        self.assertTrue(first.approved and second.approved)
        price = worst_price(10_000, "BUY", self.assets["GOV00"], self.rules)
        self.ledger.apply_fill(Fill("F1", "P1", "X", "GOV00", "BUY", 1, price,
                                    fee_for(price, self.rules), 0, first.account_revision,
                                    first.firm_revision), first.account_revision,
                               first.firm_revision)
        with self.assertRaisesRegex(ValueError, "stale"):
            self.ledger.apply_fill(Fill("F2", "P2", "Y", "GOV00", "BUY", 1, price,
                                        fee_for(price, self.rules), 0, second.account_revision,
                                        second.firm_revision), second.account_revision,
                                   second.firm_revision)

    def test_tightening_issuer_cap_never_approves_more(self):
        client = Client("X", 5, 5, 2000, 6, 3500)
        for i in range(1, 80):
            order = self.order("BND00", quantity=i)
            loose = self.gate.evaluate(order, client, self.ledger, self.prices, 0)
            tight = ComplianceGate(replace(self.rules, issuer_cap_bps=500), self.assets).evaluate(
                order, client, self.ledger, self.prices, 0)
            if tight.approved:
                self.assertTrue(loose.approved)

    def test_issuer_cap_includes_sovereign_positions(self):
        self.ledger.accounts["X"].settled_cash = 8_510_000
        self.ledger.accounts["X"].holdings["GOV00"] = 149
        client = Client("X", 2, 2, 2000, 6, 2000)
        decision = self.gate.evaluate(self.order("GOV01", quantity=10),
                                      client, self.ledger, self.prices, 0)
        self.assertIn("ISSUER_CAP", decision.reasons)

    def test_sovereign_soft_buffer_generates_and_executes_cures(self):
        client = Client("X", 4, 4, 2000, 6, 3000)
        account = self.ledger.accounts["X"]
        account.settled_cash = 8_600_000
        account.holdings = {f"GOV{i:02d}": 28 for i in range(5)}
        market = Market(self.assets, 2026, Scenario.load(ROOT / "scenarios" / "default.toml"))
        market.prices = dict(self.prices)
        soft_cap = derived_soft_cap(self.rules.issuer_cap_bps)
        agent = RebalanceAgent(RiskAgent())
        for day in range(5):
            issuer_value = sum(account.holdings.get(f"GOV{i:02d}", 0)
                               * market.prices[f"GOV{i:02d}"] for i in range(5))
            nav = account.nav(market.prices)
            if issuer_value * 10_000 <= nav * soft_cap:
                break
            proposal = agent.propose_cure(day, client, self.ledger, market,
                                          self.rules, (), 0)
            self.assertIsNotNone(proposal)
            self.assertEqual(proposal.side, "SELL")
            self.assertTrue(proposal.asset_id.startswith("GOV"))
            decision = self.gate.evaluate(proposal, client, self.ledger,
                                          market.prices, day)
            self.assertTrue(decision.approved, decision.reasons)
            price = worst_price(market.prices[proposal.asset_id], "SELL",
                                self.assets[proposal.asset_id], self.rules)
            fill = Fill(f"F-{day}", proposal.id, "X", proposal.asset_id, "SELL",
                        proposal.quantity, price,
                        fee_for(price * proposal.quantity, self.rules), day,
                        decision.account_revision, decision.firm_revision)
            self.assertTrue(self.ledger.apply_fill(fill, decision.account_revision,
                                                   decision.firm_revision))
            self.assertFalse(hard_limit_violations(account, client, market.prices,
                                                   self.assets, self.rules))
            self.ledger.settle(day + 1)
        issuer_value = sum(account.holdings.get(f"GOV{i:02d}", 0)
                           * market.prices[f"GOV{i:02d}"] for i in range(5))
        self.assertLessEqual(issuer_value * 10_000,
                             account.nav(market.prices) * soft_cap)

    def test_seeded_adversarial_orders_preserve_invariants(self):
        client = Client("X", 5, 5, 2000, 6, 3500)
        for i in range(250):
            aid = sorted(self.assets)[i % len(self.assets)]
            side = "SELL" if i % 7 == 0 else "BUY"
            order = Proposal(f"P{i}", "X", aid, side, (i * 17) % 300 + 1,
                             0, "ROGUE", "adversarial", 200)
            decision = self.gate.evaluate(order, client, self.ledger, self.prices, 0)
            if decision.approved:
                price = worst_price(self.prices[aid], side, self.assets[aid], self.rules)
                fee = fee_for(price * order.quantity, self.rules)
                self.ledger.apply_fill(Fill(f"F{i}", order.id, "X", aid, side,
                                            order.quantity, price, fee, 0,
                                            decision.account_revision, decision.firm_revision),
                                       decision.account_revision, decision.firm_revision)
                self.assertFalse(hard_limit_violations(self.ledger.accounts["X"], client,
                                                       self.prices, self.assets, self.rules))

    def test_replay_tamper_and_nontrivial_investment(self):
        with tempfile.TemporaryDirectory() as d:
            roots = []
            reports = []
            for name in ("a", "b"):
                log = AuditLog(Path(d) / f"{name}.jsonl")
                reports.append(run_simulation(RULES, 10, 30, 2026, log))
                roots.append(log.close())
                self.assertEqual(ReferenceAuditor().verify(Path(d) / f"{name}.jsonl")["audit_root"],
                                 roots[-1])
            self.assertEqual(roots[0], roots[1])
            self.assertGreater(reports[0]["invested_fraction_bps"], 2_000)
            path = Path(d) / "a.jsonl"
            lines = path.read_text().splitlines()
            obj = json.loads(lines[2])
            obj["payload"]["day"] = 999
            lines[2] = json.dumps(obj)
            path.write_text("\n".join(lines) + "\n")
            with self.assertRaises(AuditFailure):
                ReferenceAuditor().verify(path)

    def test_pro_rata_does_not_depend_on_input_order(self):
        orders = [(replace(self.order(), id=f"P{i}", client_id=f"C{i}"), 8)
                  for i in range(5)]
        first = prorata(orders, 13, 4)
        second = prorata(list(reversed(orders)), 13, 4)
        self.assertEqual(first, second)
        self.assertEqual(sum(q for _, q in first), 13)

    def test_external_rogue_order_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rogue.jsonl"
            order = Proposal("ROGUE", "C000", "EQ00", "BUY", 1, 0,
                             "EXTERNAL", "attempt unsuitable asset", 200)
            from dataclasses import asdict
            path.write_text(json.dumps(asdict(order)) + "\n")
            report = run_simulation(RULES, 1, 1, 2026, None,
                                    ROOT / "scenarios" / "default.toml", path)
            self.assertEqual(report["fills"], 0)
            self.assertGreater(report["rejections"].get("RISK_GRADE", 0), 0)

    def test_independent_auditor_detects_broken_gate(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rogue.jsonl"
            from dataclasses import asdict
            order = Proposal("ROGUE", "C000", "EQ00", "BUY", 1, 0,
                             "EXTERNAL", "attempt unsuitable asset", 200)
            path.write_text(json.dumps(asdict(order)) + "\n")
            log = AuditLog(Path(d) / "audit.jsonl")

            def broken_gate(self, proposal, client, ledger, prices, current_day):
                a = ledger.accounts[proposal.client_id]
                return Decision(True, (), a.revision, ledger.firm_revision, "1.0")

            with patch.object(ComplianceGate, "evaluate", broken_gate):
                run_simulation(RULES, 1, 1, 2026, log,
                               ROOT / "scenarios" / "default.toml", path)
            log.close()
            with self.assertRaisesRegex(AuditFailure, "unsuitable risk"):
                ReferenceAuditor().verify(Path(d) / "audit.jsonl")

    def test_independent_auditor_rejects_fractional_fill_with_valid_chain(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "audit.jsonl"
            log = AuditLog(path)
            report = run_simulation(RULES, 1, 1, 2026, log)
            log.close()
            self.assertGreater(report["fills"], 0)
            records = [json.loads(line) for line in path.read_text().splitlines()]
            fill = next(row["payload"]["fill"] for row in records
                        if row["payload"]["type"] == "fill")
            fill["quantity"] = 1.5
            previous = "0" * 64
            for record in records:
                record["prev"] = previous
                record.pop("hash", None)
                digest = hashlib.sha256(canonical(record)).hexdigest()
                record["hash"] = digest
                previous = digest
            path.write_text("\n".join(canonical(row).decode() for row in records) + "\n")
            with self.assertRaisesRegex(AuditFailure, "non-integral or malformed fill"):
                ReferenceAuditor().verify(path)

    def test_independent_auditor_checks_horizon_and_changed_kyc(self):
        from dataclasses import asdict

        def broken_gate(self, proposal, client, ledger, prices, current_day):
            a = ledger.accounts[proposal.client_id]
            return Decision(True, (), a.revision, ledger.firm_revision, "1.0")

        cases = (("X", 0, "BND00", 1, 5, "unsuitable investment horizon"),
                 ("C020", 391, "GOV00", 2000, 1, "KYC"))
        for cid, day, aid, horizon, band, failure in cases:
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                (root / "clients.json").write_text(json.dumps([{
                    "id": cid, "willingness": band, "capacity": band,
                    "horizon_days": horizon, "liquidity_days": 6,
                    "drawdown_bps": 3500}]))
                order = Proposal("ROGUE", cid, aid, "BUY", 1, day,
                                 "EXTERNAL", "bypass suitability", 200)
                (root / "orders.jsonl").write_text(json.dumps(asdict(order)) + "\n")
                log = AuditLog(root / "audit.jsonl")
                with patch.object(ComplianceGate, "evaluate", broken_gate):
                    run_simulation(RULES, 1, day + 1, 2026, log,
                                   ROOT / "scenarios" / "default.toml",
                                   root / "orders.jsonl", root / "clients.json")
                log.close()
                with self.assertRaisesRegex(AuditFailure, failure):
                    ReferenceAuditor().verify(root / "audit.jsonl")

    def test_future_scenario_changes_do_not_change_market_prefix(self):
        scenario = Scenario.load(ROOT / "scenarios" / "default.toml")
        shifted = replace(scenario, crash_day=350, rate_day=351)
        first = Market(self.assets, 23, scenario)
        second = Market(self.assets, 23, shifted)
        for day in range(20):
            self.assertEqual(first.advance(day), second.advance(day))

    def test_future_shock_does_not_change_early_orders(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            base = {aid: 10_000 + i * 71 for i, aid in enumerate(sorted(self.assets))}
            changed_future = {aid: price * 10_200 // 10_000 for aid, price in base.items()}
            decisions = []
            for i, future in enumerate((base, changed_future)):
                prices_path = root / f"prices-{i}.jsonl"
                rows = [{"day": day, "prices": base if day < 29 else future}
                        for day in range(30)]
                prices_path.write_text("\n".join(json.dumps(row) for row in rows) + "\n")
                log_path = root / f"audit-{i}.jsonl"
                log = AuditLog(log_path)
                run_simulation(RULES, 5, 30, 2026, log,
                               ROOT / "scenarios" / "default.toml",
                               prices_path=prices_path)
                log.close()
                decisions.append([json.loads(line)["payload"] for line in log_path.read_text().splitlines()
                                  if json.loads(line)["payload"]["type"] in {"decision", "fill"}
                                  and json.loads(line)["payload"].get("day", -1) < 29])
            self.assertEqual(decisions[0], decisions[1])

    def test_multi_seed_safety_including_passive_breaches(self):
        scenario = ROOT / "scenarios" / "default.toml"
        for seed in range(200, 220):
            with self.subTest(seed=seed):
                report = run_simulation(RULES, 50, 504, seed, None, scenario)
                self.assertEqual(report["strict_breaches"], 0)
                self.assertEqual(report["event_time_breaches"], 0)
                self.assertEqual(report["holding_suitability_exceptions"], 0)
                self.assertEqual(report["unfilled_withdrawals"], 0)

    def test_external_clients_and_prices_set_initial_mark(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            client = {"id": "X", "willingness": 1, "capacity": 1,
                      "horizon_days": 1500, "liquidity_days": 3,
                      "drawdown_bps": 1500}
            (root / "clients.json").write_text(json.dumps([client]))
            prices = {aid: 20_000 for aid in self.assets}
            (root / "prices.jsonl").write_text("\n".join(
                json.dumps({"day": day, "prices": prices}) for day in range(2)) + "\n")
            (root / "orders.jsonl").write_text("")
            log = AuditLog(root / "audit.jsonl")
            report = run_simulation(RULES, 1, 2, 2026, log,
                                    ROOT / "scenarios" / "default.toml",
                                    root / "orders.jsonl", root / "clients.json",
                                    root / "prices.jsonl")
            log.close()
            self.assertEqual(report["risk_bands"]["1"]["time_weighted_return_bps"], 0)
            self.assertEqual(ReferenceAuditor().verify(root / "audit.jsonl")
                             ["suitability_disagreements"], 0)


if __name__ == "__main__":
    unittest.main()
