"""Canonical hash chain and deliberately separate reference checks."""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
import hashlib
import json
from pathlib import Path
from typing import Any


def normalize(value: Any) -> Any:
    if is_dataclass(value):
        return normalize(asdict(value))
    if isinstance(value, dict):
        return {str(k): normalize(v) for k, v in sorted(value.items())}
    if isinstance(value, (set, frozenset, tuple, list)):
        items = [normalize(v) for v in value]
        return sorted(items) if isinstance(value, (set, frozenset)) else items
    return value


def canonical(value: Any) -> bytes:
    return json.dumps(normalize(value), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("utf-8")


class AuditLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.path.open("w", encoding="utf-8", newline="\n")
        self.previous = "0" * 64
        self.count = 0

    def append(self, payload: dict) -> None:
        self.count += 1
        record = {"seq": self.count, "prev": self.previous, "payload": normalize(payload)}
        digest = hashlib.sha256(canonical(record)).hexdigest()
        record["hash"] = digest
        self.handle.write(canonical(record).decode() + "\n")
        self.previous = digest

    def close(self) -> str:
        self.handle.close()
        return self.previous


class AuditFailure(ValueError):
    pass


class ReferenceAuditor:
    """No imports from the production gate or its rating-order helper."""

    RATING_ORDER = {"DEFAULT": 0, "B": 1, "BB": 2, "BBB": 3,
                    "A": 4, "AA": 5, "AAA": 6, "SOV": 7}

    def verify(self, path: str | Path) -> dict:
        previous = "0" * 64
        sequence = 0
        clients: dict[str, dict] = {}
        assets: dict[str, dict] = {}
        bands: dict[str, int] = {}
        kyc_expiry: dict[str, int] = {}
        prices: dict[str, int] = {}
        ratings: dict[str, str] = {}
        prior_prices: dict[str, int] = {}
        restricted: set[str] = set()
        approvals: dict[str, dict] = {}
        filled_ids: set[str] = set()
        booked_fills: set[str] = set()
        seen_fill_count = 0
        policy: dict = {}
        scenario: dict = {}
        book: dict[str, dict] = {}
        pending: dict[str, tuple[str, int]] = {}
        checked_account_days = 0
        for raw_line in Path(path).read_text(encoding="utf-8").splitlines():
            record = json.loads(raw_line)
            sequence += 1
            if record["seq"] != sequence or record["prev"] != previous:
                raise AuditFailure(f"broken audit sequence at record {sequence}")
            digest = record.pop("hash")
            if hashlib.sha256(canonical(record)).hexdigest() != digest:
                raise AuditFailure(f"bad hash at record {sequence}")
            previous = digest
            payload = record["payload"]
            typ = payload["type"]
            if typ == "config":
                clients = {x["id"]: x for x in payload["clients"]}
                assets = {x["id"]: x for x in payload["instruments"]}
                policy = payload["policy"]
                scenario = payload["scenario"]
            elif typ == "market":
                prices = payload["prices"]
                ratings = payload["ratings"]
                restricted = set(payload["restricted"])
                bands = payload["bands"]
                kyc_expiry = payload["kyc_expiry"]
                if any(type(v) is not int or v <= 0 for v in prices.values()):
                    raise AuditFailure("nonintegral or nonpositive market price")
                if set(prices) != set(assets):
                    raise AuditFailure("market snapshot is incomplete")
                for aid, price in prices.items():
                    if aid in prior_prices:
                        previous_price = prior_prices[aid]
                        coupon = (assets[aid]["coupon_bps"] // 4
                                  if payload["day"] > 0
                                  and payload["day"] % scenario["coupon_interval"] == 0 else 0)
                        lower = max(1, previous_price * 7_000 // 10_000 - coupon)
                        upper = previous_price * 10_300 // 10_000 + 1
                        if not lower <= price <= upper:
                            raise AuditFailure("price outside declared daily envelope")
                prior_prices = prices
            elif typ == "decision" and payload["approved"]:
                proposal = payload["proposal"]
                if (any(type(proposal.get(name)) is not str or not proposal[name]
                        for name in ("id", "client_id", "asset_id", "side", "source", "reason"))
                        or any(type(proposal.get(name)) is not int
                               for name in ("quantity", "day", "benefit_bps"))
                        or proposal["quantity"] <= 0 or proposal["day"] < 0
                        or proposal["side"] not in {"BUY", "SELL"}):
                    raise AuditFailure("approved malformed proposal")
                if proposal["id"] in approvals:
                    raise AuditFailure("duplicate approved proposal id")
                approvals[proposal["id"]] = proposal
            elif typ == "fill":
                fill = payload["fill"]
                if (any(type(fill.get(name)) is not str or not fill[name]
                        for name in ("id", "proposal_id", "client_id", "asset_id", "side"))
                        or any(type(fill.get(name)) is not int
                               for name in ("quantity", "price", "fee", "day",
                                            "approval_account_revision", "approval_firm_revision"))):
                    raise AuditFailure("non-integral or malformed fill")
                oid = fill["proposal_id"]
                if oid not in approvals or fill["id"] in filled_ids:
                    raise AuditFailure("unapproved or duplicate fill")
                order = approvals[oid]
                if (fill["client_id"] != order["client_id"] or fill["asset_id"] != order["asset_id"]
                        or fill["side"] != order["side"] or fill["quantity"] > order["quantity"]
                        or fill["day"] != order["day"]):
                    raise AuditFailure("fill does not match approved order")
                asset = assets[fill["asset_id"]]
                client = clients[fill["client_id"]]
                band = bands[fill["client_id"]]
                if fill["side"] == "BUY":
                    if fill["day"] > kyc_expiry[fill["client_id"]] or asset["id"] in restricted:
                        raise AuditFailure("buy blocked by KYC or restricted list")
                    if asset["risk"] > band or asset["sector"] in client["excluded_sectors"]:
                        raise AuditFailure("unsuitable risk or exclusion")
                    if asset["kind"] == "CORPORATE":
                        rank = self.RATING_ORDER[ratings[asset["id"]]]
                        minimum = self.RATING_ORDER[policy["min_rating_by_band"][band - 1]]
                        if rank - policy["max_cumulative_downgrade"] < minimum:
                            raise AuditFailure("unsuitable credit rating")
                    if asset["duration_bps"] > policy["max_duration_by_band"][band - 1]:
                        raise AuditFailure("unsuitable duration")
                    if asset["liquidity_days"] > client["liquidity_days"]:
                        raise AuditFailure("unsuitable liquidity")
                    if (asset["kind"] == "CORPORATE"
                            and asset["maturity_day"] - fill["day"] > client["horizon_days"]):
                        raise AuditFailure("unsuitable investment horizon")
                    minimum_benefit = (asset["spread_bps"] + policy["impact_bps"]
                                       + policy["fee_bps"] + policy["min_trade_benefit_bps"])
                    if order["benefit_bps"] < minimum_benefit:
                        raise AuditFailure("buy fails cost-benefit floor")
                filled_ids.add(fill["id"])
                seen_fill_count += 1
            elif typ == "ledger":
                event = payload["event"]
                kind = event["type"]
                cid = event["client"] if kind != "fill" else event["client_id"]
                if kind == "open":
                    if cid in book:
                        raise AuditFailure("duplicate account open")
                    book[cid] = {"cash": event["cash"], "holdings": {}}
                    continue
                if cid not in book:
                    raise AuditFailure("ledger event before account open")
                state = book[cid]
                if kind in {"deposit", "coupon", "dividend", "recovery", "maturity"}:
                    state["cash"] += event["amount"]
                elif kind == "withdraw":
                    if state["cash"] - sum(v for key, (owner, v) in pending.items()
                                           if owner == cid and v > 0) < event["amount"]:
                        raise AuditFailure("unfunded withdrawal")
                    state["cash"] -= event["amount"]
                elif kind == "settlement":
                    if event["id"] not in pending or pending[event["id"]] != (cid, -event["amount"]):
                        raise AuditFailure("settlement does not match pending cash")
                    del pending[event["id"]]
                    state["cash"] += event["amount"]
                elif kind == "fill":
                    if event["id"] not in filled_ids or event["id"] in booked_fills:
                        raise AuditFailure("ledger fill without independent approval")
                    booked_fills.add(event["id"])
                    qty = event["quantity"]
                    aid = event["asset_id"]
                    total = qty * event["price"]
                    if event["side"] == "BUY":
                        state["holdings"][aid] = state["holdings"].get(aid, 0) + qty
                        amount = total + event["fee"]
                        pending[event["id"] + ":cash"] = (cid, amount)
                    else:
                        if state["holdings"].get(aid, 0) < qty:
                            raise AuditFailure("ledger short sale")
                        state["holdings"][aid] -= qty
                        if state["holdings"][aid] == 0:
                            del state["holdings"][aid]
                        pending[event["id"] + ":cash"] = (cid, -(total - event["fee"]))
                if state["cash"] < 0 or state["cash"] < sum(
                        v for owner, v in pending.values() if owner == cid and v > 0):
                    raise AuditFailure("negative settled or spendable cash")
            elif typ == "day_end":
                for cid, state in book.items():
                    checked_account_days += 1
                    payable = sum(v for owner, v in pending.values() if owner == cid and v > 0)
                    receivable = -sum(v for owner, v in pending.values() if owner == cid and v < 0)
                    nav = state["cash"] + receivable - payable + sum(
                        qty * prices[aid] for aid, qty in state["holdings"].items())
                    if nav <= 0 or (state["cash"] - payable) * 10_000 < nav * policy["cash_floor_bps"]:
                        raise AuditFailure("independent cash-floor or NAV breach")
                    issuer: dict[str, int] = {}
                    sector: dict[str, int] = {}
                    duration = 0
                    for aid, qty in state["holdings"].items():
                        asset = assets[aid]
                        value = qty * prices[aid]
                        issuer[asset["issuer"]] = issuer.get(asset["issuer"], 0) + value
                        sector[asset["sector"]] = sector.get(asset["sector"], 0) + value
                        if asset["kind"] == "FUND" and value * 10_000 > nav * policy["fund_cap_bps"]:
                            raise AuditFailure("independent fund-cap breach")
                        duration += value * asset["duration_bps"]
                    if any(v * 10_000 > nav * policy["issuer_cap_bps"] for v in issuer.values()):
                        raise AuditFailure("independent issuer-cap breach")
                    if any(v * 10_000 > nav * policy["sector_cap_bps"] for v in sector.values()):
                        raise AuditFailure("independent sector-cap breach")
                    if duration > nav * policy["max_duration_by_band"][bands[cid] - 1]:
                        raise AuditFailure("independent duration breach")
            elif typ == "final_state":
                for cid, expected in payload["accounts"].items():
                    if cid not in book or expected["cash"] != book[cid]["cash"]:
                        raise AuditFailure("cash reconciliation mismatch")
                    if expected["holdings"] != book[cid]["holdings"]:
                        raise AuditFailure("position reconciliation mismatch")
                    receivable = -sum(v for owner, v in pending.values() if owner == cid and v < 0)
                    payable = sum(v for owner, v in pending.values() if owner == cid and v > 0)
                    if expected["receivables"] != receivable or expected["payables"] != payable:
                        raise AuditFailure("pending settlement mismatch")
        if booked_fills != filled_ids:
            raise AuditFailure("fill and ledger disagree")
        return {"records": sequence, "fills_rechecked": seen_fill_count,
                "account_days_rechecked": checked_account_days,
                "audit_root": previous, "suitability_disagreements": 0}
