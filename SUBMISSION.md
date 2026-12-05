# Submission Header: 5 Autonomous Portfolio Management System

**Candidate Name:** Anshu Singh

**Institution & Roll Identifier:** Vellore Institute of Technology | 23BAI11210

**GitHub Repository Link:** [URL — candidate to fill]

**Target Commit Hash:** [Exact 7-to-40 character SHA — candidate to fill]

## 1. Problem Definition

Manage 50 separate client portfolios over 504 trading sessions while screening every trade for client suitability and portfolio limits. Market drift, credit changes, cash flows, and client changes can also make existing holdings problematic. The system distinguishes executed-trade violations from passive holding exceptions and reports both.

## 2. Solution Approach with Use Case

The operator runs `make run`. A seeded generator supplies 35 instruments, 50 profiles, a crash, rate shock, downgrade, restrictions, KYC expiry, deposits, withdrawals, and coupons. Research scores assets; risk limits exposure based on observed drawdown; construction proposes buys; rebalancing proposes cures. The gate checks each proposal. Scarce daily volume is allocated pro rata, and the gate checks each resulting partial fill again before commitment. A client request for an excluded asset is rejected without changing the ledger. The operator receives a CLI summary, JSON report, and audit log. The rule-based allocator favors explainability over optimal-return claims.

## 3. User Interface Design wherever applicable

No graphical UI applies. The CLI provides `run`, `audit`, `benchmark`, and a JSON `gate` test surface. The gate test accepts caller-supplied snapshots; simulation execution uses its own ledger. `README.md` documents inputs, commands, outputs, and exit codes.

## 4. System Architecture & Technical Approach

Python 3.13.5 runs in a digest-pinned Docker image without runtime packages. Money, lots, market moves, and seeded random generation use integers. NAV = settled cash + sale receivables − purchase payables + marked holdings. Purchases reserve cash on trade date; sale proceeds settle T+1. TOML holds editable policies and events. The gate applies risk-band credit, duration, liquidity, horizon, cash, concentration, order, turnover, and firm-exit rules. One-session soft concentration limits are derived from the declared shock envelope. Canonical JSON forms a deterministic SHA-256 audit chain; it is tamper-evident for replay, not externally signed. An independent auditor reconstructs the ledger and rechecks executed-buy suitability and 25,200 account-days.

## 5. Invariants, Concurrency & Edge Conditions

The sole simulation commit path rechecks every fill against current account and firm revisions. The ledger rejects shorts, duplicate fills, negative spendable cash, and stale approvals. The default run has zero strict or event-time breaches, zero unsuitable executed trades, and zero holding exceptions. Execution is single-threaded for deterministic replay; stale-revision tests exercise race conditions. Fourteen tests cover T+1 cash, rogue proposals, suitability, pro-rata allocation, future-data perturbation, replay tampering, and deliberately broken gates caught by the independent auditor. Strict portfolio safety is bounded by the declared price envelope; out-of-envelope shocks are reported separately.

## 6. Empirical Benchmarks & Performance Metrics

Test host: Windows 11 Home, i5-1135G7, about 8 GB RAM, Docker Desktop 4.101.0 / Engine 29.10.1, Linux amd64. Default: seed 2026, 50 clients, 35 assets, 504 sessions. The container run produced 1,123 fills, 190 horizon/liquidity rejections, 71.65% invested NAV, and 219,048 cents in modeled fees. Gate latency: p50/p95/p99 = 0.054/0.121/0.229 ms. Simulation: 5.945 s; cached-image build, run, and audit: 22.68 s. All 14 tests and the fresh-clone `make run` passed.

Across ten market seeds, strict breaches and holding exceptions were zero. Mean time-weighted returns by initial risk band were −7.83%, −9.67%, −13.62%, −10.71%, and −9.85%; cash returned 0%, and modeled buy-and-hold baselines also lost money. These are adverse-path results, not outperformance claims. `report.json` includes Sharpe, drawdown, and crash-window results; `benchmark.json` includes bootstrap intervals with market seed, not client, as the independent sample.

## 7. Trade-Off Analysis & Scalability Limits

Simple constrained allocation is easier to audit than a mean-variance optimizer, but its buffers create cash drag. The market and coupons are synthetic; this is not a live broker. Thirty-session timings for 50/100/250/500 accounts were 0.811/1.047/2.742/6.543 s, with host noise. At 10× accounts, repeated `firm_holding` scans and exposure recomputation dominate. Incremental per-asset firm totals and cached group exposures would reduce those costs; account proposals could then run concurrently before one ordered commit stream.

## 8. AI Assistance Audit Log (Mandatory)

OpenAI Codex (GPT-6) assisted with planning, code, review, and tests. No LLM runs in the application. Python, Ruff, Make, Docker, and PowerShell were development utilities. An early return calculation subtracted coupons as though they were client deposits, understating investment return; tracing the cash-flow adjustment exposed the error, and only external deposits and withdrawals now adjust time-weighted return. Another generated risk rule used the sample crash date before the crash occurred. I removed that lookahead, used observed drawdown, and added a test that moves a future shock without changing earlier orders.
