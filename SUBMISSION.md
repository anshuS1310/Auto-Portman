# Submission Header: 5 Autonomous Portfolio Management System

**Candidate Name:** Anshu Singh

**Institution & Roll Identifier:** Vellore Institute of Technology | 23BAI11210

**GitHub Repository Link:** https://github.com/anshuS1310/yubi_challenge

**Target Commit Hash:** `739f03f8b36460420ec21f18c63a813f3008b929`

## 1. Problem Definition

Manage 50 client portfolios over 504 sessions while checking every trade for suitability and limits. Market drift, cash flows, credit changes, and client changes can also affect existing holdings. The system reports trade-caused breaches separately from passive holding exceptions.

## 2. Solution Approach with Use Case

The operator runs `make run`. A seeded scenario supplies 35 instruments, client profiles, market shocks, cash flows, and effective-dated client and asset changes. Research and risk inform target construction; rebalancing cures breaches, trims target drift, and raises cash for withdrawals. Scarce volume is allocated pro rata, with each fill rechecked before commitment. The CLI writes a report and audit log. A constrained rule-based allocator favors explainability over return optimization.

## 3. User Interface Design wherever applicable

No graphical UI applies. The CLI provides `run`, `audit`, `benchmark`, and a JSON `gate` test surface. The latter uses caller-supplied snapshots; simulation execution uses its authoritative ledger. `README.md` documents inputs, commands, outputs, and exit codes.

## 4. System Architecture & Technical Approach

Python 3.13.5 runs in a digest-pinned Docker image without runtime packages. Money, lots, and market changes use integer arithmetic with nearest rounding. NAV = settled cash + sale receivables − purchase payables + marked holdings; sale proceeds settle T+1. External TOML defines policies and events. The gate checks suitability, credit, duration, liquidity, cash, issuer (including sovereign), sector, order, turnover, and firm-exit limits. A SHA-256 log is independently replayed by an auditor that rechecks suitability for every executed fill and reconciles positions, cash, and end-of-day limits.

## 5. Invariants, Concurrency & Edge Conditions

The only commit path rechecks approval against current account and firm revisions. It rejects fractional lots, malformed or duplicate proposals, shorts, negative spendable cash, and stale approvals; outside source labels are overwritten. Bad proposals fail closed for that account. Execution is single-threaded; revision tests exercise race-like stale approvals. The default has zero strict and event-time breaches, unsuitable fills, or holding exceptions. Portfolio guarantees are bounded by the declared shock envelope. Twenty-three tests include adversarial inputs, replay, auditor mutation, and a 20-seed safety check.

## 6. Empirical Benchmarks & Performance Metrics

On Windows 11 Home (i5-1135G7, 8 GB RAM; Docker Desktop 4.101.0, Engine 29.10.1, Linux amd64), `make run` completed cleanly. Seed 2026 produced 1,239 fills, zero strict or event-time breaches, zero unsuitable fills or holding exceptions, and no unfilled withdrawals. Fees were 150,634 cents; invested NAV was 39.37%. Rejections: 190 horizon/liquidity, 161 issuer-buffer, and 210 sector-buffer. Gate p50/p95/p99 were 0.071/0.135/0.217 ms; simulation time was 4.41 seconds. Invested shares by initial band were 10.57%, 26.54%, 43.30%, 58.47%, and 60.62%; the low-risk target policy creates intentional cash drag.

Across seeds 2026–2035, mean time-weighted returns by initial band were −0.87%, −1.59%, −2.70%, −4.40%, and −3.77%; bootstrap 95% intervals were [−1.11,−0.63]%, [−2.00,−1.18]%, [−3.23,−2.11]%, [−5.03,−3.74]%, and [−4.53,−3.07]%. Coupon-aware buy-and-hold means were −3.77%, −6.28%, −10.64%, −11.53%, and −11.85%. The 29% equity shock and eleven 500,000-cent withdrawals per account (55% of initial capital) create a severe path; all managed returns remain negative and are not performance promises. Across 60 fresh seeds (200–259), strict breaches, event-time breaches, and holding exceptions were all zero. Clients within each seed are not independent samples.

Thirty-session scale timings for 50/100/250/500 accounts were 0.256/0.654/1.850/4.467 seconds. Environment and data are synthetic; reports include Sharpe, drawdown, and crash-window measures.

## 7. Trade-Off Analysis & Scalability Limits

Constrained rules favor auditability and replay over global optimization. Issuer and cash limits reduce investment. At 10× scale, repeated firm-holding scans and exposure recomputation dominate; incremental firm totals and cached group values are the first remedies. Proposal generation could then be parallelized while retaining one ordered commit stream.

## 8. AI Assistance Audit Log (Mandatory)

OpenAI Codex assisted with planning, implementation, review, and tests; no LLM runs in the application. Python, Ruff, Make, Docker, and PowerShell were development utilities. An early return calculation mishandled coupons as client cash flows; I traced and corrected the return accounting. A generated risk rule also used the scheduled crash date before it occurred; observed drawdown replaced it, and a future-data perturbation test checks for lookahead.
