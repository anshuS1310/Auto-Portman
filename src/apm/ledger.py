"""Trade-date positions, T+1 cash settlement, and idempotent event recording."""

from __future__ import annotations

from dataclasses import asdict

from .domain import Account, Fill, PendingCash


class Ledger:
    def __init__(self) -> None:
        self.accounts: dict[str, Account] = {}
        self.seen_events: set[str] = set()
        self.firm_revision = 0
        self.events: list[dict] = []

    def add_account(self, client_id: str, initial_cash: int) -> None:
        if client_id in self.accounts or initial_cash < 0:
            raise ValueError("duplicate account or negative initial cash")
        self.accounts[client_id] = Account(client_id, initial_cash, deposits=initial_cash,
                                           high_water=initial_cash)
        self.events.append({"type": "open", "client": client_id, "cash": initial_cash})

    def _unique(self, event_id: str) -> bool:
        if event_id in self.seen_events:
            return False
        self.seen_events.add(event_id)
        return True

    def deposit(self, client_id: str, amount: int, event_id: str, day: int) -> bool:
        if amount <= 0:
            raise ValueError("deposit must be positive")
        if not self._unique(event_id):
            return False
        a = self.accounts[client_id]
        a.settled_cash += amount
        a.deposits += amount
        a.high_water += amount
        a.revision += 1
        self.events.append({"type": "deposit", "id": event_id, "day": day,
                            "client": client_id, "amount": amount})
        return True

    def withdraw(self, client_id: str, amount: int, event_id: str, day: int) -> bool:
        if amount <= 0:
            raise ValueError("withdrawal must be positive")
        if event_id in self.seen_events:
            return False
        a = self.accounts[client_id]
        if a.spendable_cash() < amount:
            return False
        self._unique(event_id)
        a.settled_cash -= amount
        a.withdrawals += amount
        a.high_water = max(0, a.high_water - amount)
        a.revision += 1
        self.events.append({"type": "withdraw", "id": event_id, "day": day,
                            "client": client_id, "amount": amount})
        return True

    def income(self, client_id: str, amount: int, event_id: str, day: int,
               kind: str = "coupon") -> bool:
        if amount < 0 or kind not in {"coupon", "dividend", "recovery", "maturity"}:
            raise ValueError("invalid income event")
        if not self._unique(event_id):
            return False
        a = self.accounts[client_id]
        a.settled_cash += amount
        a.revision += 1
        self.events.append({"type": kind, "id": event_id, "day": day,
                            "client": client_id, "amount": amount})
        return True

    def settle(self, day: int) -> None:
        for client_id in sorted(self.accounts):
            a = self.accounts[client_id]
            remaining_receivables: list[PendingCash] = []
            for item in a.receivables:
                if item.due_day <= day:
                    a.settled_cash += item.amount
                    a.revision += 1
                    self.events.append({"type": "settlement", "id": item.event_id,
                                        "day": day, "client": client_id,
                                        "amount": item.amount})
                else:
                    remaining_receivables.append(item)
            a.receivables = remaining_receivables
            remaining_payables: list[PendingCash] = []
            for item in a.payables:
                if item.due_day <= day:
                    if a.settled_cash < item.amount:
                        raise AssertionError("unfunded payable")
                    a.settled_cash -= item.amount
                    a.revision += 1
                    self.events.append({"type": "settlement", "id": item.event_id,
                                        "day": day, "client": client_id,
                                        "amount": -item.amount})
                else:
                    remaining_payables.append(item)
            a.payables = remaining_payables
            if a.spendable_cash() < 0:
                raise AssertionError("negative spendable cash after settlement")

    def apply_fill(self, fill: Fill, current_account_revision: int,
                   current_firm_revision: int) -> bool:
        if (any(type(getattr(fill, name)) is not str or not getattr(fill, name)
                for name in ("id", "proposal_id", "client_id", "asset_id", "side"))
                or any(type(getattr(fill, name)) is not int
                       for name in ("quantity", "price", "fee", "day",
                                    "approval_account_revision", "approval_firm_revision"))):
            raise ValueError("fill fields must be exact integers and nonempty strings")
        if fill.id in self.seen_events:
            return False
        a = self.accounts[fill.client_id]
        if (a.revision != current_account_revision
                or self.firm_revision != current_firm_revision
                or fill.approval_account_revision != current_account_revision
                or fill.approval_firm_revision != current_firm_revision):
            raise ValueError("stale fill approval")
        if fill.quantity <= 0 or fill.price <= 0 or fill.fee < 0:
            raise ValueError("invalid fill")
        notional = fill.quantity * fill.price
        if fill.side == "BUY":
            payable = notional + fill.fee
            if a.spendable_cash() < payable:
                raise ValueError("insufficient settled cash")
            a.holdings[fill.asset_id] = a.holdings.get(fill.asset_id, 0) + fill.quantity
            a.payables.append(PendingCash(fill.day + 1, payable, fill.id + ":cash"))
        elif fill.side == "SELL":
            if a.holdings.get(fill.asset_id, 0) < fill.quantity:
                raise ValueError("short sale")
            a.holdings[fill.asset_id] -= fill.quantity
            if a.holdings[fill.asset_id] == 0:
                del a.holdings[fill.asset_id]
            a.receivables.append(PendingCash(fill.day + 1, notional - fill.fee,
                                             fill.id + ":cash"))
        else:
            raise ValueError("unknown side")
        self.seen_events.add(fill.id)
        a.fees_paid += fill.fee
        a.turnover += notional
        a.daily_notional += notional
        a.daily_sides[fill.asset_id] = fill.side
        a.revision += 1
        self.firm_revision += 1
        self.events.append({"type": "fill", **asdict(fill)})
        return True

    def start_day(self) -> None:
        for a in self.accounts.values():
            a.daily_notional = 0
            a.daily_sides.clear()

    def firm_holding(self, asset_id: str) -> int:
        return sum(a.holdings.get(asset_id, 0) for a in self.accounts.values())
