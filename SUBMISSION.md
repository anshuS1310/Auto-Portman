# Submission Header: 5 Autonomous Portfolio Management System

**Candidate Name:** Anshu Singh  
**Institution & Roll Identifier:** Vellore Institute of Technology | 23BAI11210  
**GitHub Repository Link:** [URL — candidate to fill after pushing]  
**Target Commit Hash:** [Exact 7-to-40 character SHA — candidate to fill after pushing]

## 1. Problem Definition

Manage 50 distinct client accounts over a simulated two-year market path without executing unsuitable trades or violating hard portfolio rules. Price drift, rating changes, client changes, cash settlement, and competing orders can create problems even without an unsafe new buy. The submission separates executed-trade suitability, active violations caused by system actions, and passive portfolio or holding exceptions.

## 2. Solution Approach with Use Case

An operator runs `make run`. The sample generator provides 35 instruments, 50 profiles, 504 sessions, a crash, rate shock, rating change, effective-dated restrictions and profile changes, KYC expiry, deposits, withdrawals, and coupons. Research scores eligible assets; risk can narrow exposure; construction proposes allocation; rebalancing prioritizes announced cures. The deterministic gate records a rule-coded decision. Scarce instrument volume is allocated pro rata, then each actual fill is checked again against the latest account and firm revisions before the ledger changes. The operator receives a concise CLI summary, `report.json`, and a replayable audit file. A client requesting an excluded or too-risky bond receives a rejection with no ledger effect. The design favors rule clarity and repeatability over opaque return maximization.

## 3. User Interface Design wherever applicable

No graphical interface is needed for the evaluation. The CLI exposes `run`, `audit`, `benchmark`, and a JSON `gate` test surface. README documents one-command execution and output files. The JSON gate warns that its caller-supplied account snapshot is for attack testing; the production simulation reads authoritative ledger state.

## 4. System Architecture & Technical Approach

The runtime is Python 3.13.5 in a digest-pinned Linux image, with no third-party runtime dependencies. Integer cents, integer lots, integer-basis-point market moves, and a fixed-seed integer PRNG support deterministic results. NAV equals settled cash plus sale receivables minus purchase payables plus marked positions. Purchases reserve settled cash at trade date; sales settle T+1. TOML holds versioned policy and scenario values. A hash chain uses canonical JSON with sorted keys and excludes wall-clock timing. The reference auditor reconstructs ledger balances and holdings, checks 25,200 account-days, and independently rechecks each executed buy's suitability. Buying is limited by account issuer, sector, fund, cash, duration, order, turnover, rating-headroom, and firm-exit rules. A conservative one-session soft concentration buffer is computed from the declared price envelope. These choices keep the 50-account workload small and inspectable; there is no LLM or optimization solver on the execution path.

## 5. Invariants, Concurrency & Edge Conditions

The sole simulation commit path revalidates each fill. It prevents short sales, negative spendable cash, duplicate fill IDs, stale account/firm revisions, restricted buys, and unsuitable buys. The default run records **zero strict breaches, zero event-time breaches, zero holding-suitability exceptions, and zero unsuitable executed trades**. The main run is single-threaded for stable replay; stale-revision and duplicate-fill tests exercise concurrency-like races. Tests cover T+1 settlement, a rogue proposer, cash/risk/credit restrictions, order-size limits, pro-rata input-order independence, tampering, same-seed replay, and a deliberately broken gate that the independent auditor catches. Bounds apply to the declared simulated market; arbitrary external shocks cannot be guaranteed safe retroactively.

## 6. Empirical Benchmarks & Performance Metrics

Environment: Windows 11 Home host, Intel i5-1135G7 (8 logical processors), about 8 GB RAM, Docker Desktop 4.101.0 / Engine 29.10.1, Linux amd64, pinned Python 3.13.5, default seed 2026, 50 clients, 35 assets, 504 sessions. The final container default run made **1,123 fills**, rejected **190 proposals** for horizon/liquidity suitability, invested **71.65%** of final NAV, and paid **219,048 cents** in modeled fees. Gate latency was p50 **0.054 ms**, p95 **0.121 ms**, p99 **0.229 ms**; simulation time was **5.945 s**. The measured cached-image `make run` wall time, including build, simulation, and audit, was **22.68 s**. The first image pull also completed within the three-minute mandate on this machine. Timing varies with Docker cache and host load.

Across ten market seeds, strict breaches and holding exceptions remained zero. Mean time-weighted returns by initial risk band were **−7.83%, −9.67%, −13.62%, −10.71%, −9.85%**. These are losses, not claimed investment outperformance; the simulated cash baseline returned 0%. The measured buy-and-hold baselines were also negative. `output/report.json` gives each band's drawdown, Sharpe ratio, tolerance and crash-window result; `output/benchmark.json` gives bootstrap intervals using market seed as the independent sample.

## 7. Trade-Off Analysis & Scalability Limits

The allocator is a simple, explainable constrained policy rather than mean-variance optimization. Its conservative buffers and cash reserve reduce risk but can leave return below cash in adverse paths. The market and bond cash flows are synthetic; the project is not a live broker or regulatory certification system. At 30 sessions, final container simulation times for **50/100/250/500 accounts** were **0.811/1.047/2.742/6.543 s**. These short-run timings include host noise; the 500-account case was about 8× slower than 50 accounts in this measurement. The most direct code-level bottleneck is `firm_holding`, which scans every account during each buy check; maintain per-asset firm totals updated by ledger events to make that check constant-time. Further scale work would cache grouped exposures and parallelize account proposals while preserving a single ordered commit and audit stream.

## 8. AI Assistance Audit Log (Mandatory)

OpenAI Codex (GPT-6 family; the exact backend revision was not exposed to this workspace) assisted with planning, code generation, review, and test design. No LLM runs in the submitted application. Non-AI development utilities included Python, Ruff, GNU Make, Docker Desktop, and PowerShell. One generated calculation initially treated coupon income as an external deposit when computing time-weighted return. That would remove genuine investment income from the return numerator. I diagnosed it by tracing the cash-flow adjustment and fixed it so only client deposits and withdrawals are neutralized; coupons remain portfolio return. A later review found a risk-agent rule tied to the sample crash date, which leaked future knowledge. I removed the date rule, based de-risking on observed drawdown, and added a future-shock perturbation test for early orders.
