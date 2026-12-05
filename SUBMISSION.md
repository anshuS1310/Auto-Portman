# Submission Header: 5 Autonomous Portfolio Management System

**Candidate Name:** Anshu Singh

**Institution & Roll Identifier:** Vellore Institute of Technology | 23BAI11210

**GitHub Repository Link:** [URL — candidate to fill]

**Target Commit Hash:** [Exact 7-to-40 character SHA — candidate to fill]

## 1. Problem Definition

Manage 50 separate client portfolios over 504 trading sessions while screening every trade for client suitability and portfolio limits. Market drift, credit changes, cash flows, and client changes can also make existing holdings problematic. The system distinguishes executed-trade violations from passive holding exceptions and reports both.

## 2. Solution Approach with Use Case

The operator runs `make run`. A seeded generator supplies 35 instruments, 50 profiles, shocks, credit and client changes, deposits, withdrawals, and coupons. Research scores assets; risk limits exposure based on observed drawdown; construction proposes buys; rebalancing handles cures, target drift, and cash raising for queued withdrawals. Scarce volume is allocated pro rata, and each partial fill is checked again before commitment. The operator receives a CLI summary, JSON report, and audit log. The rule-based allocator favors explainability over optimal-return claims.

## 3. User Interface Design wherever applicable

No graphical UI applies. The CLI provides `run`, `audit`, `benchmark`, and a JSON `gate` test surface. The gate test accepts caller-supplied snapshots; simulation execution uses its own ledger. `README.md` documents inputs, commands, outputs, and exit codes.

## 4. System Architecture & Technical Approach

Python 3.13.5 runs in a digest-pinned Docker image without runtime packages. Money, lots, market moves, and seeded random generation use integers with nearest rounding. NAV = settled cash + sale receivables − purchase payables + marked holdings. Purchases reserve cash on trade date; sale proceeds settle T+1. TOML holds editable policies, risk-band invested targets, and events. The gate applies credit, duration, liquidity, horizon, cash, issuer (including sovereign), sector, order, turnover, and firm-exit rules. Soft concentration limits follow the declared shock envelope. A SHA-256 chain supports replay; an independent auditor reconstructs the ledger, rechecks executed-buy suitability, and checks 25,200 account-days.

## 5. Invariants, Concurrency & Edge Conditions

The sole simulation commit path rechecks every fill against current account and firm revisions. It rejects noninteger lots, malformed and duplicate proposals, shorts, negative spendable cash, and stale approvals; proposer-supplied source labels are replaced with `EXTERNAL`. Bad proposals are recorded as rejections without stopping other accounts. The default run has zero strict or event-time breaches, unsuitable executed trades, and holding exceptions. Execution is single-threaded; stale-revision tests exercise races. Twenty-one tests cover T+1, withdrawals, rebalancing, rogue proposals, future-price perturbation, replay tampering, and broken gates caught by the auditor. Strict portfolio safety is bounded by the declared price envelope.

## 6. Empirical Benchmarks & Performance Metrics

Test host: Windows 11 Home, i5-1135G7, about 8 GB RAM, Docker Desktop 4.101.0 / Engine 29.10.1, Linux amd64. Default: seed 2026, 50 clients, 35 assets, 504 sessions. The container run produced 1,089 fills (618 buys, 458 target rebalance sells, 13 cure sells), 190 horizon/liquidity, 291 issuer-buffer, and 130 sector-buffer rejections, 39.39% invested NAV, and 150,534 cents in fees. Gate p50/p95/p99: 0.052/0.107/0.153 ms; simulation: 4.63 s; `make run`: 17.88 s. Twenty-one tests passed.

Across ten market seeds, strict breaches and holding exceptions were zero. Mean time-weighted returns by initial risk band were −0.86%, −1.59%, −2.70%, −4.44%, and −3.73%; cash returned 0%, and modeled buy-and-hold baselines lost more. The path contains a 29% equity shock plus five crisis sessions and material withdrawals; returns remain negative and are not outperformance claims. `report.json` includes Sharpe, drawdown, and crash-window results; bootstrap intervals treat market seed, not clients, as independent samples.

## 7. Trade-Off Analysis & Scalability Limits

Simple constrained allocation is easier to audit than a mean-variance optimizer, but issuer and cash limits create cash drag. Coupons and prices are synthetic; this is not a live broker. Thirty-session timings for 50/100/250/500 accounts were 0.266/0.504/1.677/4.191 s. At 10× accounts, repeated `firm_holding` scans and exposure recomputation dominate; incremental firm totals and cached groups would reduce that cost. Proposals could then run concurrently before one ordered commit stream.

## 8. AI Assistance Audit Log (Mandatory)

OpenAI Codex assisted with planning, implementation, review, and tests. No LLM runs in the application. Python, Ruff, Make, Docker, and PowerShell were development utilities. An early return calculation subtracted coupons as though they were client deposits, understating investment return; tracing the cash-flow adjustment exposed the error, and only external deposits and withdrawals now adjust time-weighted return. Another generated risk rule used the sample crash date before the crash occurred. I removed that lookahead, used observed drawdown, and added a test that changes future prices without changing earlier orders.
